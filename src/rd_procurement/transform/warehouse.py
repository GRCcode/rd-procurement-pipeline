"""Orquestador de transformaciones Silver y Gold en DuckDB (transaccional e idempotente)."""

from __future__ import annotations

import logging
from pathlib import Path
from typing import Any

import duckdb

from rd_procurement.config import Settings
from rd_procurement.contracts.models import (
    CONTRACT_REGISTRY,
    ContractReport,
    validate_bronze_endpoint,
)
from rd_procurement.security import sql_escape_literal
from rd_procurement.transform.quality import QualityReport, run_quality_checks

logger = logging.getLogger(__name__)


def _render_sql(sql_text: str, settings: Settings) -> str:
    replacements = {
        "{{bronze_dir}}": sql_escape_literal(settings.bronze_dir.as_posix()),
        "{{seeds_dir}}": sql_escape_literal(settings.seeds_dir.as_posix()),
        "{{cohort_maturation_days}}": str(int(settings.cohort_maturation_days)),
        "{{award_overrun_tolerance}}": str(float(settings.award_overrun_tolerance)),
        "{{outlier_z_threshold}}": str(float(settings.outlier_z_threshold)),
        "{{outlier_min_group_size}}": str(int(settings.outlier_min_group_size)),
        "{{short_window_percentile}}": str(float(settings.short_window_percentile)),
        "{{short_window_min_group_size}}": str(int(settings.short_window_min_group_size)),
        "{{concentration_share_threshold}}": str(float(settings.concentration_share_threshold)),
        "{{concentration_min_contracts}}": str(int(settings.concentration_min_contracts)),
        "{{split_window_days}}": str(int(settings.split_window_days)),
        "{{split_min_contracts}}": str(int(settings.split_min_contracts)),
    }
    rendered = sql_text
    for key, val in replacements.items():
        rendered = rendered.replace(key, val)
    return rendered


def _execute_sql_dir(
    conn: duckdb.DuckDBPyConnection,
    sql_dir: Path,
    settings: Settings,
) -> list[str]:
    executed: list[str] = []
    for sql_file in sorted(sql_dir.glob("*.sql")):
        logger.info("Ejecutando SQL: %s", sql_file.name)
        rendered = _render_sql(sql_file.read_text(encoding="utf-8"), settings)
        conn.execute(rendered)
        executed.append(sql_file.name)
    return executed


def run_transform(
    settings: Settings | None = None,
    *,
    validate_contracts: bool = True,
    conn: duckdb.DuckDBPyConnection | None = None,
) -> tuple[QualityReport, dict[str, Any]]:
    """Ejecuta contratos Pydantic + Silver + Gold (en transacción) + checks de calidad."""
    cfg = settings or Settings()

    contract_reports: list[ContractReport] = []
    if validate_contracts:
        for ep in CONTRACT_REGISTRY:
            rep = validate_bronze_endpoint(cfg.bronze_dir, cfg.quarantine_dir, ep)
            contract_reports.append(rep)
            logger.info(
                "Contrato %s: total=%d, válidos=%d, cuarentena=%d, drift=%s",
                rep.endpoint,
                rep.total_rows,
                rep.valid_rows,
                rep.quarantined_rows,
                rep.extra_fields or "ninguno",
            )

    owns_conn = conn is None
    if owns_conn:
        cfg.warehouse_path.parent.mkdir(parents=True, exist_ok=True)
        db = duckdb.connect(str(cfg.warehouse_path))
    else:
        db = conn

    try:
        # Silver
        _execute_sql_dir(db, cfg.sql_dir / "silver", cfg)

        # Gold dentro de transacción para garantizar atomicidad
        db.execute("BEGIN TRANSACTION;")
        try:
            _execute_sql_dir(db, cfg.sql_dir / "gold", cfg)
            db.execute("COMMIT;")
        except Exception:
            db.execute("ROLLBACK;")
            raise

        quality_report = run_quality_checks(db, contract_reports=contract_reports)
        if owns_conn:
            quality_report.save(cfg.warehouse_path.parent / "quality_report.json")

        # Resumen de tabla ejecutiva y conteo de señales
        exec_row = db.execute("SELECT * FROM mart_resumen_ejecutivo").fetchone()
        exec_cols = [d[0] for d in db.execute("SELECT * FROM mart_resumen_ejecutivo").description]
        summary = dict(zip(exec_cols, exec_row, strict=True)) if exec_row else {}

        sig_rows = db.execute(
            "SELECT signal_type, COUNT(*) AS n "
            "FROM gold_signals GROUP BY signal_type ORDER BY n DESC"
        ).fetchall()
        summary["signals_by_type"] = {row[0]: int(row[1]) for row in sig_rows}
        summary["total_signals"] = sum(summary["signals_by_type"].values())

        return quality_report, summary
    finally:
        if owns_conn:
            db.close()
