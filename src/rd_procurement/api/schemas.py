"""Esquemas Pydantic de respuesta para la API REST FastAPI."""

from __future__ import annotations

from typing import Any

from pydantic import BaseModel, Field


class HealthResponse(BaseModel):
    status: str
    mode: str
    total_procesos: int
    total_signals: int
    cobertura_contratos_en_procesos_pct: float


class KPIsResponse(BaseModel):
    total_procesos: int
    contratos_vigentes_dop: int
    monto_total_dop: float
    contratos_vigentes_usd: int
    monto_total_usd: float
    instituciones_activas: int
    proveedores_unicos: int
    procesos_en_cohorte: int
    cobertura_contratos_en_procesos_pct: float
    signals_by_type: dict[str, int] = Field(default_factory=dict)
    methodology_note: str = (
        "Las señales priorizan revisión técnica (audit red flags); no acusan corrupción."
    )


class InstitucionKPI(BaseModel):
    codigo_unidad_compra: int
    unidad_compra: str
    acronimo: str | None = None
    total_procesos: int
    contratos_vigentes_dop: int
    monto_contratado_dop: float
    ticket_promedio_dop: float
    proveedores_unicos: int
    hhi_proveedores: float
    pct_mipymes: float
    contratos_vigentes_usd: int
    monto_contratado_usd: float


class SignalItem(BaseModel):
    signal_type: str
    codigo_proceso: str
    codigo_unidad_compra: int | None = None
    rpe: str | None = None
    metric_value: float | None = None
    threshold: float | None = None
    explanation: str
    url: str | None = None
    verified: bool | None = None


class SignalsPageResponse(BaseModel):
    total: int
    page: int
    limit: int
    items: list[SignalItem]


class ProcesoDetailResponse(BaseModel):
    proceso: dict[str, Any]
    contratos: list[dict[str, Any]]
    ofertas: list[dict[str, Any]]
    signals: list[SignalItem]
