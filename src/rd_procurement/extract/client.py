"""Cliente HTTP resiliente para la API de Datos Abiertos de la DGCP."""

from __future__ import annotations

import logging
import time
from collections.abc import Iterator
from dataclasses import dataclass
from typing import Any

import httpx
from tenacity import (
    Retrying,
    retry_if_exception_type,
    stop_after_attempt,
    wait_exponential_jitter,
)

from rd_procurement.config import Settings

logger = logging.getLogger(__name__)

TRANSIENT_STATUS_CODES = {429, 500, 502, 503, 504}


class TransientAPIError(Exception):
    """Error transitorio de red o servidor (429 / 5xx) elegible para reintento."""

    def __init__(self, status_code: int, message: str) -> None:
        self.status_code = status_code
        super().__init__(f"HTTP {status_code}: {message}")


class PermanentAPIError(Exception):
    """Error del cliente (4xx distinto de 429) que NO debe reintentarse."""

    def __init__(self, status_code: int, message: str) -> None:
        self.status_code = status_code
        super().__init__(f"HTTP {status_code}: {message}")


@dataclass(slots=True)
class PageOutcome:
    """Resultado de solicitar una página individual de un endpoint."""

    page: int
    rows: list[dict[str, Any]]
    total_pages: int | None
    elapsed_s: float
    error: str | None = None


class DGCPClient:
    """Cliente HTTP con timeouts explícitos, throttling y reintentos con backoff."""

    def __init__(
        self,
        settings: Settings | None = None,
        transport: httpx.BaseTransport | None = None,
    ) -> None:
        self.settings = settings or Settings()
        timeout = httpx.Timeout(
            self.settings.read_timeout_s,
            connect=self.settings.connect_timeout_s,
        )
        headers = {
            "User-Agent": self.settings.user_agent,
            "Accept": "application/json",
        }
        self._client = httpx.Client(
            base_url=self.settings.api_base_url.rstrip("/"),
            timeout=timeout,
            headers=headers,
            transport=transport,
        )

    def __enter__(self) -> DGCPClient:
        return self

    def __exit__(self, *args: object) -> None:
        self.close()

    def close(self) -> None:
        self._client.close()

    def _get_json_once(self, path: str, params: dict[str, Any]) -> dict[str, Any]:
        resp = self._client.get(path, params=params)
        if resp.status_code in TRANSIENT_STATUS_CODES:
            raise TransientAPIError(resp.status_code, resp.text[:200])
        if resp.status_code >= 400:
            raise PermanentAPIError(resp.status_code, resp.text[:200])
        data = resp.json()
        if not isinstance(data, dict):
            raise TransientAPIError(resp.status_code, "Respuesta JSON inesperada (no es objeto)")
        return data

    def fetch_page(
        self,
        endpoint: str,
        *,
        page: int = 1,
        limit: int | None = None,
        extra_params: dict[str, Any] | None = None,
    ) -> tuple[list[dict[str, Any]], int | None]:
        """Consulta una página con reintentos automáticos ante errores transitorios."""
        path = f"/{endpoint.lstrip('/')}"
        params: dict[str, Any] = {"page": page}
        if limit is not None:
            params["limit"] = limit
        if extra_params:
            params.update(extra_params)

        retrying = Retrying(
            stop=stop_after_attempt(self.settings.max_retries),
            wait=wait_exponential_jitter(multiplier=0.5, max=10.0),
            retry=retry_if_exception_type((TransientAPIError, httpx.TransportError)),
            reraise=True,
        )
        data = retrying(self._get_json_once, path, params)
        payload = data.get("payload") or {}
        content = payload.get("content") or []
        total_pages = data.get("pages")
        return content, int(total_pages) if total_pages is not None else None

    def iter_pages(
        self,
        endpoint: str,
        *,
        limit: int | None = None,
        max_pages: int | None = None,
    ) -> Iterator[PageOutcome]:
        """Itera páginas de forma tolerante a fallos: registra errores sin abortar la corrida."""
        eff_limit = limit or self.settings.default_limit
        eff_max_pages = max_pages or self.settings.default_pages

        for page in range(1, eff_max_pages + 1):
            t0 = time.perf_counter()
            try:
                rows, total_pages = self.fetch_page(endpoint, page=page, limit=eff_limit)
                elapsed = round(time.perf_counter() - t0, 3)
                yield PageOutcome(
                    page=page,
                    rows=rows,
                    total_pages=total_pages,
                    elapsed_s=elapsed,
                )
                if not rows or (total_pages is not None and page >= total_pages):
                    break
            except Exception as exc:
                elapsed = round(time.perf_counter() - t0, 3)
                logger.warning("Fallo definitivo en %s página %d: %s", endpoint, page, exc)
                yield PageOutcome(
                    page=page,
                    rows=[],
                    total_pages=None,
                    elapsed_s=elapsed,
                    error=str(exc),
                )

            if page < eff_max_pages and self.settings.throttle_s > 0:
                time.sleep(self.settings.throttle_s)

    def fetch_ofertas_by_proceso(self, codigo_proceso: str) -> list[dict[str, Any]]:
        """Consulta dirigida de ofertas para un proceso específico (verificación single_bid)."""
        rows, _ = self.fetch_page(
            "ofertas",
            page=1,
            limit=100,
            extra_params={"proceso": codigo_proceso},
        )
        return rows
