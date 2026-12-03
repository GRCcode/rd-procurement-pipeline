-- Gold: Motor determinístico y estadístico de señales de riesgo (audit red flags)
-- Nota: estas señales priorizan revisión; NO acusan corrupción.

CREATE OR REPLACE TABLE gold_signals AS

-- 1. single_bid: proceso competitivo en cohorte con contrato vigente y exactamente 1 oferente presentado
WITH single_bid_candidates AS (
    SELECT
        p.codigo_proceso,
        p.codigo_unidad_compra,
        MIN(o.rpe) AS rpe,
        COUNT(DISTINCT o.rpe) AS oferentes_unicos,
        p.url
    FROM fct_procesos p
    JOIN gold_cohorte_procesos coh
        ON p.codigo_proceso = coh.codigo_proceso
       AND coh.en_cohorte
    JOIN dim_modalidad m
        ON p.modalidad = m.modalidad
       AND m.es_competitiva
    JOIN (
        SELECT DISTINCT codigo_proceso
        FROM fct_contratos
        WHERE es_vigente
    ) cv ON p.codigo_proceso = cv.codigo_proceso
    JOIN fct_ofertas o
        ON p.codigo_proceso = o.codigo_proceso
       AND o.es_presentada
       AND o.rpe IS NOT NULL
    GROUP BY p.codigo_proceso, p.codigo_unidad_compra, p.url
    HAVING COUNT(DISTINCT o.rpe) = 1
),
sig_single_bid AS (
    SELECT
        'single_bid' AS signal_type,
        codigo_proceso,
        codigo_unidad_compra,
        rpe,
        CAST(oferentes_unicos AS DOUBLE) AS metric_value,
        1.0 AS threshold,
        'Proceso competitivo adjudicado con un único oferente registrado en la ventana (pendiente de verificación dirigida).' AS explanation,
        url,
        NULL::BOOLEAN AS verified
    FROM single_bid_candidates
),

-- 2. award_above_estimate: suma de contratos vigentes DOP > monto_estimado * (1 + tolerancia)
contratos_por_proceso AS (
    SELECT
        codigo_proceso,
        SUM(valor_contratado) AS total_contratado_dop,
        MIN(rpe) AS rpe_principal,
        MIN(url_contrato) AS url_contrato
    FROM fct_contratos
    WHERE es_vigente
      AND divisa = 'DOP'
      AND valor_contratado > 0
    GROUP BY codigo_proceso
),
sig_award_above AS (
    SELECT
        'award_above_estimate' AS signal_type,
        p.codigo_proceso,
        p.codigo_unidad_compra,
        c.rpe_principal AS rpe,
        ROUND((c.total_contratado_dop - p.monto_estimado) / p.monto_estimado, 4) AS metric_value,
        {{award_overrun_tolerance}} AS threshold,
        'Monto contratado vigente (RD$' || CAST(ROUND(c.total_contratado_dop, 2) AS VARCHAR)
            || ') supera en ' || CAST(ROUND(100.0 * (c.total_contratado_dop - p.monto_estimado) / p.monto_estimado, 1) AS VARCHAR)
            || '% al monto estimado (RD$' || CAST(ROUND(p.monto_estimado, 2) AS VARCHAR) || ').' AS explanation,
        COALESCE(p.url, c.url_contrato) AS url,
        true AS verified
    FROM contratos_por_proceso c
    JOIN fct_procesos p
        ON c.codigo_proceso = p.codigo_proceso
    WHERE p.divisa = 'DOP'
      AND p.monto_estimado > 0
      AND c.total_contratado_dop > p.monto_estimado * (1.0 + {{award_overrun_tolerance}})
),

-- 3. amount_outlier: z-score robusto (mediana/MAD) sobre log(valor_contratado) por (objeto, grupo)
contratos_enriquecidos AS (
    SELECT
        c.codigo_contrato,
        c.codigo_proceso,
        c.codigo_unidad_compra,
        c.rpe,
        c.valor_contratado,
        LN(c.valor_contratado) AS ln_valor,
        COALESCE(p.objeto_proceso, 'Sin especificar') AS objeto_proceso,
        m.grupo AS grupo_modalidad,
        COALESCE(c.url_contrato, p.url) AS url
    FROM fct_contratos c
    JOIN fct_procesos p ON c.codigo_proceso = p.codigo_proceso
    JOIN dim_modalidad m ON p.modalidad = m.modalidad
    WHERE c.es_vigente
      AND c.divisa = 'DOP'
      AND c.valor_contratado > 0
),
group_medians AS (
    SELECT
        objeto_proceso,
        grupo_modalidad,
        COUNT(*) AS n_grupo,
        MEDIAN(ln_valor) AS med_ln
    FROM contratos_enriquecidos
    GROUP BY objeto_proceso, grupo_modalidad
    HAVING COUNT(*) >= {{outlier_min_group_size}}
),
group_mad AS (
    SELECT
        e.objeto_proceso,
        e.grupo_modalidad,
        g.n_grupo,
        g.med_ln,
        MEDIAN(ABS(e.ln_valor - g.med_ln)) AS mad_ln
    FROM contratos_enriquecidos e
    JOIN group_medians g
        ON e.objeto_proceso = g.objeto_proceso
       AND e.grupo_modalidad = g.grupo_modalidad
    GROUP BY e.objeto_proceso, e.grupo_modalidad, g.n_grupo, g.med_ln
    HAVING MEDIAN(ABS(e.ln_valor - g.med_ln)) > 0
),
sig_amount_outlier AS (
    SELECT
        'amount_outlier' AS signal_type,
        e.codigo_proceso,
        e.codigo_unidad_compra,
        e.rpe,
        ROUND((e.ln_valor - g.med_ln) / NULLIF(1.4826 * g.mad_ln, 0), 3) AS metric_value,
        {{outlier_z_threshold}} AS threshold,
        'Contrato ' || e.codigo_contrato || ' (RD$' || CAST(ROUND(e.valor_contratado, 2) AS VARCHAR)
            || ') presenta z-score robusto de '
            || CAST(ROUND((e.ln_valor - g.med_ln) / NULLIF(1.4826 * g.mad_ln, 0), 2) AS VARCHAR)
            || ' dentro de (' || e.objeto_proceso || ', ' || e.grupo_modalidad || ', n=' || CAST(g.n_grupo AS VARCHAR) || ').' AS explanation,
        e.url,
        true AS verified
    FROM contratos_enriquecidos e
    JOIN group_mad g
        ON e.objeto_proceso = g.objeto_proceso
       AND e.grupo_modalidad = g.grupo_modalidad
    WHERE (e.ln_valor - g.med_ln) / NULLIF(1.4826 * g.mad_ln, 0) > {{outlier_z_threshold}}
),

-- 4. short_window_vs_peers: plazo de recepción < percentil 5 de su misma modalidad competitiva
mod_window_stats AS (
    SELECT
        p.modalidad,
        COUNT(*) AS n_mod,
        PERCENTILE_CONT({{short_window_percentile}}) WITHIN GROUP (ORDER BY p.horas_recepcion) AS p05_horas
    FROM fct_procesos p
    JOIN dim_modalidad m
        ON p.modalidad = m.modalidad
       AND m.es_competitiva
    WHERE p.horas_recepcion IS NOT NULL
      AND p.horas_recepcion >= 0
    GROUP BY p.modalidad
    HAVING COUNT(*) >= {{short_window_min_group_size}}
),
sig_short_window AS (
    SELECT
        'short_window_vs_peers' AS signal_type,
        p.codigo_proceso,
        p.codigo_unidad_compra,
        NULL::VARCHAR AS rpe,
        ROUND(p.horas_recepcion, 2) AS metric_value,
        ROUND(s.p05_horas, 2) AS threshold,
        'Plazo de recepción (' || CAST(ROUND(p.horas_recepcion, 1) AS VARCHAR)
            || ' h) inferior al percentil 5 (' || CAST(ROUND(s.p05_horas, 1) AS VARCHAR)
            || ' h) para ' || p.modalidad || ' (n=' || CAST(s.n_mod AS VARCHAR) || ').' AS explanation,
        p.url,
        true AS verified
    FROM fct_procesos p
    JOIN mod_window_stats s ON p.modalidad = s.modalidad
    WHERE p.horas_recepcion IS NOT NULL
      AND p.horas_recepcion >= 0
      AND p.horas_recepcion < s.p05_horas
),

-- 5. supplier_concentration: un proveedor concentra > 40% del gasto DOP en instituciones con >= 10 contratos
inst_spend AS (
    SELECT
        codigo_unidad_compra,
        COUNT(*) AS n_contratos_inst,
        SUM(valor_contratado) AS total_inst_dop
    FROM fct_contratos
    WHERE es_vigente
      AND divisa = 'DOP'
      AND valor_contratado > 0
    GROUP BY codigo_unidad_compra
    HAVING COUNT(*) >= {{concentration_min_contracts}}
),
prov_spend AS (
    SELECT
        codigo_unidad_compra,
        rpe,
        COUNT(*) AS n_contratos_prov,
        SUM(valor_contratado) AS total_prov_dop
    FROM fct_contratos
    WHERE es_vigente
      AND divisa = 'DOP'
      AND valor_contratado > 0
      AND rpe IS NOT NULL
    GROUP BY codigo_unidad_compra, rpe
),
sig_concentration AS (
    SELECT
        'supplier_concentration' AS signal_type,
        'INST-' || CAST(p.codigo_unidad_compra AS VARCHAR) || '-RPE-' || p.rpe AS codigo_proceso,
        p.codigo_unidad_compra,
        p.rpe,
        ROUND(p.total_prov_dop / NULLIF(i.total_inst_dop, 0), 4) AS metric_value,
        {{concentration_share_threshold}} AS threshold,
        'Proveedor RPE ' || p.rpe || ' concentra '
            || CAST(ROUND(100.0 * p.total_prov_dop / NULLIF(i.total_inst_dop, 0), 1) AS VARCHAR)
            || '% del monto contratado DOP (' || CAST(p.n_contratos_prov AS VARCHAR)
            || ' de ' || CAST(i.n_contratos_inst AS VARCHAR) || ' contratos vigentes).' AS explanation,
        NULL::VARCHAR AS url,
        true AS verified
    FROM prov_spend p
    JOIN inst_spend i ON p.codigo_unidad_compra = i.codigo_unidad_compra
    WHERE p.total_prov_dop / NULLIF(i.total_inst_dop, 0) > {{concentration_share_threshold}}
),

-- 6. possible_split (fraccionamiento): >= 3 contratos en 30 días en mínima cuantía cuya suma supera umbral legal
minima_contratos AS (
    SELECT
        c.codigo_contrato,
        c.codigo_proceso,
        c.codigo_unidad_compra,
        c.rpe,
        p.objeto_proceso,
        EXTRACT(YEAR FROM c.fecha_adjudicacion)::INTEGER AS anio,
        c.fecha_adjudicacion,
        c.valor_contratado,
        u.monto_max_dop,
        COALESCE(c.url_contrato, p.url) AS url
    FROM fct_contratos c
    JOIN fct_procesos p ON c.codigo_proceso = p.codigo_proceso
    JOIN dim_modalidad m
        ON p.modalidad = m.modalidad
       AND m.es_minima_cuantia
    JOIN dim_umbrales u
        ON u.grupo = m.grupo
       AND u.objeto_proceso = p.objeto_proceso
       AND u.anio = EXTRACT(YEAR FROM c.fecha_adjudicacion)::INTEGER
    WHERE c.es_vigente
      AND c.divisa = 'DOP'
      AND c.valor_contratado > 0
      AND c.rpe IS NOT NULL
      AND c.fecha_adjudicacion IS NOT NULL
),
rolling_splits AS (
    SELECT
        *,
        COUNT(*) OVER (
            PARTITION BY codigo_unidad_compra, rpe, objeto_proceso
            ORDER BY fecha_adjudicacion
            RANGE BETWEEN INTERVAL '{{split_window_days}} days' PRECEDING AND CURRENT ROW
        ) AS contratos_en_ventana,
        SUM(valor_contratado) OVER (
            PARTITION BY codigo_unidad_compra, rpe, objeto_proceso
            ORDER BY fecha_adjudicacion
            RANGE BETWEEN INTERVAL '{{split_window_days}} days' PRECEDING AND CURRENT ROW
        ) AS suma_en_ventana
    FROM minima_contratos
),
sig_possible_split AS (
    SELECT
        'possible_split' AS signal_type,
        codigo_proceso,
        codigo_unidad_compra,
        rpe,
        ROUND(suma_en_ventana, 2) AS metric_value,
        monto_max_dop AS threshold,
        'Posible fraccionamiento: ' || CAST(contratos_en_ventana AS VARCHAR)
            || ' contratos de mínima cuantía (' || objeto_proceso || ') al proveedor RPE ' || rpe
            || ' en {{split_window_days}} días suman RD$' || CAST(ROUND(suma_en_ventana, 2) AS VARCHAR)
            || ', superando el umbral de RD$' || CAST(ROUND(monto_max_dop, 2) AS VARCHAR) || '.' AS explanation,
        url,
        true AS verified
    FROM rolling_splits
    WHERE contratos_en_ventana >= {{split_min_contracts}}
      AND suma_en_ventana > monto_max_dop
    QUALIFY ROW_NUMBER() OVER (
        PARTITION BY codigo_unidad_compra, rpe, objeto_proceso
        ORDER BY suma_en_ventana DESC, fecha_adjudicacion DESC
    ) = 1
)

SELECT * FROM sig_single_bid
UNION ALL
SELECT * FROM sig_award_above
UNION ALL
SELECT * FROM sig_amount_outlier
UNION ALL
SELECT * FROM sig_short_window
UNION ALL
SELECT * FROM sig_concentration
UNION ALL
SELECT * FROM sig_possible_split;
