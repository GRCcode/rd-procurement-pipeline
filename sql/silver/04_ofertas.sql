-- Silver: ofertas (sin divisa propia; hereda divisa de proceso en Gold)
CREATE OR REPLACE TABLE silver_ofertas AS
WITH raw AS (
    SELECT *
    FROM read_json(
        '{{bronze_dir}}/ofertas/run_id=*/page_*.jsonl.gz',
        format = 'newline_delimited',
        ignore_errors = true,
        columns = {
            id_oferta: 'VARCHAR',
            codigo_proceso: 'VARCHAR',
            codigo_unidad_compra: 'VARCHAR',
            unidad_compra: 'VARCHAR',
            rpe: 'VARCHAR',
            razon_social: 'VARCHAR',
            valor_oferta: 'VARCHAR',
            estado_oferta: 'VARCHAR',
            estado_evaluacion: 'VARCHAR',
            tipo_oferta: 'VARCHAR',
            fecha_creacion: 'VARCHAR',
            fecha_entrega_oferta: 'VARCHAR',
            _run_id: 'VARCHAR',
            _ingested_at: 'VARCHAR'
        }
    )
),
typed AS (
    SELECT
        TRIM(id_oferta) AS id_oferta,
        TRIM(codigo_proceso) AS codigo_proceso,
        TRY_CAST(TRIM(codigo_unidad_compra) AS INTEGER) AS codigo_unidad_compra,
        NULLIF(TRIM(unidad_compra), '') AS unidad_compra,
        NULLIF(TRIM(rpe), '') AS rpe,
        NULLIF(TRIM(razon_social), '') AS razon_social,
        TRY_CAST(valor_oferta AS DOUBLE) AS valor_oferta,
        NULLIF(TRIM(estado_oferta), '') AS estado_oferta,
        NULLIF(TRIM(estado_evaluacion), '') AS estado_evaluacion,
        NULLIF(TRIM(tipo_oferta), '') AS tipo_oferta,
        TRY_CAST(fecha_creacion AS TIMESTAMP) AS fecha_creacion,
        TRY_CAST(fecha_entrega_oferta AS TIMESTAMP) AS fecha_entrega_oferta,
        TRIM(_run_id) AS _run_id,
        TRY_CAST(_ingested_at AS TIMESTAMP) AS _ingested_at
    FROM raw
    WHERE NULLIF(TRIM(id_oferta), '') IS NOT NULL
      AND NULLIF(TRIM(codigo_proceso), '') IS NOT NULL
),
dedup AS (
    SELECT *
    FROM typed
    QUALIFY ROW_NUMBER() OVER (
        PARTITION BY id_oferta
        ORDER BY _run_id DESC, _ingested_at DESC
    ) = 1
)
SELECT
    *,
    (COALESCE(estado_oferta, '') <> 'Cancelada') AS es_presentada,
    (fecha_creacion IS NOT NULL AND _ingested_at IS NOT NULL AND fecha_creacion > _ingested_at) AS flag_fecha_creacion_futura,
    (fecha_entrega_oferta IS NOT NULL AND _ingested_at IS NOT NULL AND fecha_entrega_oferta > _ingested_at) AS flag_fecha_entrega_futura
FROM dedup;
