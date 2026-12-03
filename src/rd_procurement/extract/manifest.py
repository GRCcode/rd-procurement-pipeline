"""Manifiestos de corrida para trazabilidad de páginas exitosas y fallidas en Bronze."""

from __future__ import annotations

from datetime import UTC, datetime
from pathlib import Path

from pydantic import BaseModel, Field


class EndpointManifest(BaseModel):
    """Resumen de extracción para un endpoint específico."""

    endpoint: str
    limit: int
    pages_requested: int
    pages_succeeded: int = 0
    pages_failed: int = 0
    failed_pages: list[int] = Field(default_factory=list)
    errors: dict[int, str] = Field(default_factory=dict)
    rows_extracted: int = 0
    total_latency_s: float = 0.0

    @property
    def error_rate(self) -> float:
        total = self.pages_succeeded + self.pages_failed
        return round(self.pages_failed / total, 4) if total > 0 else 0.0


class RunManifest(BaseModel):
    """Manifiesto completo de una corrida de extracción Bronze."""

    run_id: str
    started_at: datetime = Field(default_factory=lambda: datetime.now(UTC))
    finished_at: datetime | None = None
    endpoints: dict[str, EndpointManifest] = Field(default_factory=dict)

    def save(self, bronze_dir: Path) -> Path:
        """Guarda el manifiesto en data/bronze/manifests/run_{run_id}.json."""
        manifests_dir = bronze_dir / "manifests"
        manifests_dir.mkdir(parents=True, exist_ok=True)
        path = manifests_dir / f"run_{self.run_id}.json"
        path.write_text(self.model_dump_json(indent=2), encoding="utf-8")
        return path
