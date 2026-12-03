"""Dashboard interactivo en Streamlit sobre el snapshot Gold publicado (Parquet)."""

from __future__ import annotations

from pathlib import Path

import duckdb
import pandas as pd
import plotly.express as px
import streamlit as st

from rd_procurement.config import Settings
from rd_procurement.security import sanitize_external_url, sql_escape_literal


def load_published_tables(published_dir: Path) -> dict[str, pd.DataFrame]:
    """Carga los archivos Parquet publicados usando DuckDB en memoria (solo lectura)."""
    tables = (
        "mart_resumen_ejecutivo",
        "mart_kpis_institucion",
        "mart_kpis_modalidad",
        "gold_signals",
    )
    conn = duckdb.connect(":memory:")
    data: dict[str, pd.DataFrame] = {}
    try:
        for name in tables:
            pq = published_dir / f"{name}.parquet"
            if not pq.exists():
                raise FileNotFoundError(
                    f"No se encontró {pq}. "
                    "Ejecuta `rdp run --do-publish` o verifica data/published/."
                )
            safe_pq = sql_escape_literal(pq.as_posix())
            data[name] = conn.execute(f"SELECT * FROM read_parquet('{safe_pq}')").df()
    finally:
        conn.close()

    if "url" in data["gold_signals"].columns:
        data["gold_signals"]["url"] = data["gold_signals"]["url"].map(sanitize_external_url)
    return data


def main() -> None:
    st.set_page_config(
        page_title="RD Procurement Pipeline — Analítica DGCP",
        page_icon="📊",
        layout="wide",
    )

    st.title("📊 Compras Públicas de República Dominicana — Analítica y Señales de Riesgo")
    st.caption(
        "Fuente: API de Datos Abiertos de la DGCP (Apache 2.0) · "
        "Pipeline Medallion (Bronze → Silver → Gold en DuckDB + Parquet)"
    )

    settings = Settings()
    try:
        data = load_published_tables(settings.published_dir)
    except FileNotFoundError as exc:
        st.error(str(exc))
        st.stop()

    resumen = data["mart_resumen_ejecutivo"].iloc[0]
    inst_df = data["mart_kpis_institucion"]
    mod_df = data["mart_kpis_modalidad"]
    sig_df = data["gold_signals"]

    # Bloque fijo de metodología y limitaciones
    st.info(
        "**Nota metodológica y limitaciones:** Las señales mostradas son **prioridades de "
        "revisión técnica (*audit red flags*)**; **no acusan corrupción**. "
        f"Cohorte evaluable: **{int(resumen['procesos_en_cohorte']):,}** procesos · "
        f"Cobertura contratos→procesos: "
        f"**{float(resumen['cobertura_contratos_en_procesos_pct'] or 0.0):.1f}%** · "
        "Métricas monetarias expresadas únicamente en **DOP** (contratos en USD reportados aparte)."
    )

    # 1. Tarjetas KPI
    c1, c2, c3, c4, c5 = st.columns(5)
    c1.metric("Monto Contratado (DOP)", f"RD$ {float(resumen['monto_total_dop']):,.0f}")
    c2.metric("Contratos Vigentes (DOP)", f"{int(resumen['contratos_vigentes_dop']):,}")
    c3.metric("Contratos Vigentes (USD)", f"{int(resumen['contratos_vigentes_usd']):,}")
    c4.metric("Instituciones Activas", f"{int(resumen['instituciones_activas']):,}")
    c5.metric("Señales Detectadas", f"{len(sig_df):,}")

    st.divider()

    # 2. Gráficos principales
    left, right = st.columns(2)
    with left:
        st.subheader("Top 15 Instituciones por Monto Contratado (DOP)")
        top_inst = inst_df.nlargest(15, "monto_contratado_dop").sort_values(
            "monto_contratado_dop", ascending=True
        )
        fig_inst = px.bar(
            top_inst,
            x="monto_contratado_dop",
            y="unidad_compra",
            orientation="h",
            hover_data=["contratos_vigentes_dop", "proveedores_unicos", "hhi_proveedores"],
            labels={
                "monto_contratado_dop": "Monto Contratado (DOP)",
                "unidad_compra": "Institución",
            },
        )
        fig_inst.update_layout(height=450, margin={"l": 10, "r": 10, "t": 10, "b": 10})
        st.plotly_chart(fig_inst, use_container_width=True)

    with right:
        st.subheader("Señales de Riesgo por Tipo")
        if not sig_df.empty:
            sig_counts = (
                sig_df.groupby("signal_type", as_index=False)
                .size()
                .rename(columns={"size": "cantidad"})
                .sort_values("cantidad", ascending=True)
            )
            fig_sig = px.bar(
                sig_counts,
                x="cantidad",
                y="signal_type",
                orientation="h",
                labels={"cantidad": "Cantidad", "signal_type": "Tipo de Señal"},
            )
            fig_sig.update_layout(height=450, margin={"l": 10, "r": 10, "t": 10, "b": 10})
            st.plotly_chart(fig_sig, use_container_width=True)
        else:
            st.write("No se detectaron señales en el snapshot actual.")

    # 3. Distribución por modalidad y régimen legal
    st.subheader("Procesos por Modalidad y Régimen Legal (Ley 340-06 vs. Ley 47-25)")
    fig_mod = px.bar(
        mod_df.sort_values("total_procesos", ascending=False),
        x="modalidad",
        y="total_procesos",
        color="regimen",
        hover_data=["es_competitiva", "mediana_horas_recepcion", "monto_contratado_dop"],
        labels={"modalidad": "Modalidad", "total_procesos": "Total Procesos", "regimen": "Régimen"},
    )
    fig_mod.update_layout(height=380, margin={"l": 10, "r": 10, "t": 10, "b": 10})
    st.plotly_chart(fig_mod, use_container_width=True)

    st.divider()

    # 4. Explorador interactivo de señales
    st.subheader("Explorador de Señales Detectadas")
    f1, f2, f3 = st.columns([2, 1, 2])
    tipos = ["Todos", *sorted(sig_df["signal_type"].dropna().unique().tolist())]
    sel_tipo = f1.selectbox("Tipo de señal", tipos)
    sel_ver = f2.selectbox("Verificación", ["Todas", "Verificadas (True)", "Descartadas (False)"])
    search_txt = f3.text_input("Buscar por código de proceso o explicación", max_chars=80)

    filtered = sig_df.copy()
    if sel_tipo != "Todos":
        filtered = filtered[filtered["signal_type"] == sel_tipo]
    if sel_ver == "Verificadas (True)":
        filtered = filtered[filtered["verified"] == True]  # noqa: E712
    elif sel_ver == "Descartadas (False)":
        filtered = filtered[filtered["verified"] == False]  # noqa: E712
    if search_txt.strip():
        q = search_txt.strip().lower()
        mask = filtered["codigo_proceso"].astype(str).str.lower().str.contains(
            q, regex=False
        ) | filtered["explanation"].astype(str).str.lower().str.contains(q, regex=False)
        filtered = filtered[mask]

    st.caption(f"Mostrando {len(filtered):,} de {len(sig_df):,} señales.")
    st.dataframe(
        filtered[
            [
                "signal_type",
                "codigo_proceso",
                "codigo_unidad_compra",
                "rpe",
                "metric_value",
                "threshold",
                "verified",
                "explanation",
                "url",
            ]
        ],
        use_container_width=True,
        hide_index=True,
        column_config={
            "url": st.column_config.LinkColumn("Portal DGCP", display_text="Abrir proceso")
        },
    )


if __name__ == "__main__":
    main()
