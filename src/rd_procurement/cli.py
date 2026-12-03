"""Interfaz de línea de comandos (Typer) para ejecutar el pipeline completo o por pasos."""

from __future__ import annotations

import typer

from rd_procurement.config import Settings
from rd_procurement.extract.bronze import DEFAULT_ENDPOINTS, extract_to_bronze
from rd_procurement.extract.client import DGCPClient
from rd_procurement.logging_config import configure_logging
from rd_procurement.transform.publish import publish_gold_snapshot
from rd_procurement.transform.verify import verify_single_bid_signals
from rd_procurement.transform.warehouse import run_transform

app = typer.Typer(
    name="rdp",
    help="RD Procurement Pipeline — ETL, calidad de datos y señales de riesgo (DGCP).",
    no_args_is_help=True,
)


def _print_summary(summary: dict, warnings_count: int, has_errors: bool) -> None:
    typer.echo("\n=== Resumen Ejecutivo ===")
    typer.echo(f"  Procesos analizados:       {summary.get('total_procesos', 0):,}")
    typer.echo(f"  Contratos vigentes (DOP):  {summary.get('contratos_vigentes_dop', 0):,}")
    typer.echo(f"  Monto contratado (DOP):    RD$ {summary.get('monto_total_dop', 0.0):,.2f}")
    typer.echo(f"  Contratos vigentes (USD):  {summary.get('contratos_vigentes_usd', 0):,}")
    typer.echo(f"  Instituciones activas:     {summary.get('instituciones_activas', 0):,}")
    typer.echo(f"  Proveedores únicos:        {summary.get('proveedores_unicos', 0):,}")
    typer.echo(f"  Procesos en cohorte:       {summary.get('procesos_en_cohorte', 0):,}")
    typer.echo(
        f"  Cobertura contratos→proc:  {summary.get('cobertura_contratos_en_procesos_pct', 0.0)}%"
    )
    err_txt = "SÍ" if has_errors else "0"
    typer.echo(f"  Calidad de datos:          errores={err_txt}, advertencias={warnings_count}")
    typer.echo(f"  Señales detectadas:        {summary.get('total_signals', 0):,}")
    for sig, cnt in (summary.get("signals_by_type") or {}).items():
        typer.echo(f"    - {sig}: {cnt}")


@app.command()
def extract(
    pages: int = typer.Option(10, help="Número de páginas por endpoint de hechos."),
    limit: int = typer.Option(
        250,
        help="Registros por página (250 minimiza pérdida ante registros corruptos).",
    ),
    log_level: str = typer.Option("INFO", help="Nivel de log."),
) -> None:
    """Extrae páginas reales desde la API de la DGCP hacia la capa Bronze (.jsonl.gz)."""
    configure_logging(log_level)
    settings = Settings()
    manifest = extract_to_bronze(settings, pages=pages, limit=limit, endpoints=DEFAULT_ENDPOINTS)
    typer.echo(f"\nExtracción completada (run_id={manifest.run_id}):")
    for ep, m in manifest.endpoints.items():
        typer.echo(
            f"  - {ep:16s} | filas={m.rows_extracted:6,d} | ok={m.pages_succeeded} "
            f"| fail={m.pages_failed} | error_rate={m.error_rate * 100:.1f}%"
        )


@app.command()
def transform(
    maturation_days: int = typer.Option(
        30, help="Días de maduración para la cohorte evaluable (usar 0 en corridas cortas)."
    ),
    skip_contracts: bool = typer.Option(False, help="Omitir validación Pydantic línea a línea."),
    log_level: str = typer.Option("INFO", help="Nivel de log."),
) -> None:
    """Ejecuta contratos Pydantic + Silver + Gold + checks de calidad en DuckDB."""
    configure_logging(log_level)
    settings = Settings(cohort_maturation_days=maturation_days)
    report, summary = run_transform(settings, validate_contracts=not skip_contracts)
    _print_summary(summary, report.warnings_count, report.has_errors)
    if report.has_errors:
        typer.echo("\nERROR: Se detectaron fallos bloqueantes de calidad de datos.", err=True)
        raise typer.Exit(code=1)


@app.command()
def verify(
    max_candidates: int = typer.Option(30, help="Máximo de procesos single_bid a verificar."),
    log_level: str = typer.Option("INFO", help="Nivel de log."),
) -> None:
    """Verifica candidatos single_bid consultando /ofertas?proceso=X en la API."""
    configure_logging(log_level)
    settings = Settings()
    res = verify_single_bid_signals(settings, max_candidates=max_candidates)
    typer.echo(
        f"Verificación dirigida completada: revisados={res.checked}, "
        f"confirmados={res.confirmed}, descartados={res.dismissed}, errores={res.errors}"
    )


@app.command()
def publish(log_level: str = typer.Option("INFO", help="Nivel de log.")) -> None:
    """Exporta marts y señales Gold a Parquet en data/published/."""
    configure_logging(log_level)
    settings = Settings()
    written = publish_gold_snapshot(settings)
    typer.echo(f"Snapshot publicado ({len(written)} archivos Parquet en {settings.published_dir}).")


@app.command()
def run(
    pages: int = typer.Option(10, help="Páginas por endpoint de hechos."),
    limit: int = typer.Option(250, help="Registros por página."),
    maturation_days: int = typer.Option(30, help="Días de maduración de cohorte."),
    do_verify: bool = typer.Option(True, help="Ejecutar verificación dirigida single_bid."),
    do_publish: bool = typer.Option(False, help="Publicar snapshot Gold a data/published/."),
    log_level: str = typer.Option("INFO", help="Nivel de log."),
) -> None:
    """Ejecuta el pipeline completo: extract -> transform -> verify -> publish."""
    configure_logging(log_level)
    settings = Settings(cohort_maturation_days=maturation_days)
    extract_to_bronze(settings, pages=pages, limit=limit)
    report, summary = run_transform(settings)
    if report.has_errors:
        typer.echo("Pipeline detenido por errores bloqueantes de calidad.", err=True)
        raise typer.Exit(code=1)
    if do_verify:
        vres = verify_single_bid_signals(settings, max_candidates=30)
        typer.echo(
            f"Verificación dirigida: revisados={vres.checked}, "
            f"confirmados={vres.confirmed}, descartados={vres.dismissed}, errores={vres.errors}"
        )
    if do_publish:
        publish_gold_snapshot(settings)
    _print_summary(summary, report.warnings_count, report.has_errors)


@app.command()
def demo(
    log_level: str = typer.Option("WARNING", help="Nivel de log."),
) -> None:
    """Modo rápido offline (<5s): corre el pipeline sobre fixtures incluidos sin internet."""
    configure_logging(log_level)
    base_settings = Settings()
    demo_data_dir = base_settings.project_root / "tests" / "fixtures" / "demo_data"
    if not (demo_data_dir / "bronze").exists():
        typer.echo(f"No se encontró el dataset demo en {demo_data_dir}", err=True)
        raise typer.Exit(code=1)

    settings = Settings(
        data_dir=demo_data_dir,
        cohort_maturation_days=0,
        outlier_min_group_size=10,
        short_window_min_group_size=10,
        concentration_min_contracts=5,
    )
    report, summary = run_transform(settings, validate_contracts=True)
    typer.echo(
        "Modo DEMO offline ejecutado exitosamente "
        "(Bronze -> Pydantic -> Silver -> Gold -> Signals)."
    )
    _print_summary(summary, report.warnings_count, report.has_errors)
    typer.echo(f"\nWarehouse DuckDB generado en: {settings.warehouse_path}")


@app.command("benchmark-api")
def benchmark_api(
    pages: int = typer.Option(10, help="Páginas a probar por cada tamaño de limit."),
    endpoint: str = typer.Option("procesos", help="Endpoint a evaluar."),
    log_level: str = typer.Option("WARNING", help="Nivel de log."),
) -> None:
    """Mide latencia y tasa de error HTTP 500 para limit=250, 500 y 1000."""
    configure_logging(log_level)
    settings = Settings(max_retries=1, throttle_s=0.1)
    typer.echo(
        f"Evaluando estabilidad de /{endpoint} ({pages} páginas por tamaño, sin reintentos)..."
    )
    with DGCPClient(settings) as client:
        for lim in (250, 500, 1000):
            ok = fail = rows = 0
            total_t = 0.0
            for out in client.iter_pages(endpoint, limit=lim, max_pages=pages):
                total_t += out.elapsed_s
                if out.error:
                    fail += 1
                else:
                    ok += 1
                    rows += len(out.rows)
            err_pct = 100.0 * fail / max(ok + fail, 1)
            typer.echo(
                f"  limit={lim:4d} | ok={ok:2d}/{pages} | fail={fail:2d} "
                f"({err_pct:4.1f}%) | filas={rows:6,d} | tiempo={total_t:5.2f}s"
            )


@app.command()
def serve(
    host: str = typer.Option("127.0.0.1", help="Host de escucha (127.0.0.1 por seguridad)."),
    port: int = typer.Option(8000, help="Puerto HTTP de la API FastAPI."),
) -> None:
    """Inicia la API REST analítica (FastAPI + Swagger en /docs) en modo solo lectura."""
    try:
        import uvicorn
    except ImportError as exc:
        typer.echo(
            "Falta el extra [api]. Instala con: uv sync --extra api (o pip install -e '.[api]')",
            err=True,
        )
        raise typer.Exit(code=1) from exc

    typer.echo(
        f"Iniciando API FastAPI en http://{host}:{port} (Swagger: http://{host}:{port}/docs)"
    )
    uvicorn.run("rd_procurement.api.main:app", host=host, port=port, reload=False)


if __name__ == "__main__":
    app()
