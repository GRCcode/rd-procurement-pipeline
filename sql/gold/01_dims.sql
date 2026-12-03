-- Gold: Dimensiones (dim_modalidad, dim_umbrales, dim_unidad_compra, dim_proveedor, dim_fecha)

CREATE OR REPLACE TABLE dim_modalidad AS
WITH seed AS (
    SELECT
        TRIM(modalidad) AS modalidad,
        TRIM(regimen) AS regimen,
        CAST(es_competitiva AS BOOLEAN) AS es_competitiva,
        CAST(es_minima_cuantia AS BOOLEAN) AS es_minima_cuantia,
        TRIM(grupo) AS grupo,
        TRIM(fuente) AS fuente
    FROM read_csv_auto('{{seeds_dir}}/modalidades.csv', header = true)
),
unknowns AS (
    SELECT DISTINCT
        p.modalidad,
        'No clasificada' AS regimen,
        false AS es_competitiva,
        false AS es_minima_cuantia,
        'otro' AS grupo,
        'pendiente_clasificacion' AS fuente
    FROM silver_procesos p
    LEFT JOIN seed s ON p.modalidad = s.modalidad
    WHERE p.modalidad IS NOT NULL
      AND s.modalidad IS NULL
)
SELECT * FROM seed
UNION ALL
SELECT * FROM unknowns;

CREATE OR REPLACE TABLE dim_umbrales AS
SELECT
    CAST(anio AS INTEGER) AS anio,
    TRIM(grupo) AS grupo,
    TRIM(objeto_proceso) AS objeto_proceso,
    CAST(monto_min_dop AS DOUBLE) AS monto_min_dop,
    CAST(monto_max_dop AS DOUBLE) AS monto_max_dop,
    TRIM(fuente) AS fuente
FROM read_csv_auto('{{seeds_dir}}/umbrales.csv', header = true);

CREATE OR REPLACE TABLE dim_unidad_compra AS
WITH base AS (
    SELECT
        codigo_unidad_compra,
        unidad_compra,
        acronimo,
        tipo,
        estado
    FROM silver_unidades_compra
),
fallback AS (
    SELECT DISTINCT
        codigo_unidad_compra,
        COALESCE(unidad_compra, 'Unidad #' || CAST(codigo_unidad_compra AS VARCHAR)) AS unidad_compra,
        NULL::VARCHAR AS acronimo,
        'Desconocido' AS tipo,
        'DESCONOCIDO' AS estado
    FROM (
        SELECT codigo_unidad_compra, unidad_compra FROM silver_procesos
        UNION ALL
        SELECT codigo_unidad_compra, unidad_compra FROM silver_contratos
    ) u
    WHERE codigo_unidad_compra IS NOT NULL
      AND codigo_unidad_compra NOT IN (SELECT codigo_unidad_compra FROM base)
    QUALIFY ROW_NUMBER() OVER (PARTITION BY codigo_unidad_compra ORDER BY unidad_compra) = 1
)
SELECT * FROM base
UNION ALL
SELECT * FROM fallback;

CREATE OR REPLACE TABLE dim_proveedor AS
WITH combined AS (
    SELECT rpe, razon_social, 1 AS prioridad, _run_id
    FROM silver_contratos
    WHERE rpe IS NOT NULL
    UNION ALL
    SELECT rpe, razon_social, 2 AS prioridad, _run_id
    FROM silver_ofertas
    WHERE rpe IS NOT NULL
)
SELECT
    rpe,
    COALESCE(razon_social, 'Proveedor RPE ' || rpe) AS razon_social
FROM combined
QUALIFY ROW_NUMBER() OVER (
    PARTITION BY rpe
    ORDER BY prioridad ASC, _run_id DESC, razon_social ASC
) = 1;

CREATE OR REPLACE TABLE dim_fecha AS
WITH all_dates AS (
    SELECT CAST(fecha_publicacion AS DATE) AS fecha
    FROM silver_procesos
    WHERE fecha_publicacion IS NOT NULL
    UNION
    SELECT CAST(fecha_adjudicacion AS DATE) AS fecha
    FROM silver_contratos
    WHERE fecha_adjudicacion IS NOT NULL
)
SELECT
    CAST(strftime(fecha, '%Y%m%d') AS INTEGER) AS fecha_key,
    fecha,
    EXTRACT(YEAR FROM fecha)::INTEGER AS anio,
    EXTRACT(MONTH FROM fecha)::INTEGER AS mes,
    EXTRACT(QUARTER FROM fecha)::INTEGER AS trimestre,
    strftime(fecha, '%Y-%m') AS anio_mes
FROM all_dates
ORDER BY fecha;
