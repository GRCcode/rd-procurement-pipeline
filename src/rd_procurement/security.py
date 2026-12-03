"""Utilidades centralizadas de seguridad, sanitización y redacción de PII."""

from __future__ import annotations

import re
from typing import Any
from urllib.parse import urlparse

SAFE_ID_RE = re.compile(r"^[A-Za-z0-9_-]{1,64}$")

PII_KEYS = frozenset(
    {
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
)


def sql_escape_literal(value: str) -> str:
    """Escapa comillas simples para literales de ruta en SQL (previene inyección por ruta)."""
    return value.replace("'", "''")


def validate_safe_id(value: str, label: str = "identificador") -> str:
    """Valida que un identificador de ruta (run_id, endpoint) no contenga path traversal."""
    if not SAFE_ID_RE.match(value):
        raise ValueError(f"{label} inválido: {value!r}")
    return value


def sanitize_external_url(url: Any) -> str | None:
    """Permite únicamente URLs http/https válidas; bloquea esquemas javascript:/data:."""
    if not isinstance(url, str) or not url.strip():
        return None
    cleaned = url.strip()
    parsed = urlparse(cleaned)
    if parsed.scheme not in {"http", "https"} or not parsed.netloc:
        return None
    return cleaned


def redact_pii_dict(record: dict[str, Any]) -> dict[str, Any]:
    """Oculta valores de columnas de contacto personal antes de persistir en cuarentena/logs."""
    return {k: ("[REDACTED]" if k.lower() in PII_KEYS else v) for k, v in record.items()}
