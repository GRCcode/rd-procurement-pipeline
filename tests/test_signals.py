"""Tests positivos y negativos para cada una de las 6 señales de riesgo + verificación dirigida."""

from __future__ import annotations

from datetime import datetime, timedelta
from pathlib import Path

import duckdb
import httpx
import respx

from rd_procurement.config import Settings
from rd_procurement.extract.client import DGCPClient
from rd_procurement.transform.verify import verify_single_bid_signals
from rd_procurement.transform.warehouse import run_transform
from tests.conftest import write_bronze_dataset


def _iso(dt: datetime) -> str:
    return dt.strftime("%Y-%m-%dT%H:%M:%SZ")


def test_single_bid_and_directed_verification(tmp_path: Path) -> None:
    t0 = datetime(2026, 10, 1, 10, 0)
    write_bronze_dataset(
        tmp_path,
        procesos=[
            # Competitivo, 1 oferente -> DEBE disparar single_bid
            {
                "codigo_proceso": "COMP-ONE",
                "codigo_unidad_compra": 1,
                "modalidad": "Contratación Menor",
                "objeto_proceso": "Servicios",
                "divisa": "DOP",
                "monto_estimado": 500000,
                "fecha_publicacion": _iso(t0),
                "fecha_fin_recepcion_ofertas": _iso(t0 + timedelta(hours=120)),
            },
            # Competitivo, 2 oferentes -> NO debe disparar
            {
                "codigo_proceso": "COMP-TWO",
                "codigo_unidad_compra": 1,
                "modalidad": "Contratación Menor",
                "objeto_proceso": "Servicios",
                "divisa": "DOP",
                "monto_estimado": 500000,
                "fecha_publicacion": _iso(t0 + timedelta(days=1)),
                "fecha_fin_recepcion_ofertas": _iso(t0 + timedelta(days=6)),
            },
            # No competitivo (mínima cuantía), 1 oferente -> NO debe disparar
            {
                "codigo_proceso": "MINIMA-ONE",
                "codigo_unidad_compra": 1,
                "modalidad": "Compras por Debajo del Umbral",
                "objeto_proceso": "Bienes",
                "divisa": "DOP",
                "monto_estimado": 50000,
                "fecha_publicacion": _iso(t0 + timedelta(days=2)),
                "fecha_fin_recepcion_ofertas": _iso(t0 + timedelta(days=2, hours=1)),
            },
            # Competitivo, 1 oferente, pero contrato CANCELADO -> NO debe disparar
            {
                "codigo_proceso": "COMP-CANCELLED",
                "codigo_unidad_compra": 1,
                "modalidad": "Contratación Menor",
                "objeto_proceso": "Servicios",
                "divisa": "DOP",
                "monto_estimado": 500000,
                "fecha_publicacion": _iso(t0 + timedelta(days=3)),
                "fecha_fin_recepcion_ofertas": _iso(t0 + timedelta(days=8)),
            },
        ],
        contratos=[
            {
                "codigo_contrato": "C-1",
                "codigo_proceso": "COMP-ONE",
                "codigo_unidad_compra": 1,
                "rpe": "101",
                "estado_contrato": "Activo",
                "estado_adjudicacion": "Confirmada y enviada",
                "fecha_adjudicacion": _iso(t0 + timedelta(days=10)),
                "divisa": "DOP",
                "valor_contratado": 490000,
            },
            {
                "codigo_contrato": "C-2",
                "codigo_proceso": "COMP-TWO",
                "codigo_unidad_compra": 1,
                "rpe": "101",
                "estado_contrato": "Activo",
                "estado_adjudicacion": "Confirmada y enviada",
                "fecha_adjudicacion": _iso(t0 + timedelta(days=10)),
                "divisa": "DOP",
                "valor_contratado": 480000,
            },
            {
                "codigo_contrato": "C-3",
                "codigo_proceso": "MINIMA-ONE",
                "codigo_unidad_compra": 1,
                "rpe": "101",
                "estado_contrato": "Activo",
                "estado_adjudicacion": "Confirmada y enviada",
                "fecha_adjudicacion": _iso(t0 + timedelta(days=10)),
                "divisa": "DOP",
                "valor_contratado": 45000,
            },
            {
                "codigo_contrato": "C-4",
                "codigo_proceso": "COMP-CANCELLED",
                "codigo_unidad_compra": 1,
                "rpe": "101",
                "estado_contrato": "Cancelado",
                "estado_adjudicacion": "Cancelada",
                "fecha_adjudicacion": _iso(t0 + timedelta(days=10)),
                "divisa": "DOP",
                "valor_contratado": 490000,
            },
        ],
        ofertas=[
            {
                "id_oferta": "O-1",
                "codigo_proceso": "COMP-ONE",
                "rpe": "101",
                "estado_oferta": "Cargada",
                "fecha_creacion": _iso(t0),
            },
            {
                "id_oferta": "O-2A",
                "codigo_proceso": "COMP-TWO",
                "rpe": "101",
                "estado_oferta": "Cargada",
                "fecha_creacion": _iso(t0 + timedelta(days=1)),
            },
            {
                "id_oferta": "O-2B",
                "codigo_proceso": "COMP-TWO",
                "rpe": "102",
                "estado_oferta": "Cargada",
                "fecha_creacion": _iso(t0 + timedelta(days=1)),
            },
            {
                "id_oferta": "O-3",
                "codigo_proceso": "MINIMA-ONE",
                "rpe": "101",
                "estado_oferta": "Cargada",
                "fecha_creacion": _iso(t0 + timedelta(days=2)),
            },
            {
                "id_oferta": "O-4",
                "codigo_proceso": "COMP-CANCELLED",
                "rpe": "101",
                "estado_oferta": "Cargada",
                "fecha_creacion": _iso(t0 + timedelta(days=3)),
            },
        ],
    )

    settings = Settings(
        api_base_url="https://mock.dgcp.test",
        data_dir=tmp_path,
        cohort_maturation_days=0,
        throttle_s=0.0,
    )
    conn = duckdb.connect(":memory:")
    try:
        run_transform(settings, conn=conn)
        rows = conn.execute(
            "SELECT codigo_proceso, verified FROM gold_signals WHERE signal_type = 'single_bid'"
        ).fetchall()
        assert rows == [("COMP-ONE", None)]

        # Verificación dirigida: la API revela que en realidad hubo 2 oferentes -> descartado
        with respx.mock:
            respx.get(
                "https://mock.dgcp.test/ofertas",
                params={"page": "1", "limit": "100", "proceso": "COMP-ONE"},
            ).mock(
                return_value=httpx.Response(
                    200,
                    json={
                        "payload": {
                            "content": [
                                {"id_oferta": "O-1", "rpe": "101", "estado_oferta": "Cargada"},
                                {"id_oferta": "O-9", "rpe": "999", "estado_oferta": "Cargada"},
                            ]
                        },
                        "pages": 1,
                    },
                )
            )
            with DGCPClient(settings) as client:
                vres = verify_single_bid_signals(settings, client=client, conn=conn)

        assert vres.checked == 1
        assert vres.dismissed == 1
        assert vres.confirmed == 0
        verified_flag = conn.execute(
            "SELECT verified FROM gold_signals "
            "WHERE signal_type = 'single_bid' AND codigo_proceso = 'COMP-ONE'"
        ).fetchone()[0]
        assert verified_flag is False
    finally:
        conn.close()


def test_award_above_estimate_positive_and_negative(tmp_path: Path) -> None:
    write_bronze_dataset(
        tmp_path,
        procesos=[
            # Suma de 2 contratos (70k + 60k = 130k) > 100k * 1.15 -> DEBE disparar
            {
                "codigo_proceso": "PROC-OVER",
                "codigo_unidad_compra": 1,
                "modalidad": "Contratación Menor",
                "objeto_proceso": "Bienes",
                "divisa": "DOP",
                "monto_estimado": 100000,
                "fecha_publicacion": "2026-11-01T10:00:00Z",
            },
            # Proceso en USD -> NO debe evaluarse ni disparar
            {
                "codigo_proceso": "PROC-USD",
                "codigo_unidad_compra": 1,
                "modalidad": "Contratación Menor",
                "objeto_proceso": "Bienes",
                "divisa": "USD",
                "monto_estimado": 1000,
                "fecha_publicacion": "2026-11-01T10:00:00Z",
            },
            # Contrato dentro de tolerancia (110k <= 115k) -> NO debe disparar
            {
                "codigo_proceso": "PROC-OK",
                "codigo_unidad_compra": 1,
                "modalidad": "Contratación Menor",
                "objeto_proceso": "Bienes",
                "divisa": "DOP",
                "monto_estimado": 100000,
                "fecha_publicacion": "2026-11-01T10:00:00Z",
            },
        ],
        contratos=[
            {
                "codigo_contrato": "C-OV-1",
                "codigo_proceso": "PROC-OVER",
                "codigo_unidad_compra": 1,
                "rpe": "201",
                "estado_contrato": "Activo",
                "estado_adjudicacion": "Confirmada",
                "fecha_adjudicacion": "2026-11-10T10:00:00Z",
                "divisa": "DOP",
                "valor_contratado": 70000,
            },
            {
                "codigo_contrato": "C-OV-2",
                "codigo_proceso": "PROC-OVER",
                "codigo_unidad_compra": 1,
                "rpe": "202",
                "estado_contrato": "Activo",
                "estado_adjudicacion": "Confirmada",
                "fecha_adjudicacion": "2026-11-10T10:00:00Z",
                "divisa": "DOP",
                "valor_contratado": 60000,
            },
            {
                "codigo_contrato": "C-USD",
                "codigo_proceso": "PROC-USD",
                "codigo_unidad_compra": 1,
                "rpe": "203",
                "estado_contrato": "Activo",
                "estado_adjudicacion": "Confirmada",
                "fecha_adjudicacion": "2026-11-10T10:00:00Z",
                "divisa": "USD",
                "valor_contratado": 5000,
            },
            {
                "codigo_contrato": "C-OK",
                "codigo_proceso": "PROC-OK",
                "codigo_unidad_compra": 1,
                "rpe": "204",
                "estado_contrato": "Activo",
                "estado_adjudicacion": "Confirmada",
                "fecha_adjudicacion": "2026-11-10T10:00:00Z",
                "divisa": "DOP",
                "valor_contratado": 110000,
            },
        ],
    )

    settings = Settings(data_dir=tmp_path, cohort_maturation_days=0)
    conn = duckdb.connect(":memory:")
    try:
        run_transform(settings, conn=conn)
        res = conn.execute(
            "SELECT codigo_proceso FROM gold_signals WHERE signal_type = 'award_above_estimate'"
        ).fetchall()
        assert res == [("PROC-OVER",)]
    finally:
        conn.close()


def test_amount_outlier_and_short_window_and_zero_mad_guard(tmp_path: Path) -> None:
    t0 = datetime(2026, 10, 1, 10, 0)
    procesos = []
    contratos = []

    # Grupo 1 (Bienes, contratacion_menor): 31 contratos variados + 1 outlier extremo
    for i in range(31):
        code = f"P-VAR-{i}"
        val = 300_000 + (i % 7) * 15_000
        hours = 144 if i > 0 else 4  # i=0 tiene plazo ultra-corto (4h vs 144h)
        procesos.append(
            {
                "codigo_proceso": code,
                "codigo_unidad_compra": 1,
                "modalidad": "Contratación Menor",
                "objeto_proceso": "Bienes",
                "divisa": "DOP",
                "monto_estimado": val,
                "fecha_publicacion": _iso(t0 + timedelta(hours=i)),
                "fecha_fin_recepcion_ofertas": _iso(t0 + timedelta(hours=i + hours)),
            }
        )
        contratos.append(
            {
                "codigo_contrato": f"C-VAR-{i}",
                "codigo_proceso": code,
                "codigo_unidad_compra": 1,
                "rpe": f"RPE-{i}",
                "estado_contrato": "Activo",
                "estado_adjudicacion": "Confirmada",
                "fecha_adjudicacion": _iso(t0 + timedelta(days=5)),
                "divisa": "DOP",
                "valor_contratado": val,
            }
        )

    # Outlier extremo
    procesos.append(
        {
            "codigo_proceso": "P-OUTLIER",
            "codigo_unidad_compra": 1,
            "modalidad": "Contratación Menor",
            "objeto_proceso": "Bienes",
            "divisa": "DOP",
            "monto_estimado": 50_000_000,
            "fecha_publicacion": _iso(t0 + timedelta(days=2)),
            "fecha_fin_recepcion_ofertas": _iso(t0 + timedelta(days=8)),
        }
    )
    contratos.append(
        {
            "codigo_contrato": "C-OUTLIER",
            "codigo_proceso": "P-OUTLIER",
            "codigo_unidad_compra": 1,
            "rpe": "RPE-OUT",
            "estado_contrato": "Activo",
            "estado_adjudicacion": "Confirmada",
            "fecha_adjudicacion": _iso(t0 + timedelta(days=5)),
            "divisa": "DOP",
            "valor_contratado": 50_000_000,
        }
    )

    # Grupo 2 (Servicios, contratacion_menor): 31 contratos IDÉNTICOS (MAD=0 -> sin error)
    for i in range(31):
        code = f"P-CONST-{i}"
        procesos.append(
            {
                "codigo_proceso": code,
                "codigo_unidad_compra": 1,
                "modalidad": "Contratación Menor",
                "objeto_proceso": "Servicios",
                "divisa": "DOP",
                "monto_estimado": 500_000,
                "fecha_publicacion": _iso(t0 + timedelta(hours=i)),
                "fecha_fin_recepcion_ofertas": _iso(t0 + timedelta(hours=i + 144)),
            }
        )
        contratos.append(
            {
                "codigo_contrato": f"C-CONST-{i}",
                "codigo_proceso": code,
                "codigo_unidad_compra": 1,
                "rpe": f"RPE-C-{i}",
                "estado_contrato": "Activo",
                "estado_adjudicacion": "Confirmada",
                "fecha_adjudicacion": _iso(t0 + timedelta(days=5)),
                "divisa": "DOP",
                "valor_contratado": 500_000,
            }
        )

    write_bronze_dataset(tmp_path, procesos=procesos, contratos=contratos)
    settings = Settings(data_dir=tmp_path, cohort_maturation_days=0)
    conn = duckdb.connect(":memory:")
    try:
        run_transform(settings, conn=conn)
        outliers = [
            r[0]
            for r in conn.execute(
                "SELECT codigo_proceso FROM gold_signals WHERE signal_type = 'amount_outlier'"
            ).fetchall()
        ]
        short_w = [
            r[0]
            for r in conn.execute(
                "SELECT codigo_proceso FROM gold_signals "
                "WHERE signal_type = 'short_window_vs_peers'"
            ).fetchall()
        ]
        assert outliers == ["P-OUTLIER"]
        assert short_w == ["P-VAR-0"]
    finally:
        conn.close()


def test_supplier_concentration_and_possible_split(tmp_path: Path) -> None:
    t0 = datetime(2026, 11, 1, 10, 0)
    procesos = []
    contratos = []

    # 3 contratos de mínima cuantía en 10 días sumando 300k (> 268,111.37) -> possible_split
    for i in range(3):
        code = f"P-SPLIT-{i}"
        procesos.append(
            {
                "codigo_proceso": code,
                "codigo_unidad_compra": 1,
                "modalidad": "Contratación Directa Sujeta al Umbral",
                "objeto_proceso": "Bienes",
                "divisa": "DOP",
                "monto_estimado": 100_000,
                "fecha_publicacion": _iso(t0 + timedelta(days=i * 3)),
            }
        )
        contratos.append(
            {
                "codigo_contrato": f"C-SPLIT-{i}",
                "codigo_proceso": code,
                "codigo_unidad_compra": 1,
                "rpe": "RPE-DOMINANT",
                "estado_contrato": "Activo",
                "estado_adjudicacion": "Confirmada",
                "fecha_adjudicacion": _iso(t0 + timedelta(days=i * 3 + 1)),
                "divisa": "DOP",
                "valor_contratado": 100_000,
            }
        )

    # 7 contratos pequeños adicionales a otros proveedores para llegar a 10 en unidad 1
    # RPE-DOMINANT tendrá 300k / (300k + 7*10k) = 81% > 40% -> supplier_concentration
    for i in range(7):
        code = f"P-OTHER-{i}"
        procesos.append(
            {
                "codigo_proceso": code,
                "codigo_unidad_compra": 1,
                "modalidad": "Compras por Debajo del Umbral",
                "objeto_proceso": "Servicios",
                "divisa": "DOP",
                "monto_estimado": 10_000,
                "fecha_publicacion": _iso(t0 + timedelta(days=i)),
            }
        )
        contratos.append(
            {
                "codigo_contrato": f"C-OTHER-{i}",
                "codigo_proceso": code,
                "codigo_unidad_compra": 1,
                "rpe": f"RPE-SMALL-{i}",
                "estado_contrato": "Activo",
                "estado_adjudicacion": "Confirmada",
                "fecha_adjudicacion": _iso(t0 + timedelta(days=i + 1)),
                "divisa": "DOP",
                "valor_contratado": 10_000,
            }
        )

    # Caso negativo de split: 3 contratos separados > 30 días entre sí -> NO debe disparar
    for i, day_offset in enumerate((0, 40, 80)):
        code = f"P-SPREAD-{i}"
        procesos.append(
            {
                "codigo_proceso": code,
                "codigo_unidad_compra": 2,
                "modalidad": "Contratación Directa Sujeta al Umbral",
                "objeto_proceso": "Bienes",
                "divisa": "DOP",
                "monto_estimado": 120_000,
                "fecha_publicacion": _iso(datetime(2026, 6, 1) + timedelta(days=day_offset)),
            }
        )
        contratos.append(
            {
                "codigo_contrato": f"C-SPREAD-{i}",
                "codigo_proceso": code,
                "codigo_unidad_compra": 2,
                "rpe": "RPE-SPREAD",
                "estado_contrato": "Activo",
                "estado_adjudicacion": "Confirmada",
                "fecha_adjudicacion": _iso(datetime(2026, 6, 2) + timedelta(days=day_offset)),
                "divisa": "DOP",
                "valor_contratado": 120_000,
            }
        )

    write_bronze_dataset(tmp_path, procesos=procesos, contratos=contratos)
    settings = Settings(data_dir=tmp_path, cohort_maturation_days=0)
    conn = duckdb.connect(":memory:")
    try:
        run_transform(settings, conn=conn)
        splits = conn.execute(
            "SELECT rpe, codigo_unidad_compra FROM gold_signals "
            "WHERE signal_type = 'possible_split'"
        ).fetchall()
        conc = conn.execute(
            "SELECT rpe, codigo_unidad_compra FROM gold_signals "
            "WHERE signal_type = 'supplier_concentration'"
        ).fetchall()

        assert splits == [("RPE-DOMINANT", 1)]
        assert conc == [("RPE-DOMINANT", 1)]
    finally:
        conn.close()
