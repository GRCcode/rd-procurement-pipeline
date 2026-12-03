"""Smoke test del cargador de datos del Dashboard Streamlit."""

from __future__ import annotations

from pathlib import Path

from app.dashboard import load_published_tables

from rd_procurement.config import Settings


def test_dashboard_loads_published_parquet_snapshot() -> None:
    settings = Settings()
    assert settings.published_dir.exists()
    tables = load_published_tables(settings.published_dir)
    assert set(tables.keys()) == {
        "mart_resumen_ejecutivo",
        "mart_kpis_institucion",
        "mart_kpis_modalidad",
        "gold_signals",
    }
    assert len(tables["mart_resumen_ejecutivo"]) == 1
    assert not tables["mart_kpis_institucion"].empty
    # Todas las URLs expuestas deben ser None o http(s)
    urls = tables["gold_signals"]["url"].dropna()
    assert all(str(u).startswith(("http://", "https://")) for u in urls)
    assert Path("app/dashboard.py").exists()
