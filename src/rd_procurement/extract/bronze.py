"""Extracción hacia capa Bronze inmutable (.jsonl.gz particionado por run_id)."""

from __future__ import annotations

import gzip
import json
import logging
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from rd_procurement.config import Settings
from rd_procurement.extract.client import DGCPClient
from rd_procurement.extract.manifest import EndpointManifest, RunManifest
from rd_procurement.security import validate_safe_id

logger = logging.getLogger(__name__)

DEFAULT_ENDPOINTS: tuple[str, ...] = (
    "unidades_compra",
    "procesos",
    "contratos",
    "ofertas",
)
ALLOWED_ENDPOINTS: frozenset[str] = frozenset(DEFAULT_ENDPOINTS)


def _write_jsonl_gz(path: Path, rows: list[dict[str, Any]], run_id: str, ingested_at: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with gzip.open(path, "wt", encoding="utf-8") as fh:
        for row in rows:
            record = dict(row)
            record["_run_id"] = run_id
            record["_ingested_at"] = ingested_at
            fh.write(json.dumps(record, ensure_ascii=False) + "\n")


def extract_to_bronze(
    settings: Settings | None = None,
    *,
    pages: int | None = None,
    limit: int | None = None,
    endpoints: tuple[str, ...] = DEFAULT_ENDPOINTS,
    client: DGCPClient | None = None,
    run_id: str | None = None,
) -> RunManifest:
    """Extrae páginas de los endpoints indicados y las persiste sin alterar en Bronze."""
    cfg = settings or Settings()
    eff_pages = pages if pages is not None else cfg.default_pages
    eff_limit = limit if limit is not None else cfg.default_limit
    eff_run_id = validate_safe_id(
        run_id or datetime.now(UTC).strftime("%Y%m%dT%H%M%SZ"),
        label="run_id",
    )
    for ep in endpoints:
        if ep not in ALLOWED_ENDPOINTS:
            raise ValueError(f"Endpoint no permitido: {ep!r}")
    ingested_at = datetime.now(UTC).isoformat()

    manifest = RunManifest(run_id=eff_run_id)
    owns_client = client is None
    active_client = client or DGCPClient(cfg)

    try:
        for endpoint in endpoints:
            # unidades_compra solo tiene ~774 registros (cabe en 1 página de 1000)
            ep_limit = 1000 if endpoint == "unidades_compra" else eff_limit
            ep_pages = 2 if endpoint == "unidades_compra" else eff_pages

            ep_manifest = EndpointManifest(
                endpoint=endpoint,
                limit=ep_limit,
                pages_requested=ep_pages,
            )
            logger.info("Extrayendo %s (max_pages=%d, limit=%d)...", endpoint, ep_pages, ep_limit)

            run_dir = cfg.bronze_dir / endpoint / f"run_id={eff_run_id}"
            for outcome in active_client.iter_pages(endpoint, limit=ep_limit, max_pages=ep_pages):
                ep_manifest.total_latency_s = round(
                    ep_manifest.total_latency_s + outcome.elapsed_s, 3
                )
                if outcome.error is not None:
                    ep_manifest.pages_failed += 1
                    ep_manifest.failed_pages.append(outcome.page)
                    ep_manifest.errors[outcome.page] = outcome.error
                    continue

                ep_manifest.pages_succeeded += 1
                if outcome.rows:
                    out_file = run_dir / f"page_{outcome.page:04d}.jsonl.gz"
                    _write_jsonl_gz(out_file, outcome.rows, eff_run_id, ingested_at)
                    ep_manifest.rows_extracted += len(outcome.rows)

            manifest.endpoints[endpoint] = ep_manifest
            logger.info(
                "Endpoint %s listo: %d filas, %d/%d páginas OK (error_rate=%.1f%%)",
                endpoint,
                ep_manifest.rows_extracted,
                ep_manifest.pages_succeeded,
                ep_manifest.pages_succeeded + ep_manifest.pages_failed,
                ep_manifest.error_rate * 100,
            )
    finally:
        if owns_client:
            active_client.close()

    manifest.finished_at = datetime.now(UTC)
    saved_path = manifest.save(cfg.bronze_dir)
    logger.info("Manifiesto guardado en %s", saved_path)
    return manifest
