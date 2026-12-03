"""Configuración centralizada del pipeline (sobrescribible vía variables de entorno RDP_*)."""

from __future__ import annotations

from pathlib import Path

from pydantic import Field, field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


def _default_project_root() -> Path:
    # src/rd_procurement/config.py -> proyecto/
    return Path(__file__).resolve().parents[2]


class Settings(BaseSettings):
    """Parámetros de ejecución, rutas y umbrales del pipeline."""

    model_config = SettingsConfigDict(
        env_prefix="RDP_",
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
    )

    # Rutas
    project_root: Path = Field(default_factory=_default_project_root)
    data_dir: Path | None = None

    # API DGCP
    api_base_url: str = "https://datosabiertos.dgcp.gob.do/api-dgcp/v1"
    user_agent: str = "rd-procurement-pipeline/0.1.0 (open-data-analytics)"
    connect_timeout_s: float = Field(default=5.0, gt=0.0, le=60.0)
    read_timeout_s: float = Field(default=60.0, gt=0.0, le=300.0)
    throttle_s: float = Field(default=0.2, ge=0.0, le=10.0)
    max_retries: int = Field(default=5, ge=1, le=10)
    default_limit: int = Field(default=250, ge=1, le=1000)
    default_pages: int = Field(default=10, ge=1, le=500)

    @field_validator("api_base_url")
    @classmethod
    def _validate_https(cls, v: str) -> str:
        if not v.startswith("https://"):
            raise ValueError("api_base_url debe usar HTTPS (https://)")
        return v.rstrip("/")

    # Parámetros analíticos y de señales
    cohort_maturation_days: int = 30
    award_overrun_tolerance: float = 0.15
    outlier_z_threshold: float = 3.5
    outlier_min_group_size: int = 30
    short_window_percentile: float = 0.05
    short_window_min_group_size: int = 30
    concentration_share_threshold: float = 0.40
    concentration_min_contracts: int = 10
    split_window_days: int = 30
    split_min_contracts: int = 3

    @property
    def resolved_data_dir(self) -> Path:
        return self.data_dir if self.data_dir is not None else self.project_root / "data"

    @property
    def bronze_dir(self) -> Path:
        return self.resolved_data_dir / "bronze"

    @property
    def warehouse_path(self) -> Path:
        return self.resolved_data_dir / "warehouse" / "procurement.duckdb"

    @property
    def quarantine_dir(self) -> Path:
        return self.resolved_data_dir / "quarantine"

    @property
    def published_dir(self) -> Path:
        return self.resolved_data_dir / "published"

    @property
    def seeds_dir(self) -> Path:
        return self.project_root / "seeds"

    @property
    def sql_dir(self) -> Path:
        return self.project_root / "sql"
