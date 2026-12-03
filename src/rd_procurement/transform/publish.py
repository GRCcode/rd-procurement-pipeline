"""Exportación de tablas Gold a Parquet en data/published/ para dashboard y BI."""

from __future__ import annotations

import logging
from pathlib import Path

import duckdb

from rd_procurement.config import Settings
from rd_procurement.security import sql_escape_literal

logger = logging.getLogger(__name__)

PUBLISHED_TABLES: tuple[str, ...] = (
    "mart_resumen_ejecutivo",
    "mart_kpis_institucion",
    "mart_kpis_modalidad",
    "gold_signals",
)


def publish_gold_snapshot(
    settings: Settings | None = None,
    *,
    conn: duckdb.DuckDBPyConnection | None = None,
) -> list[Path]:
    """Exporta los marts y señales Gold a Parquet comprimido (ZSTD)."""
    cfg = settings or Settings()
    cfg.published_dir.mkdir(parents=True, exist_ok=True)

    owns_conn = conn is None
    db = conn if conn is not None else duckdb.connect(str(cfg.warehouse_path), read_only=True)
    written: list[Path] = []

    try:
        for table in PUBLISHED_TABLES:
            out_path = cfg.published_dir / f"{table}.parquet"
            safe_out = sql_escape_literal(out_path.as_posix())
            db.execute(f"COPY {table} TO '{safe_out}' (FORMAT PARQUET, COMPRESSION ZSTD);")
            written.append(out_path)
            logger.info("Publicado %s", out_path)
        return written
    finally:
        if owns_conn:
            db.close()
