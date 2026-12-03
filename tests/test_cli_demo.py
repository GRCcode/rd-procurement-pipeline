"""Test end-to-end del comando CLI `rdp demo` (offline)."""

from __future__ import annotations

from typer.testing import CliRunner

from rd_procurement.cli import app

runner = CliRunner()


def test_cli_demo_runs_offline_and_detects_all_signals() -> None:
    result = runner.invoke(app, ["demo"])
    assert result.exit_code == 0, result.output
    assert "Modo DEMO offline ejecutado exitosamente" in result.output
    assert "errores=0" in result.output
    for sig in (
        "single_bid",
        "award_above_estimate",
        "amount_outlier",
        "short_window_vs_peers",
        "supplier_concentration",
        "possible_split",
    ):
        assert sig in result.output
