"""Verificación dirigida de candidatos single_bid contra la API DGCP."""

from __future__ import annotations

import logging
import time
from dataclasses import dataclass

import duckdb

from rd_procurement.config import Settings
from rd_procurement.extract.client import DGCPClient

logger = logging.getLogger(__name__)


@dataclass(slots=True)
class VerifySummary:
    checked: int = 0
    confirmed: int = 0
    dismissed: int = 0
    errors: int = 0


def verify_single_bid_signals(
    settings: Settings | None = None,
    *,
    max_candidates: int = 50,
    client: DGCPClient | None = None,
    conn: duckdb.DuckDBPyConnection | None = None,
) -> VerifySummary:
    """Consulta /ofertas?proceso=X para confirmar o descartar señales single_bid."""
    cfg = settings or Settings()
    owns_conn = conn is None
    owns_client = client is None

    db = conn if conn is not None else duckdb.connect(str(cfg.warehouse_path))
    active_client = client or DGCPClient(cfg)
    summary = VerifySummary()

    try:
        candidates = db.execute(
            """
            SELECT DISTINCT codigo_proceso
            FROM gold_signals
            WHERE signal_type = 'single_bid'
              AND verified IS NULL
            LIMIT ?
            """,
            [max_candidates],
        ).fetchall()

        for (codigo_proceso,) in candidates:
            summary.checked += 1
            try:
                ofertas = active_client.fetch_ofertas_by_proceso(codigo_proceso)
                unique_bidders = {
                    str(o["rpe"]).strip()
                    for o in ofertas
                    if o.get("rpe") is not None
                    and str(o["rpe"]).strip()
                    and str(o.get("estado_oferta") or "").strip() != "Cancelada"
                }
                count = len(unique_bidders)
                if count == 1:
                    summary.confirmed += 1
                    msg = (
                        "Confirmado vía verificación dirigida (/ofertas?proceso=...): "
                        "1 oferente único presentado."
                    )
                    db.execute(
                        """
                        UPDATE gold_signals
                        SET verified = true,
                            metric_value = 1.0,
                            explanation = ?
                        WHERE signal_type = 'single_bid' AND codigo_proceso = ?
                        """,
                        [msg, codigo_proceso],
                    )
                else:
                    summary.dismissed += 1
                    msg = (
                        "Descartado tras verificación dirigida: "
                        f"la API reporta {count} oferentes únicos."
                    )
                    db.execute(
                        """
                        UPDATE gold_signals
                        SET verified = false,
                            metric_value = ?,
                            explanation = ?
                        WHERE signal_type = 'single_bid' AND codigo_proceso = ?
                        """,
                        [float(count), msg, codigo_proceso],
                    )
            except Exception as exc:
                summary.errors += 1
                logger.warning("Error verificando %s: %s", codigo_proceso, exc)

            if cfg.throttle_s > 0:
                time.sleep(cfg.throttle_s)

        return summary
    finally:
        if owns_client:
            active_client.close()
        if owns_conn:
            db.close()
