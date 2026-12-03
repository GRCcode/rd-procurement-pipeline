"""Checks automatizados de calidad de datos (errores bloqueantes vs advertencias)."""

from __future__ import annotations

import logging
from datetime import UTC, datetime
from pathlib import Path
from typing import Literal

import duckdb
from pydantic import BaseModel, Field

from rd_procurement.contracts.models import ContractReport

logger = logging.getLogger(__name__)

PII_FORBIDDEN_COLUMNS = {
    "telefono",
    "telefono_comercial",
    "celular_comercial",
    "telefono_contacto",
    "celular_contacto",
    "correo",
    "correo_notificaciones",
    "correo_comercial",
    "correo_contacto",
    "direccion",
}


class QualityCheckResult(BaseModel):
    """Resultado de un chequeo individual de calidad."""

    name: str
    severity: Literal["error", "warning", "info"]
    passed: bool
    value: float | int
    detail: str


class QualityReport(BaseModel):
    """Reporte consolidado de calidad de datos de una corrida."""

    generated_at: datetime = Field(default_factory=lambda: datetime.now(UTC))
    checks: list[QualityCheckResult] = Field(default_factory=list)
    contracts: list[ContractReport] = Field(default_factory=list)

    @property
    def has_errors(self) -> bool:
        return any(c.severity == "error" and not c.passed for c in self.checks)

    @property
    def warnings_count(self) -> int:
        return sum(1 for c in self.checks if c.severity == "warning" and not c.passed)

    def save(self, path: Path) -> Path:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(self.model_dump_json(indent=2), encoding="utf-8")
        return path


def _scalar(conn: duckdb.DuckDBPyConnection, sql: str) -> float | int:
    row = conn.execute(sql).fetchone()
    if row is None or row[0] is None:
        return 0
    return row[0]


def run_quality_checks(
    conn: duckdb.DuckDBPyConnection,
    contract_reports: list[ContractReport] | None = None,
) -> QualityReport:
    """Ejecuta todos los checks de calidad sobre Silver y Gold."""
    checks: list[QualityCheckResult] = []

    # 1. Errores bloqueantes: llaves primarias únicas y no nulas en Silver
    pk_specs = [
        ("silver_unidades_compra", "codigo_unidad_compra"),
        ("silver_procesos", "codigo_proceso"),
        ("silver_contratos", "codigo_contrato"),
        ("silver_ofertas", "id_oferta"),
    ]
    for table, pk in pk_specs:
        dups = int(
            _scalar(
                conn,
                f"SELECT COUNT(*) - COUNT(DISTINCT {pk}) FROM {table}",
            )
        )
        nulls = int(_scalar(conn, f"SELECT COUNT(*) FROM {table} WHERE {pk} IS NULL"))
        checks.append(
            QualityCheckResult(
                name=f"pk_unique_{table}",
                severity="error",
                passed=(dups == 0 and nulls == 0),
                value=dups + nulls,
                detail=f"{table}.{pk}: duplicados={dups}, nulos={nulls}",
            )
        )

    # 2. Error bloqueante: ausencia de columnas PII en tablas Gold
    gold_tables = [
        "dim_unidad_compra",
        "dim_proveedor",
        "fct_procesos",
        "fct_contratos",
        "fct_ofertas",
        "gold_signals",
    ]
    pii_found: list[str] = []
    for table in gold_tables:
        cols = {r[0].lower() for r in conn.execute(f"DESCRIBE {table}").fetchall()}
        overlap = cols & PII_FORBIDDEN_COLUMNS
        for col in sorted(overlap):
            pii_found.append(f"{table}.{col}")

    checks.append(
        QualityCheckResult(
            name="no_pii_in_gold",
            severity="error",
            passed=(len(pii_found) == 0),
            value=len(pii_found),
            detail="Sin columnas de contacto personal en Gold"
            if not pii_found
            else f"Columnas PII detectadas: {', '.join(pii_found)}",
        )
    )

    # 3. Advertencias de dominio y calidad real
    neg_dur = int(
        _scalar(conn, "SELECT COUNT(*) FROM silver_procesos WHERE flag_duracion_negativa")
    )
    checks.append(
        QualityCheckResult(
            name="procesos_duracion_negativa",
            severity="warning",
            passed=(neg_dur == 0),
            value=neg_dur,
            detail=f"Procesos con fin de recepción anterior a publicación: {neg_dur}",
        )
    )

    bad_montos_proc = int(
        _scalar(conn, "SELECT COUNT(*) FROM silver_procesos WHERE flag_monto_invalido")
    )
    bad_montos_cont = int(
        _scalar(conn, "SELECT COUNT(*) FROM silver_contratos WHERE flag_monto_invalido")
    )
    checks.append(
        QualityCheckResult(
            name="montos_nulos_o_no_positivos",
            severity="warning",
            passed=(bad_montos_proc + bad_montos_cont == 0),
            value=bad_montos_proc + bad_montos_cont,
            detail=f"Montos <=0 o nulos: procesos={bad_montos_proc}, contratos={bad_montos_cont}",
        )
    )

    fut_ofertas = int(
        _scalar(conn, "SELECT COUNT(*) FROM silver_ofertas WHERE flag_fecha_entrega_futura")
    )
    checks.append(
        QualityCheckResult(
            name="ofertas_fecha_entrega_futura",
            severity="warning",
            passed=(fut_ofertas == 0),
            value=fut_ofertas,
            detail=f"Ofertas con fecha_entrega_oferta > ingesta (por investigar): {fut_ofertas}",
        )
    )

    rpe_conflicts = int(
        _scalar(
            conn,
            """
            SELECT COUNT(*) FROM (
                SELECT rpe
                FROM (
                    SELECT rpe, razon_social
                    FROM silver_contratos
                    WHERE rpe IS NOT NULL AND razon_social IS NOT NULL
                    UNION ALL
                    SELECT rpe, razon_social
                    FROM silver_ofertas
                    WHERE rpe IS NOT NULL AND razon_social IS NOT NULL
                )
                GROUP BY rpe
                HAVING COUNT(DISTINCT razon_social) > 1
            )
            """,
        )
    )
    checks.append(
        QualityCheckResult(
            name="rpe_multiple_razon_social",
            severity="warning",
            passed=(rpe_conflicts == 0),
            value=rpe_conflicts,
            detail=f"RPEs con más de una razón social distinta: {rpe_conflicts}",
        )
    )

    # Cobertura de cruce (info)
    cov_contratos = float(
        _scalar(
            conn,
            """
            SELECT ROUND(
                100.0 * COUNT(
                    DISTINCT CASE WHEN p.codigo_proceso IS NOT NULL THEN c.codigo_proceso END
                ) / NULLIF(COUNT(DISTINCT c.codigo_proceso), 0),
                2
            )
            FROM fct_contratos c
            LEFT JOIN fct_procesos p ON c.codigo_proceso = p.codigo_proceso
            """,
        )
    )
    checks.append(
        QualityCheckResult(
            name="cobertura_contratos_en_procesos_pct",
            severity="info",
            passed=True,
            value=cov_contratos,
            detail=f"Cobertura de procesos referenciados por contratos: {cov_contratos}%",
        )
    )

    cov_ofertas = float(
        _scalar(
            conn,
            """
            SELECT ROUND(
                100.0 * COUNT(
                    DISTINCT CASE WHEN p.codigo_proceso IS NOT NULL THEN o.codigo_proceso END
                ) / NULLIF(COUNT(DISTINCT o.codigo_proceso), 0),
                2
            )
            FROM fct_ofertas o
            LEFT JOIN fct_procesos p ON o.codigo_proceso = p.codigo_proceso
            """,
        )
    )
    checks.append(
        QualityCheckResult(
            name="cobertura_ofertas_en_procesos_pct",
            severity="info",
            passed=True,
            value=cov_ofertas,
            detail=f"Cobertura de procesos referenciados por ofertas: {cov_ofertas}%",
        )
    )

    return QualityReport(checks=checks, contracts=contract_reports or [])
