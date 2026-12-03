-- Gold: Cohorte evaluable (solo procesos con ventana completa de ofertas y maduración)

CREATE OR REPLACE TABLE gold_cohorte_procesos AS
WITH bounds AS (
    SELECT
        (SELECT MIN(fecha_creacion) FROM fct_ofertas WHERE fecha_creacion IS NOT NULL) AS min_oferta_fecha,
        (SELECT MAX(fecha_publicacion) FROM fct_procesos WHERE fecha_publicacion IS NOT NULL) AS max_proceso_fecha
)
SELECT
    p.codigo_proceso,
    p.fecha_publicacion,
    b.min_oferta_fecha AS ventana_inicio,
    b.max_proceso_fecha - INTERVAL '{{cohort_maturation_days}} days' AS ventana_fin,
    {{cohort_maturation_days}} AS dias_maduracion,
    (
        p.fecha_publicacion IS NOT NULL
        AND (b.min_oferta_fecha IS NULL OR p.fecha_publicacion >= b.min_oferta_fecha)
        AND (
            b.max_proceso_fecha IS NULL
            OR p.fecha_publicacion <= b.max_proceso_fecha - INTERVAL '{{cohort_maturation_days}} days'
        )
    ) AS en_cohorte
FROM fct_procesos p
CROSS JOIN bounds b;
