-- Gold: Tablas de hechos (codigo_proceso como dimensión degenerada)

CREATE OR REPLACE TABLE fct_procesos AS
SELECT
    p.codigo_proceso,
    p.codigo_unidad_compra,
    p.modalidad,
    CAST(strftime(CAST(p.fecha_publicacion AS DATE), '%Y%m%d') AS INTEGER) AS fecha_publicacion_key,
    p.fecha_publicacion,
    p.fecha_fin_recepcion_ofertas,
    p.objeto_proceso,
    p.estado_proceso,
    p.divisa,
    p.monto_estimado,
    p.horas_recepcion,
    p.flag_duracion_negativa,
    p.flag_monto_invalido,
    p.es_lotificado,
    p.dirigido_mipymes,
    p.adquisicion_planeada,
    p.url
FROM silver_procesos p;

CREATE OR REPLACE TABLE fct_contratos AS
SELECT
    c.codigo_contrato,
    c.codigo_proceso,
    c.codigo_unidad_compra,
    c.rpe,
    CAST(strftime(CAST(c.fecha_adjudicacion AS DATE), '%Y%m%d') AS INTEGER) AS fecha_adjudicacion_key,
    c.fecha_adjudicacion,
    c.estado_contrato,
    c.estado_adjudicacion,
    c.divisa,
    c.valor_contratado,
    c.es_vigente,
    c.flag_monto_invalido,
    c.url_contrato
FROM silver_contratos c;

CREATE OR REPLACE TABLE fct_ofertas AS
SELECT
    o.id_oferta,
    o.codigo_proceso,
    o.codigo_unidad_compra,
    o.rpe,
    o.valor_oferta,
    p.divisa AS divisa_heredada,
    o.estado_oferta,
    o.tipo_oferta,
    o.es_presentada,
    o.fecha_creacion,
    o.fecha_entrega_oferta,
    o.flag_fecha_entrega_futura
FROM silver_ofertas o
LEFT JOIN silver_procesos p
    ON o.codigo_proceso = p.codigo_proceso;
