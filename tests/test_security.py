"""Tests de seguridad: HTTPS, path traversal, escape SQL, URLs seguras y redacción PII."""

from __future__ import annotations

import json
from pathlib import Path

import pytest
from pydantic import ValidationError

from rd_procurement.config import Settings
from rd_procurement.contracts.models import validate_bronze_endpoint
from rd_procurement.extract.bronze import extract_to_bronze
from rd_procurement.security import (
    redact_pii_dict,
    sanitize_external_url,
    sql_escape_literal,
    validate_safe_id,
)
from tests.conftest import write_bronze_dataset


def test_settings_enforces_https_base_url() -> None:
    with pytest.raises(ValidationError):
        Settings(api_base_url="http://inseguro.ejemplo.com")


def test_path_traversal_blocked_in_run_id_and_endpoint(tmp_path: Path) -> None:
    settings = Settings(data_dir=tmp_path)
    with pytest.raises(ValueError):
        validate_safe_id("../escape", label="run_id")

    with pytest.raises(ValueError):
        extract_to_bronze(settings, endpoints=("../etc/passwd",))

    with pytest.raises(ValueError):
        extract_to_bronze(settings, endpoints=("procesos",), run_id="../../bad")


def test_sql_escape_literal_escapes_single_quotes() -> None:
    assert sql_escape_literal("C:/Users/O'Connor/data") == "C:/Users/O''Connor/data"


def test_sanitize_external_url_blocks_xss_schemes() -> None:
    assert sanitize_external_url("javascript:alert(1)") is None
    assert sanitize_external_url("data:text/html,<h1>x</h1>") is None
    assert sanitize_external_url("ftp://example.com/file") is None
    assert (
        sanitize_external_url("https://comunidad.comprasdominicana.gob.do/proceso/1")
        == "https://comunidad.comprasdominicana.gob.do/proceso/1"
    )


def test_quarantine_redacts_pii_fields(tmp_path: Path) -> None:
    write_bronze_dataset(
        tmp_path,
        unidades=[
            {
                # Falta unidad_compra -> va a cuarentena
                "codigo_unidad_compra": 99,
                "unidad_compra": "",
                "telefono": "809-555-9999",
                "correo": "secreto@institucion.gob.do",
                "direccion": "Calle Privada #1",
            }
        ],
    )
    rep = validate_bronze_endpoint(tmp_path / "bronze", tmp_path / "quarantine", "unidades_compra")
    assert rep.quarantined_rows == 1
    q_text = (tmp_path / "quarantine" / "unidades_compra_quarantine.jsonl").read_text(
        encoding="utf-8"
    )
    record = json.loads(q_text.strip())
    assert "809-555-9999" not in q_text
    assert "secreto@institucion.gob.do" not in q_text
    assert record["raw"]["telefono"] == "[REDACTED]"
    assert record["raw"]["correo"] == "[REDACTED]"

    redacted = redact_pii_dict({"telefono": "123", "acronimo": "DGCP"})
    assert redacted == {"telefono": "[REDACTED]", "acronimo": "DGCP"}
