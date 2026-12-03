"""Genera el dataset demo offline en tests/fixtures/demo_data/bronze/ (una sola vez)."""

from __future__ import annotations

import gzip
import json
from datetime import datetime, timedelta
from pathlib import Path

ROOT = Path(__file__).resolve().parents[0] / "demo_data" / "bronze"
RUN_ID = "20261202T120000Z"
INGESTED_AT = "2026-12-02T12:00:00+00:00"


def _iso(dt: datetime) -> str:
    return dt.strftime("%Y-%m-%dT%H:%M:%SZ")


def _dump(endpoint: str, rows: list[dict]) -> None:
    out_dir = ROOT / endpoint / f"run_id={RUN_ID}"
    out_dir.mkdir(parents=True, exist_ok=True)
    with gzip.open(out_dir / "page_0001.jsonl.gz", "wt", encoding="utf-8") as fh:
        for r in rows:
            rec = dict(r)
            rec["_run_id"] = RUN_ID
            rec["_ingested_at"] = INGESTED_AT
            fh.write(json.dumps(rec, ensure_ascii=False) + "\n")


def main() -> None:
    t0 = datetime(2026, 11, 1, 9, 0)
    unidades = [
        {
            "codigo_unidad_compra": 1,
            "unidad_compra": "Ministerio de Educación (Demo)",
            "acronimo": "MINERD",
            "tipo": "Institución",
            "estado": "ACTIVA",
            "fecha_registro": "2010-01-01T00:00:00Z",
            "telefono": "809-555-0001",
            "correo": "compras@demo.gob.do",
        },
        {
            "codigo_unidad_compra": 2,
            "unidad_compra": "Servicio Nacional de Salud (Demo)",
            "acronimo": "SNS",
            "tipo": "Institución",
            "estado": "ACTIVA",
            "fecha_registro": "2012-05-10T00:00:00Z",
        },
    ]

    procesos: list[dict] = []
    contratos: list[dict] = []
    ofertas: list[dict] = []

    # 12 procesos competitivos: incluye plazo corto, outlier, single_bid y overrun
    for i in range(12):
        code = f"MINERD-CM-2026-{i:03d}"
        val = 320_000 + (i % 5) * 20_000
        hours = 144 if i > 0 else 3  # i=0 dispara short_window_vs_peers
        procesos.append(
            {
                "codigo_proceso": code,
                "codigo_unidad_compra": 1,
                "modalidad": "Contratación Menor",
                "objeto_proceso": "Bienes",
                "divisa": "DOP",
                "monto_estimado": val,
                "fecha_publicacion": _iso(t0 + timedelta(days=i)),
                "fecha_fin_recepcion_ofertas": _iso(t0 + timedelta(days=i, hours=hours)),
                "dirigido_mipymes": "Si" if i % 2 == 0 else "No",
                "url": f"https://comunidad.comprasdominicana.gob.do/demo/{code}",
            }
        )
        contratos.append(
            {
                "codigo_contrato": f"C-MINERD-{i:03d}",
                "codigo_proceso": code,
                "codigo_unidad_compra": "1",  # str intencional (inconsistencia real DGCP)
                "rpe": str(1000 + i),
                "razon_social": f"Suplidora Local {i}, SRL",
                "estado_contrato": "Activo",
                "estado_adjudicacion": "Confirmada y enviada",
                "fecha_adjudicacion": _iso(t0 + timedelta(days=i + 4)),
                "divisa": "DOP",
                "valor_contratado": val,
                "url_contrato": f"https://comunidad.comprasdominicana.gob.do/demo/{code}",
            }
        )
        ofertas.append(
            {
                "id_oferta": f"OF-{i}-A",
                "codigo_proceso": code,
                "codigo_unidad_compra": 1,
                "rpe": 1000 + i,
                "razon_social": f"Suplidora Local {i}, SRL",
                "valor_oferta": val,
                "estado_oferta": "Cargada",
                "fecha_creacion": _iso(t0 + timedelta(days=i + 1)),
                "fecha_entrega_oferta": _iso(t0 + timedelta(days=i + 2)),
            }
        )
        if i != 1:  # i=1 queda con 1 solo oferente -> single_bid
            ofertas.append(
                {
                    "id_oferta": f"OF-{i}-B",
                    "codigo_proceso": code,
                    "codigo_unidad_compra": 1,
                    "rpe": 2000 + i,
                    "razon_social": f"Competidor {i}, SRL",
                    "valor_oferta": val + 15_000,
                    "estado_oferta": "Cargada",
                    "fecha_creacion": _iso(t0 + timedelta(days=i + 1)),
                    "fecha_entrega_oferta": _iso(t0 + timedelta(days=i + 2)),
                }
            )

    # Outlier + desviación presupuestaria
    procesos.append(
        {
            "codigo_proceso": "MINERD-CM-2026-999",
            "codigo_unidad_compra": 1,
            "modalidad": "Contratación Menor",
            "objeto_proceso": "Bienes",
            "divisa": "DOP",
            "monto_estimado": 400_000,
            "fecha_publicacion": _iso(t0 + timedelta(days=15)),
            "fecha_fin_recepcion_ofertas": _iso(t0 + timedelta(days=21)),
            "url": "https://comunidad.comprasdominicana.gob.do/demo/MINERD-CM-2026-999",
        }
    )
    contratos.append(
        {
            "codigo_contrato": "C-MINERD-999",
            "codigo_proceso": "MINERD-CM-2026-999",
            "codigo_unidad_compra": "1",
            "rpe": "9999",
            "razon_social": "Consorcio Atípico, SRL",
            "estado_contrato": "Activo",
            "estado_adjudicacion": "Confirmada",
            "fecha_adjudicacion": _iso(t0 + timedelta(days=22)),
            "divisa": "DOP",
            "valor_contratado": 18_500_000,
        }
    )

    # Fraccionamiento (possible_split) + concentración en SNS (unidad 2)
    for k in range(4):
        code = f"SNS-CD-2026-{k:03d}"
        procesos.append(
            {
                "codigo_proceso": code,
                "codigo_unidad_compra": 2,
                "modalidad": "Contratación Directa Sujeta al Umbral",
                "objeto_proceso": "Bienes",
                "divisa": "DOP",
                "monto_estimado": 110_000,
                "fecha_publicacion": _iso(t0 + timedelta(days=k * 4)),
                "fecha_fin_recepcion_ofertas": _iso(t0 + timedelta(days=k * 4, hours=1)),
            }
        )
        contratos.append(
            {
                "codigo_contrato": f"C-SNS-{k:03d}",
                "codigo_proceso": code,
                "codigo_unidad_compra": "2",
                "rpe": "7777",
                "razon_social": "Distribuidora Concentrada, SRL",
                "estado_contrato": "Activo",
                "estado_adjudicacion": "Confirmada",
                "fecha_adjudicacion": _iso(t0 + timedelta(days=k * 4 + 1)),
                "divisa": "DOP",
                "valor_contratado": 110_000,
            }
        )

    # 2 contratos extra en SNS (incluyendo 1 USD y 1 duración negativa)
    procesos.append(
        {
            "codigo_proceso": "SNS-CD-2026-NEG",
            "codigo_unidad_compra": 2,
            "modalidad": "Compras por Debajo del Umbral",
            "objeto_proceso": "Servicios",
            "divisa": "DOP",
            "monto_estimado": 40_000,
            "fecha_publicacion": _iso(t0 + timedelta(days=5, hours=3)),
            "fecha_fin_recepcion_ofertas": _iso(t0 + timedelta(days=5, hours=1)),
        }
    )
    contratos.append(
        {
            "codigo_contrato": "C-SNS-NEG",
            "codigo_proceso": "SNS-CD-2026-NEG",
            "codigo_unidad_compra": "2",
            "rpe": "7778",
            "razon_social": "Servicios Auxiliares, SRL",
            "estado_contrato": "Activo",
            "estado_adjudicacion": "Confirmada",
            "fecha_adjudicacion": _iso(t0 + timedelta(days=6)),
            "divisa": "DOP",
            "valor_contratado": 40_000,
        }
    )

    _dump("unidades_compra", unidades)
    _dump("procesos", procesos)
    _dump("contratos", contratos)
    _dump("ofertas", ofertas)
    print(f"Demo fixtures escritos en {ROOT}")


if __name__ == "__main__":
    main()
