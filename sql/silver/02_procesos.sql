-- Silver: procesos (tipado, deduplicación y banderas de calidad)
CREATE OR REPLACE TABLE silver_procesos AS
WITH raw AS (
    SELECT *
    FROM read_json(
        '{{bronze_dir}}/procesos/run_id=*/page_*.jsonl.gz',
        format = 'newline_delimited',
        ignore_errors = true,
        columns = {
            codigo_proceso: 'VARCHAR',
            codigo_unidad_compra: 'VARCHAR',
            unidad_compra: 'VARCHAR',
            modalidad: 'VARCHAR',
            tipo_excepcion: 'VARCHAR',
            titulo: 'VARCHAR',
            estado_proceso: 'VARCHAR',
            objeto_proceso: 'VARCHAR',
            subobjeto_proceso: 'VARCHAR',
            divisa: 'VARCHAR',
            monto_estimado: 'VARCHAR',
            fecha_publicacion: 'VARCHAR',
            fecha_fin_recepcion_ofertas: 'VARCHAR',
            fecha_estimada_adjudicacion: 'VARCHAR',
            fecha_suscripcion: 'VARCHAR',
            dirigido_mipymes: 'VARCHAR',
            dirigido_mipymes_mujeres: 'VARCHAR',
            proceso_lotificado: 'VARCHAR',
            adquisicion_planeada: 'VARCHAR',
            url: 'VARCHAR',
            _run_id: 'VARCHAR',
            _ingested_at: 'VARCHAR'
        }
    )
),
typed AS (
    SELECT
        TRIM(codigo_proceso) AS codigo_proceso,
        TRY_CAST(TRIM(codigo_unidad_compra) AS INTEGER) AS codigo_unidad_compra,
        NULLIF(TRIM(unidad_compra), '') AS unidad_compra,
        NULLIF(TRIM(modalidad), '') AS modalidad,
        NULLIF(TRIM(tipo_excepcion), '') AS tipo_excepcion,
        NULLIF(TRIM(titulo), '') AS titulo,
        NULLIF(TRIM(estado_proceso), '') AS estado_proceso,
        NULLIF(TRIM(objeto_proceso), '') AS objeto_proceso,
        NULLIF(TRIM(subobjeto_proceso), '') AS subobjeto_proceso,
        UPPER(NULLIF(TRIM(divisa), '')) AS divisa,
        TRY_CAST(monto_estimado AS DOUBLE) AS monto_estimado,
        TRY_CAST(fecha_publicacion AS TIMESTAMP) AS fecha_publicacion,
        TRY_CAST(fecha_fin_recepcion_ofertas AS TIMESTAMP) AS fecha_fin_recepcion_ofertas,
        TRY_CAST(fecha_estimada_adjudicacion AS TIMESTAMP) AS fecha_estimada_adjudicacion,
        TRY_CAST(fecha_suscripcion AS TIMESTAMP) AS fecha_suscripcion,
        LOWER(COALESCE(TRIM(dirigido_mipymes), '')) = 'si' AS dirigido_mipymes,
        LOWER(COALESCE(TRIM(dirigido_mipymes_mujeres), '')) = 'si' AS dirigido_mipymes_mujeres,
        LOWER(COALESCE(TRIM(proceso_lotificado), '')) = 'si' AS es_lotificado,
        LOWER(COALESCE(TRIM(adquisicion_planeada), '')) = 'si' AS adquisicion_planeada,
        NULLIF(TRIM(url), '') AS url,
        TRIM(_run_id) AS _run_id,
        TRY_CAST(_ingested_at AS TIMESTAMP) AS _ingested_at
    FROM raw
    WHERE NULLIF(TRIM(codigo_proceso), '') IS NOT NULL
),
dedup AS (
    SELECT *
    FROM typed
    QUALIFY ROW_NUMBER() OVER (
        PARTITION BY codigo_proceso
        ORDER BY _run_id DESC, _ingested_at DESC
    ) = 1
)
SELECT
    *,
    CASE
        WHEN fecha_publicacion IS NOT NULL AND fecha_fin_recepcion_ofertas IS NOT NULL
        THEN EXTRACT(EPOCH FROM (fecha_fin_recepcion_ofertas - fecha_publicacion)) / 3600.0
        ELSE NULL
    END AS horas_recepcion,
    CASE
        WHEN fecha_publicacion IS NOT NULL AND fecha_fin_recepcion_ofertas IS NOT NULL
        THEN fecha_fin_recepcion_ofertas < fecha_publicacion
        ELSE false
    END AS flag_duracion_negativa,
    (monto_estimado IS NULL OR monto_estimado <= 0) AS flag_monto_invalido,
    (fecha_publicacion IS NOT NULL AND _ingested_at IS NOT NULL AND fecha_publicacion > _ingested_at) AS flag_fecha_futura
FROM dedup;
