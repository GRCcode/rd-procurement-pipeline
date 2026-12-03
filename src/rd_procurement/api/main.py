"""Aplicación FastAPI de solo lectura sobre DuckDB Gold (o Parquet publicado)."""

from __future__ import annotations

from collections.abc import Iterator
from contextlib import contextmanager
from typing import Any, Literal

import duckdb
from fastapi import FastAPI, HTTPException, Query, Request, Response

from rd_procurement.api.schemas import (
    HealthResponse,
    InstitucionKPI,
    KPIsResponse,
    ProcesoDetailResponse,
    SignalItem,
    SignalsPageResponse,
)
from rd_procurement.config import Settings
from rd_procurement.security import sanitize_external_url, sql_escape_literal
from rd_procurement.transform.publish import PUBLISHED_TABLES

ORDER_BY_ALLOWLIST: dict[str, str] = {
    "monto_contratado_dop": "monto_contratado_dop DESC",
    "contratos_vigentes_dop": "contratos_vigentes_dop DESC",
    "hhi_proveedores": "hhi_proveedores DESC",
    "total_procesos": "total_procesos DESC",
}


def _rows_to_dicts(conn: duckdb.DuckDBPyConnection, sql: str, params: list[Any]) -> list[dict]:
    cur = conn.execute(sql, params)
    cols = [d[0] for d in cur.description]
    return [dict(zip(cols, row, strict=True)) for row in cur.fetchall()]


def create_app(settings: Settings | None = None) -> FastAPI:
    """Crea la instancia FastAPI conectada a DuckDB en modo solo lectura."""
    cfg = settings or Settings()

    app = FastAPI(
        title="RD Procurement Analytics API",
        version="0.1.0",
        description=(
            "API analítica de solo lectura sobre Compras Públicas de RD (DGCP). "
            "Las señales priorizan revisión técnica; no acusan corrupción."
        ),
    )

    @app.middleware("http")
    async def add_security_headers(request: Request, call_next: Any) -> Response:
        response: Response = await call_next(request)
        response.headers["X-Content-Type-Options"] = "nosniff"
        response.headers["X-Frame-Options"] = "DENY"
        response.headers["Referrer-Policy"] = "no-referrer"
        return response

    @contextmanager
    def _get_db() -> Iterator[tuple[duckdb.DuckDBPyConnection, str]]:
        if cfg.warehouse_path.exists():
            conn = duckdb.connect(str(cfg.warehouse_path), read_only=True)
            try:
                yield conn, "duckdb_read_only"
            finally:
                conn.close()
            return

        # Fallback: leer snapshot Parquet publicado si existe
        if (cfg.published_dir / "mart_resumen_ejecutivo.parquet").exists():
            conn = duckdb.connect(":memory:")
            try:
                for table in PUBLISHED_TABLES:
                    pq = cfg.published_dir / f"{table}.parquet"
                    if pq.exists():
                        safe_pq = sql_escape_literal(pq.as_posix())
                        conn.execute(
                            f"CREATE VIEW {table} AS SELECT * FROM read_parquet('{safe_pq}');"
                        )
                yield conn, "published_parquet"
            finally:
                conn.close()
            return

        raise HTTPException(
            status_code=503,
            detail="No hay warehouse DuckDB ni snapshot publicado. Ejecuta `rdp demo` o `rdp run`.",
        )

    @app.get("/health", response_model=HealthResponse, tags=["system"])
    def health() -> HealthResponse:
        with _get_db() as (conn, mode):
            res = _rows_to_dicts(conn, "SELECT * FROM mart_resumen_ejecutivo", [])[0]
            total_sig = conn.execute("SELECT COUNT(*) FROM gold_signals").fetchone()[0]
            return HealthResponse(
                status="ok",
                mode=mode,
                total_procesos=int(res["total_procesos"]),
                total_signals=int(total_sig),
                cobertura_contratos_en_procesos_pct=float(
                    res["cobertura_contratos_en_procesos_pct"] or 0.0
                ),
            )

    @app.get("/kpis", response_model=KPIsResponse, tags=["analytics"])
    def get_kpis() -> KPIsResponse:
        with _get_db() as (conn, _):
            res = _rows_to_dicts(conn, "SELECT * FROM mart_resumen_ejecutivo", [])[0]
            sig_rows = conn.execute(
                "SELECT signal_type, COUNT(*) FROM gold_signals GROUP BY signal_type"
            ).fetchall()
            return KPIsResponse(
                total_procesos=int(res["total_procesos"]),
                contratos_vigentes_dop=int(res["contratos_vigentes_dop"]),
                monto_total_dop=float(res["monto_total_dop"] or 0.0),
                contratos_vigentes_usd=int(res["contratos_vigentes_usd"]),
                monto_total_usd=float(res["monto_total_usd"] or 0.0),
                instituciones_activas=int(res["instituciones_activas"]),
                proveedores_unicos=int(res["proveedores_unicos"]),
                procesos_en_cohorte=int(res["procesos_en_cohorte"]),
                cobertura_contratos_en_procesos_pct=float(
                    res["cobertura_contratos_en_procesos_pct"] or 0.0
                ),
                signals_by_type={r[0]: int(r[1]) for r in sig_rows},
            )

    @app.get("/instituciones", response_model=list[InstitucionKPI], tags=["analytics"])
    def get_instituciones(
        order_by: Literal[
            "monto_contratado_dop",
            "contratos_vigentes_dop",
            "hhi_proveedores",
            "total_procesos",
        ] = "monto_contratado_dop",
        limit: int = Query(default=20, ge=1, le=200),
        search: str | None = Query(default=None, max_length=100),
    ) -> list[InstitucionKPI]:
        order_clause = ORDER_BY_ALLOWLIST[order_by]
        with _get_db() as (conn, _):
            params: list[Any] = []
            where = ""
            if search:
                where = "WHERE LOWER(unidad_compra) LIKE ? OR LOWER(COALESCE(acronimo, '')) LIKE ?"
                pattern = f"%{search.strip().lower()}%"
                params.extend([pattern, pattern])
            params.append(limit)
            rows = _rows_to_dicts(
                conn,
                f"SELECT * FROM mart_kpis_institucion {where} ORDER BY {order_clause} LIMIT ?",
                params,
            )
            return [InstitucionKPI.model_validate(r) for r in rows]

    @app.get("/signals", response_model=SignalsPageResponse, tags=["signals"])
    def get_signals(
        signal_type: str | None = Query(default=None, max_length=64),
        codigo_unidad_compra: int | None = Query(default=None, ge=1),
        verified: bool | None = Query(default=None),
        page: int = Query(default=1, ge=1, le=1000),
        limit: int = Query(default=25, ge=1, le=200),
    ) -> SignalsPageResponse:
        clauses: list[str] = []
        params: list[Any] = []
        if signal_type:
            clauses.append("signal_type = ?")
            params.append(signal_type.strip())
        if codigo_unidad_compra is not None:
            clauses.append("codigo_unidad_compra = ?")
            params.append(codigo_unidad_compra)
        if verified is not None:
            clauses.append("verified = ?")
            params.append(verified)

        where = f"WHERE {' AND '.join(clauses)}" if clauses else ""
        offset = (page - 1) * limit

        with _get_db() as (conn, _):
            total = int(
                conn.execute(f"SELECT COUNT(*) FROM gold_signals {where}", params).fetchone()[0]
            )
            rows = _rows_to_dicts(
                conn,
                f"SELECT * FROM gold_signals {where} "
                f"ORDER BY signal_type, metric_value DESC LIMIT ? OFFSET ?",
                [*params, limit, offset],
            )
            items = []
            for r in rows:
                r["url"] = sanitize_external_url(r.get("url"))
                items.append(SignalItem.model_validate(r))
            return SignalsPageResponse(total=total, page=page, limit=limit, items=items)

    @app.get("/procesos/{codigo}", response_model=ProcesoDetailResponse, tags=["procesos"])
    def get_proceso_detail(codigo: str) -> ProcesoDetailResponse:
        if len(codigo) > 120:
            raise HTTPException(status_code=400, detail="Código de proceso demasiado largo.")
        with _get_db() as (conn, mode):
            if mode != "duckdb_read_only":
                raise HTTPException(
                    status_code=501,
                    detail="El detalle por proceso requiere warehouse DuckDB completo.",
                )
            proc_rows = _rows_to_dicts(
                conn, "SELECT * FROM fct_procesos WHERE codigo_proceso = ?", [codigo]
            )
            if not proc_rows:
                raise HTTPException(status_code=404, detail=f"Proceso no encontrado: {codigo}")
            proc = proc_rows[0]
            proc["url"] = sanitize_external_url(proc.get("url"))

            contratos = _rows_to_dicts(
                conn, "SELECT * FROM fct_contratos WHERE codigo_proceso = ?", [codigo]
            )
            for c in contratos:
                c["url_contrato"] = sanitize_external_url(c.get("url_contrato"))

            ofertas = _rows_to_dicts(
                conn, "SELECT * FROM fct_ofertas WHERE codigo_proceso = ?", [codigo]
            )
            sig_rows = _rows_to_dicts(
                conn, "SELECT * FROM gold_signals WHERE codigo_proceso = ?", [codigo]
            )
            signals = []
            for s in sig_rows:
                s["url"] = sanitize_external_url(s.get("url"))
                signals.append(SignalItem.model_validate(s))

            return ProcesoDetailResponse(
                proceso=proc,
                contratos=contratos,
                ofertas=ofertas,
                signals=signals,
            )

    return app


app = create_app()
