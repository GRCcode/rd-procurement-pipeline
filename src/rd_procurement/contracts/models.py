"""Modelos de contrato Pydantic v2 por endpoint (drift + cuarentena)."""

from __future__ import annotations

import gzip
import json
import logging
from pathlib import Path
from typing import Any

from pydantic import BaseModel, ConfigDict, Field, ValidationError, field_validator

from rd_procurement.security import redact_pii_dict

logger = logging.getLogger(__name__)


def _non_empty_str(v: Any) -> str:
    if v is None:
        raise ValueError("valor nulo en llave requerida")
    s = str(v).strip()
    if not s:
        raise ValueError("cadena vacía en llave requerida")
    return s


class _BaseDGCPContract(BaseModel):
    """Contrato base: permite campos extra para detectar schema drift sin abortar."""

    model_config = ConfigDict(extra="allow")

    run_id: str | None = Field(default=None, alias="_run_id")
    ingested_at: str | None = Field(default=None, alias="_ingested_at")


class UnidadCompraContract(_BaseDGCPContract):
    codigo_unidad_compra: int
    unidad_compra: str
    acronimo: str | None = None
    tipo: str | None = None
    estado: str | None = None
    fecha_registro: str | None = None

    @field_validator("unidad_compra", mode="before")
    @classmethod
    def _v_unidad(cls, v: Any) -> str:
        return _non_empty_str(v)


class ProcesoContract(_BaseDGCPContract):
    codigo_proceso: str
    codigo_unidad_compra: int | str
    unidad_compra: str | None = None
    modalidad: str | None = None
    tipo_excepcion: str | None = None
    titulo: str | None = None
    descripcion: str | None = None
    estado_proceso: str | None = None
    divisa: str | None = None
    monto_estimado: float | int | str | None = None
    fecha_publicacion: str | None = None
    fecha_fin_recepcion_ofertas: str | None = None
    fecha_estimada_adjudicacion: str | None = None
    fecha_suscripcion: str | None = None
    objeto_proceso: str | None = None
    subobjeto_proceso: str | None = None
    dirigido_mipymes: str | None = None
    dirigido_mipymes_mujeres: str | None = None
    proceso_lotificado: str | None = None
    adquisicion_planeada: str | None = None
    url: str | None = None

    @field_validator("codigo_proceso", mode="before")
    @classmethod
    def _v_codigo(cls, v: Any) -> str:
        return _non_empty_str(v)


class ContratoContract(_BaseDGCPContract):
    codigo_contrato: str
    codigo_proceso: str
    codigo_unidad_compra: int | str | None = None
    unidad_compra: str | None = None
    rpe: int | str | None = None
    razon_social: str | None = None
    estado_contrato: str | None = None
    estado_adjudicacion: str | None = None
    fecha_adjudicacion: str | None = None
    fecha_creacion_contrato: str | None = None
    divisa: str | None = None
    valor_contratado: float | int | str | None = None
    metodo_pago: str | None = None
    plazo_pago_factura: str | None = None
    descripcion: str | None = None
    url_contrato: str | None = None

    @field_validator("codigo_contrato", "codigo_proceso", mode="before")
    @classmethod
    def _v_keys(cls, v: Any) -> str:
        return _non_empty_str(v)


class OfertaContract(_BaseDGCPContract):
    id_oferta: str
    codigo_proceso: str
    codigo_unidad_compra: int | str | None = None
    unidad_compra: str | None = None
    rpe: int | str | None = None
    razon_social: str | None = None
    nombre_oferta: str | None = None
    valor_oferta: float | int | str | None = None
    estado_oferta: str | None = None
    estado_evaluacion: str | None = None
    tipo_oferta: str | None = None
    fecha_creacion: str | None = None
    fecha_entrega_oferta: str | None = None
    fecha_evaluacion: str | None = None

    @field_validator("id_oferta", "codigo_proceso", mode="before")
    @classmethod
    def _v_keys(cls, v: Any) -> str:
        return _non_empty_str(v)


CONTRACT_REGISTRY: dict[str, type[_BaseDGCPContract]] = {
    "unidades_compra": UnidadCompraContract,
    "procesos": ProcesoContract,
    "contratos": ContratoContract,
    "ofertas": OfertaContract,
}


class ContractReport(BaseModel):
    """Resultado de validar todos los archivos Bronze de un endpoint."""

    endpoint: str
    total_rows: int = 0
    valid_rows: int = 0
    quarantined_rows: int = 0
    extra_fields: list[str] = Field(default_factory=list)


def validate_bronze_endpoint(
    bronze_dir: Path,
    quarantine_dir: Path,
    endpoint: str,
) -> ContractReport:
    """Valida los archivos .jsonl.gz de un endpoint, detecta drift y envía fallos a cuarentena."""
    model_cls = CONTRACT_REGISTRY[endpoint]
    ep_dir = bronze_dir / endpoint
    report = ContractReport(endpoint=endpoint)
    if not ep_dir.exists():
        return report

    files = sorted(ep_dir.glob("run_id=*/page_*.jsonl.gz"))
    extra_seen: set[str] = set()
    quarantined_records: list[dict[str, Any]] = []

    for fpath in files:
        with gzip.open(fpath, "rt", encoding="utf-8") as fh:
            for line_no, line in enumerate(fh, start=1):
                line = line.strip()
                if not line:
                    continue
                report.total_rows += 1
                try:
                    raw = json.loads(line)
                    parsed = model_cls.model_validate(raw)
                    report.valid_rows += 1
                    if parsed.model_extra:
                        extra_seen.update(parsed.model_extra.keys())
                except (json.JSONDecodeError, ValidationError) as exc:
                    report.quarantined_rows += 1
                    try:
                        raw_obj = json.loads(line)
                        safe_raw: Any = (
                            redact_pii_dict(raw_obj)
                            if isinstance(raw_obj, dict)
                            else str(raw_obj)[:500]
                        )
                    except json.JSONDecodeError:
                        safe_raw = line[:500]
                    quarantined_records.append(
                        {
                            "source_file": str(fpath.name),
                            "line": line_no,
                            "error": str(exc)[:400],
                            "raw": safe_raw,
                        }
                    )

    report.extra_fields = sorted(extra_seen)

    if quarantined_records:
        quarantine_dir.mkdir(parents=True, exist_ok=True)
        q_path = quarantine_dir / f"{endpoint}_quarantine.jsonl"
        with q_path.open("w", encoding="utf-8") as qf:
            for rec in quarantined_records:
                qf.write(json.dumps(rec, ensure_ascii=False) + "\n")
        logger.warning(
            "Contrato %s: %d registros enviados a cuarentena (%s)",
            endpoint,
            len(quarantined_records),
            q_path,
        )

    return report
