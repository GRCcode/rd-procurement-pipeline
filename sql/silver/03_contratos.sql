-- Silver: contratos (normalización de llaves int/str, vigencia y banderas de calidad)
CREATE OR REPLACE TABLE silver_contratos AS
WITH raw AS (
    SELECT *
    FROM read_json(
        '{{bronze_dir}}/contratos/run_id=*/page_*.jsonl.gz',
        format = 'newline_delimited',
        ignore_errors = true,
        columns = {
            codigo_contrato: 'VARCHAR',
            codigo_proceso: 'VARCHAR',
            codigo_unidad_compra: 'VARCHAR',
            unidad_compra: 'VARCHAR',
            rpe: 'VARCHAR',
            razon_social: 'VARCHAR',
            estado_contrato: 'VARCHAR',
            estado_adjudicacion: 'VARCHAR',
            fecha_adjudicacion: 'VARCHAR',
            fecha_creacion_contrato: 'VARCHAR',
            divisa: 'VARCHAR',
            valor_contratado: 'VARCHAR',
            metodo_pago: 'VARCHAR',
            url_contrato: 'VARCHAR',
            _run_id: 'VARCHAR',
            _ingested_at: 'VARCHAR'
        }
    )
),
typed AS (
    SELECT
        TRIM(codigo_contrato) AS codigo_contrato,
        TRIM(codigo_proceso) AS codigo_proceso,
        TRY_CAST(TRIM(codigo_unidad_compra) AS INTEGER) AS codigo_unidad_compra,
        NULLIF(TRIM(unidad_compra), '') AS unidad_compra,
        NULLIF(TRIM(rpe), '') AS rpe,
        NULLIF(TRIM(razon_social), '') AS razon_social,
        NULLIF(TRIM(estado_contrato), '') AS estado_contrato,
        NULLIF(TRIM(estado_adjudicacion), '') AS estado_adjudicacion,
        TRY_CAST(fecha_adjudicacion AS TIMESTAMP) AS fecha_adjudicacion,
        TRY_CAST(fecha_creacion_contrato AS TIMESTAMP) AS fecha_creacion_contrato,
        UPPER(NULLIF(TRIM(divisa), '')) AS divisa,
        TRY_CAST(valor_contratado AS DOUBLE) AS valor_contratado,
        NULLIF(TRIM(metodo_pago), '') AS metodo_pago,
        NULLIF(TRIM(url_contrato), '') AS url_contrato,
        TRIM(_run_id) AS _run_id,
        TRY_CAST(_ingested_at AS TIMESTAMP) AS _ingested_at
    FROM raw
    WHERE NULLIF(TRIM(codigo_contrato), '') IS NOT NULL
      AND NULLIF(TRIM(codigo_proceso), '') IS NOT NULL
),
dedup AS (
    SELECT *
    FROM typed
    QUALIFY ROW_NUMBER() OVER (
        PARTITION BY codigo_contrato
        ORDER BY _run_id DESC, _ingested_at DESC
    ) = 1
)
SELECT
    *,
    (
        COALESCE(estado_adjudicacion, '') <> 'Cancelada'
        AND COALESCE(estado_contrato, '') NOT IN ('Cancelado', 'Rescindido')
    ) AS es_vigente,
    (valor_contratado IS NULL OR valor_contratado <= 0) AS flag_monto_invalido,
    (fecha_adjudicacion IS NOT NULL AND _ingested_at IS NOT NULL AND fecha_adjudicacion > _ingested_at) AS flag_fecha_futura
FROM dedup;
