"""Fixtures compartidas para tests offline y reproducibles."""

from __future__ import annotations

import gzip
import json
from pathlib import Path
from typing import Any


def write_bronze_dataset(
    data_dir: Path,
    *,
    run_id: str = "20261202T120000Z",
    ingested_at: str = "2026-12-02T12:00:00+00:00",
    unidades: list[dict[str, Any]] | None = None,
    procesos: list[dict[str, Any]] | None = None,
    contratos: list[dict[str, Any]] | None = None,
    ofertas: list[dict[str, Any]] | None = None,
    page: int = 1,
) -> Path:
    """Escribe archivos Bronze .jsonl.gz sintéticos en un directorio temporal."""
    bronze_dir = data_dir / "bronze"
    datasets = {
        "unidades_compra": unidades
        if unidades is not None
        else [
            {
                "codigo_unidad_compra": 1,
                "unidad_compra": "Ministerio Demo",
                "acronimo": "MDEMO",
                "tipo": "Institución",
                "estado": "ACTIVA",
                "fecha_registro": "2010-01-01T00:00:00Z",
                "telefono": "809-555-0100",
                "correo": "contacto@demo.gob.do",
                "direccion": "Av. Demo 123",
            }
        ],
        "procesos": procesos or [],
        "contratos": contratos or [],
        "ofertas": ofertas or [],
    }
    for ep, rows in datasets.items():
        ep_dir = bronze_dir / ep / f"run_id={run_id}"
        ep_dir.mkdir(parents=True, exist_ok=True)
        fpath = ep_dir / f"page_{page:04d}.jsonl.gz"
        with gzip.open(fpath, "wt", encoding="utf-8") as fh:
            for r in rows:
                rec = dict(r)
                rec["_run_id"] = run_id
                rec["_ingested_at"] = ingested_at
                fh.write(json.dumps(rec, ensure_ascii=False) + "\n")
    return bronze_dir
