"""Tests de la API REST FastAPI (endpoints, paginación, seguridad y solo lectura)."""

from __future__ import annotations

import asyncio
from pathlib import Path

import httpx
from fastapi import FastAPI

from rd_procurement.api.main import create_app
from rd_procurement.config import Settings
from rd_procurement.transform.warehouse import run_transform
from tests.conftest import write_bronze_dataset


def _build_test_app(tmp_path: Path) -> FastAPI:
    write_bronze_dataset(
        tmp_path,
        procesos=[
            {
                "codigo_proceso": "API-PROC-1",
                "codigo_unidad_compra": 1,
                "modalidad": "Contratación Menor",
                "objeto_proceso": "Bienes",
                "divisa": "DOP",
                "monto_estimado": 100_000,
                "fecha_publicacion": "2026-11-01T10:00:00Z",
                "fecha_fin_recepcion_ofertas": "2026-11-05T10:00:00Z",
                "url": "https://comunidad.comprasdominicana.gob.do/demo/API-PROC-1",
            }
        ],
        contratos=[
            {
                "codigo_contrato": "API-CONT-1",
                "codigo_proceso": "API-PROC-1",
                "codigo_unidad_compra": "1",
                "rpe": "5001",
                "razon_social": "Suplidora API, SRL",
                "estado_contrato": "Activo",
                "estado_adjudicacion": "Confirmada",
                "fecha_adjudicacion": "2026-11-10T10:00:00Z",
                "divisa": "DOP",
                "valor_contratado": 150_000,
                "url_contrato": "javascript:alert(1)",
            }
        ],
        ofertas=[
            {
                "id_oferta": "API-OF-1",
                "codigo_proceso": "API-PROC-1",
                "codigo_unidad_compra": 1,
                "rpe": 5001,
                "estado_oferta": "Cargada",
                "fecha_creacion": "2026-11-02T10:00:00Z",
            }
        ],
    )
    settings = Settings(data_dir=tmp_path, cohort_maturation_days=0)
    run_transform(settings)
    return create_app(settings)


def test_api_health_kpis_instituciones_signals_and_detail(tmp_path: Path) -> None:
    app = _build_test_app(tmp_path)

    async def _run() -> None:
        transport = httpx.ASGITransport(app=app)
        async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
            r_health = await client.get("/health")
            assert r_health.status_code == 200
            assert r_health.headers["X-Content-Type-Options"] == "nosniff"
            assert r_health.headers["X-Frame-Options"] == "DENY"
            assert r_health.json()["status"] == "ok"
            assert r_health.json()["mode"] == "duckdb_read_only"

            r_kpis = await client.get("/kpis")
            assert r_kpis.status_code == 200
            kpis = r_kpis.json()
            assert kpis["total_procesos"] == 1
            assert kpis["monto_total_dop"] == 150000.0
            assert "award_above_estimate" in kpis["signals_by_type"]

            r_inst = await client.get("/instituciones", params={"search": "Demo", "limit": 5})
            assert r_inst.status_code == 200
            assert len(r_inst.json()) == 1
            assert r_inst.json()[0]["unidad_compra"] == "Ministerio Demo"

            r_sig = await client.get("/signals", params={"signal_type": "award_above_estimate"})
            assert r_sig.status_code == 200
            assert r_sig.json()["total"] == 1

            r_proc = await client.get("/procesos/API-PROC-1")
            assert r_proc.status_code == 200
            detail = r_proc.json()
            assert detail["proceso"]["codigo_proceso"] == "API-PROC-1"
            # URL maliciosa javascript: debe ser sanitizada a None
            assert detail["contratos"][0]["url_contrato"] is None
            assert len(detail["ofertas"]) == 1

    asyncio.run(_run())


def test_api_security_validation_blocks_bad_order_and_sqli(tmp_path: Path) -> None:
    app = _build_test_app(tmp_path)

    async def _run() -> None:
        transport = httpx.ASGITransport(app=app)
        async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
            # Intento de inyección en order_by -> 422 por allow-list Literal
            r_bad_order = await client.get(
                "/instituciones", params={"order_by": "1; DROP TABLE fct_procesos"}
            )
            assert r_bad_order.status_code == 422

            # Límite fuera de rango -> 422
            r_bad_limit = await client.get("/signals", params={"limit": 99999})
            assert r_bad_limit.status_code == 422

            # Intento de SQLi en código de proceso -> 404 seguro (query parametrizada)
            r_sqli = await client.get("/procesos/' OR '1'='1")
            assert r_sqli.status_code == 404

    asyncio.run(_run())
