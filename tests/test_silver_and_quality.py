"""Tests de capa Silver, idempotencia, exclusión de PII y checks de calidad."""

from __future__ import annotations

from pathlib import Path

import duckdb

from rd_procurement.config import Settings
from rd_procurement.transform.warehouse import run_transform
from tests.conftest import write_bronze_dataset


def test_silver_dedup_idempotency_no_pii_and_quality_flags(tmp_path: Path) -> None:
    # Run 1
    write_bronze_dataset(
        tmp_path,
        run_id="20261201T100000Z",
        ingested_at="2026-12-01T10:00:00+00:00",
        procesos=[
            {
                "codigo_proceso": "PROC-DUP",
                "codigo_unidad_compra": 1,
                "modalidad": "Contratación Menor",
                "objeto_proceso": "Servicios",
                "divisa": "DOP",
                "monto_estimado": 100000,
                "fecha_publicacion": "2026-11-10T10:00:00Z",
                "fecha_fin_recepcion_ofertas": "2026-11-15T10:00:00Z",
            },
            {
                "codigo_proceso": "PROC-NEG",
                "codigo_unidad_compra": 1,
                "modalidad": "Compras por Debajo del Umbral",
                "objeto_proceso": "Bienes",
                "divisa": "DOP",
                "monto_estimado": 50000,
                # Cierre anterior a publicación -> duración negativa
                "fecha_publicacion": "2026-11-10T12:00:00Z",
                "fecha_fin_recepcion_ofertas": "2026-11-10T10:00:00Z",
            },
        ],
        contratos=[
            {
                "codigo_contrato": "CONT-1",
                "codigo_proceso": "PROC-DUP",
                "codigo_unidad_compra": "1",
                "rpe": "9001",
                "razon_social": "Suplidora Alpha, SRL",
                "estado_contrato": "Activo",
                "estado_adjudicacion": "Confirmada y enviada",
                "fecha_adjudicacion": "2026-11-20T10:00:00Z",
                "divisa": "DOP",
                "valor_contratado": 95000,
            }
        ],
        ofertas=[
            {
                "id_oferta": "OF-1",
                "codigo_proceso": "PROC-DUP",
                "codigo_unidad_compra": 1,
                "rpe": 9001,
                "razon_social": "Suplidora Alpha, SRL",
                "valor_oferta": 95000,
                "estado_oferta": "Cargada",
                "fecha_creacion": "2026-11-12T10:00:00Z",
                "fecha_entrega_oferta": "2027-02-28T00:00:00Z",
            }
        ],
    )
    # Run 2 actualiza PROC-DUP (debe prevalecer sobre Run 1 sin duplicar)
    write_bronze_dataset(
        tmp_path,
        run_id="20261202T100000Z",
        ingested_at="2026-12-02T10:00:00+00:00",
        procesos=[
            {
                "codigo_proceso": "PROC-DUP",
                "codigo_unidad_compra": 1,
                "modalidad": "Contratación Menor",
                "objeto_proceso": "Servicios",
                "divisa": "DOP",
                "monto_estimado": 120000,
                "fecha_publicacion": "2026-11-10T10:00:00Z",
                "fecha_fin_recepcion_ofertas": "2026-11-15T10:00:00Z",
            }
        ],
    )

    settings = Settings(data_dir=tmp_path, cohort_maturation_days=0)
    conn = duckdb.connect(":memory:")
    try:
        report1, summary1 = run_transform(settings, conn=conn)
        report2, summary2 = run_transform(settings, conn=conn)

        # Idempotencia
        assert summary1 == summary2
        assert summary1["total_procesos"] == 2
        assert not report1.has_errors
        assert not report2.has_errors

        # Último run_id prevalece en deduplicación
        monto = conn.execute(
            "SELECT monto_estimado FROM fct_procesos WHERE codigo_proceso = 'PROC-DUP'"
        ).fetchone()[0]
        assert monto == 120000.0

        # Divisa heredada en ofertas
        divisa_of = conn.execute(
            "SELECT divisa_heredada FROM fct_ofertas WHERE id_oferta = 'OF-1'"
        ).fetchone()[0]
        assert divisa_of == "DOP"

        # Checks de calidad detectan duración negativa y fecha futura de oferta
        checks = {c.name: c for c in report1.checks}
        assert checks["no_pii_in_gold"].passed is True
        assert checks["procesos_duracion_negativa"].value == 1
        assert checks["ofertas_fecha_entrega_futura"].value == 1
    finally:
        conn.close()
