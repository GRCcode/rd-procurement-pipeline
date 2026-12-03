-- Gold: Marts analíticos (KPIs por institución, modalidad y resumen ejecutivo)

CREATE OR REPLACE TABLE mart_kpis_institucion AS
WITH contratos_dop AS (
    SELECT
        codigo_unidad_compra,
        rpe,
        valor_contratado
    FROM fct_contratos
    WHERE es_vigente
      AND divisa = 'DOP'
      AND valor_contratado > 0
),
contratos_usd AS (
    SELECT
        codigo_unidad_compra,
        COUNT(*) AS contratos_vigentes_usd,
        SUM(valor_contratado) AS monto_contratado_usd
    FROM fct_contratos
    WHERE es_vigente
      AND divisa = 'USD'
      AND valor_contratado > 0
    GROUP BY codigo_unidad_compra
),
totales_inst AS (
    SELECT
        codigo_unidad_compra,
        COUNT(*) AS contratos_vigentes_dop,
        SUM(valor_contratado) AS monto_contratado_dop,
        AVG(valor_contratado) AS ticket_promedio_dop,
        COUNT(DISTINCT rpe) AS proveedores_unicos
    FROM contratos_dop
    GROUP BY codigo_unidad_compra
),
hhi_calc AS (
    SELECT
        s.codigo_unidad_compra,
        ROUND(SUM(POWER(s.monto_prov / NULLIF(t.monto_contratado_dop, 0), 2)) * 10000.0, 1) AS hhi_proveedores
    FROM (
        SELECT codigo_unidad_compra, rpe, SUM(valor_contratado) AS monto_prov
        FROM contratos_dop
        WHERE rpe IS NOT NULL
        GROUP BY codigo_unidad_compra, rpe
    ) s
    JOIN totales_inst t ON s.codigo_unidad_compra = t.codigo_unidad_compra
    GROUP BY s.codigo_unidad_compra
),
procesos_inst AS (
    SELECT
        codigo_unidad_compra,
        COUNT(*) AS total_procesos,
        ROUND(100.0 * AVG(CASE WHEN dirigido_mipymes THEN 1.0 ELSE 0.0 END), 2) AS pct_mipymes
    FROM fct_procesos
    GROUP BY codigo_unidad_compra
)
SELECT
    u.codigo_unidad_compra,
    u.unidad_compra,
    u.acronimo,
    COALESCE(p.total_procesos, 0) AS total_procesos,
    COALESCE(t.contratos_vigentes_dop, 0) AS contratos_vigentes_dop,
    ROUND(COALESCE(t.monto_contratado_dop, 0.0), 2) AS monto_contratado_dop,
    ROUND(COALESCE(t.ticket_promedio_dop, 0.0), 2) AS ticket_promedio_dop,
    COALESCE(t.proveedores_unicos, 0) AS proveedores_unicos,
    COALESCE(h.hhi_proveedores, 0.0) AS hhi_proveedores,
    COALESCE(p.pct_mipymes, 0.0) AS pct_mipymes,
    COALESCE(usd.contratos_vigentes_usd, 0) AS contratos_vigentes_usd,
    ROUND(COALESCE(usd.monto_contratado_usd, 0.0), 2) AS monto_contratado_usd
FROM dim_unidad_compra u
LEFT JOIN procesos_inst p ON u.codigo_unidad_compra = p.codigo_unidad_compra
LEFT JOIN totales_inst t ON u.codigo_unidad_compra = t.codigo_unidad_compra
LEFT JOIN hhi_calc h ON u.codigo_unidad_compra = h.codigo_unidad_compra
LEFT JOIN contratos_usd usd ON u.codigo_unidad_compra = usd.codigo_unidad_compra
WHERE COALESCE(p.total_procesos, 0) > 0
   OR COALESCE(t.contratos_vigentes_dop, 0) > 0
ORDER BY monto_contratado_dop DESC;

CREATE OR REPLACE TABLE mart_kpis_modalidad AS
WITH proc_mod AS (
    SELECT
        p.modalidad,
        COUNT(*) AS total_procesos,
        ROUND(MEDIAN(CASE WHEN p.horas_recepcion >= 0 THEN p.horas_recepcion END), 2) AS mediana_horas_recepcion
    FROM fct_procesos p
    GROUP BY p.modalidad
),
cont_mod AS (
    SELECT
        p.modalidad,
        COUNT(*) AS contratos_vigentes_dop,
        ROUND(SUM(c.valor_contratado), 2) AS monto_contratado_dop
    FROM fct_contratos c
    JOIN fct_procesos p ON c.codigo_proceso = p.codigo_proceso
    WHERE c.es_vigente AND c.divisa = 'DOP'
    GROUP BY p.modalidad
)
SELECT
    m.modalidad,
    m.regimen,
    m.es_competitiva,
    m.grupo,
    COALESCE(pm.total_procesos, 0) AS total_procesos,
    COALESCE(cm.contratos_vigentes_dop, 0) AS contratos_vigentes_dop,
    COALESCE(cm.monto_contratado_dop, 0.0) AS monto_contratado_dop,
    pm.mediana_horas_recepcion
FROM dim_modalidad m
LEFT JOIN proc_mod pm ON m.modalidad = pm.modalidad
LEFT JOIN cont_mod cm ON m.modalidad = cm.modalidad
WHERE COALESCE(pm.total_procesos, 0) > 0
ORDER BY total_procesos DESC;

CREATE OR REPLACE TABLE mart_resumen_ejecutivo AS
SELECT
    (SELECT COUNT(*) FROM fct_procesos) AS total_procesos,
    (SELECT COUNT(*) FROM fct_contratos WHERE es_vigente AND divisa = 'DOP') AS contratos_vigentes_dop,
    (SELECT ROUND(COALESCE(SUM(valor_contratado), 0.0), 2) FROM fct_contratos WHERE es_vigente AND divisa = 'DOP') AS monto_total_dop,
    (SELECT COUNT(*) FROM fct_contratos WHERE es_vigente AND divisa = 'USD') AS contratos_vigentes_usd,
    (SELECT ROUND(COALESCE(SUM(valor_contratado), 0.0), 2) FROM fct_contratos WHERE es_vigente AND divisa = 'USD') AS monto_total_usd,
    (SELECT COUNT(DISTINCT codigo_unidad_compra) FROM mart_kpis_institucion) AS instituciones_activas,
    (SELECT COUNT(*) FROM dim_proveedor) AS proveedores_unicos,
    (SELECT COUNT(*) FROM gold_cohorte_procesos WHERE en_cohorte) AS procesos_en_cohorte,
    (
        SELECT ROUND(
            100.0 * COUNT(DISTINCT CASE WHEN p.codigo_proceso IS NOT NULL THEN c.codigo_proceso END)
            / NULLIF(COUNT(DISTINCT c.codigo_proceso), 0),
            2
        )
        FROM fct_contratos c
        LEFT JOIN fct_procesos p ON c.codigo_proceso = p.codigo_proceso
    ) AS cobertura_contratos_en_procesos_pct;
