"""Tests de contratos Pydantic v2 (llaves int/str, detección de drift y cuarentena)."""

from __future__ import annotations

from pathlib import Path

from rd_procurement.contracts.models import (
    ContratoContract,
    OfertaContract,
    ProcesoContract,
    validate_bronze_endpoint,
)
from tests.conftest import write_bronze_dataset


def test_contracts_accept_mixed_int_and_str_keys() -> None:
    p = ProcesoContract.model_validate({"codigo_proceso": "P-1", "codigo_unidad_compra": 4})
    c = ContratoContract.model_validate(
        {
            "codigo_contrato": "C-1",
            "codigo_proceso": "P-1",
            "codigo_unidad_compra": "4",
            "rpe": "12345",
        }
    )
    o = OfertaContract.model_validate({"id_oferta": "O-1", "codigo_proceso": "P-1", "rpe": 12345})
    assert p.codigo_unidad_compra == 4
    assert c.codigo_unidad_compra == "4"
    assert o.rpe == 12345


def test_validate_bronze_detects_drift_and_quarantines_invalid(tmp_path: Path) -> None:
    write_bronze_dataset(
        tmp_path,
        procesos=[
            {
                "codigo_proceso": "PROC-OK-1",
                "codigo_unidad_compra": 1,
                "campo_nuevo_api": "sorpresa",
            },
            {
                # Falta codigo_proceso -> debe ir a cuarentena
                "codigo_proceso": "",
                "codigo_unidad_compra": 1,
            },
        ],
    )
    report = validate_bronze_endpoint(tmp_path / "bronze", tmp_path / "quarantine", "procesos")
    assert report.total_rows == 2
    assert report.valid_rows == 1
    assert report.quarantined_rows == 1
    assert "campo_nuevo_api" in report.extra_fields
    assert (tmp_path / "quarantine" / "procesos_quarantine.jsonl").exists()
