-- Silver: unidades_compra (sin columnas de contacto personal / PII)
CREATE OR REPLACE TABLE silver_unidades_compra AS
WITH raw AS (
    SELECT *
    FROM read_json(
        '{{bronze_dir}}/unidades_compra/run_id=*/page_*.jsonl.gz',
        format = 'newline_delimited',
        ignore_errors = true,
        columns = {
            codigo_unidad_compra: 'VARCHAR',
            unidad_compra: 'VARCHAR',
            acronimo: 'VARCHAR',
            tipo: 'VARCHAR',
            estado: 'VARCHAR',
            fecha_registro: 'VARCHAR',
            _run_id: 'VARCHAR',
            _ingested_at: 'VARCHAR'
        }
    )
),
typed AS (
    SELECT
        TRY_CAST(TRIM(codigo_unidad_compra) AS INTEGER) AS codigo_unidad_compra,
        TRIM(unidad_compra) AS unidad_compra,
        NULLIF(TRIM(acronimo), '') AS acronimo,
        NULLIF(TRIM(tipo), '') AS tipo,
        UPPER(NULLIF(TRIM(estado), '')) AS estado,
        TRY_CAST(fecha_registro AS TIMESTAMP) AS fecha_registro,
        TRIM(_run_id) AS _run_id,
        TRY_CAST(_ingested_at AS TIMESTAMP) AS _ingested_at
    FROM raw
    WHERE TRY_CAST(TRIM(codigo_unidad_compra) AS INTEGER) IS NOT NULL
      AND NULLIF(TRIM(unidad_compra), '') IS NOT NULL
)
SELECT *
FROM typed
QUALIFY ROW_NUMBER() OVER (
    PARTITION BY codigo_unidad_compra
    ORDER BY _run_id DESC, _ingested_at DESC
) = 1;
