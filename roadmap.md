# Roadmap Técnico — `rd-procurement-pipeline` (v2)

> **Proyecto:** pipeline de datos, control de calidad y señales de riesgo sobre las compras públicas de la República Dominicana.  
> **Fuente:** API de Datos Abiertos de la DGCP — `https://datosabiertos.dgcp.gob.do/api-dgcp/v1` (licencia Apache 2.0, sin API key).  
> **Duración:** 4 fases, unas 50–60 horas en total (unas 12–15 h por semana durante 4 semanas).  
> **Perfiles a los que apunta:** Python Developer Jr., Data Engineer Jr., Analytics Engineer Jr., Analista de Datos/BI.  
> **Última verificación de la API:** 2026-12-02 (todas las cifras de este documento salen de mediciones reales, no de supuestos).

---

## 0. Qué cambió respecto a la v1 (errores corregidos)

La v1 de este roadmap se basaba en una muestra de 500 filas. Al auditarla con unas 26,000 filas reales y revisar el marco legal, encontré errores que habrían producido un proyecto **técnicamente incorrecto**. Este cuadro deja registro de cada uno, porque saber explicar qué asumiste mal y cómo lo detectaste vale mucho en una entrevista.

| # | Error en la v1 | Evidencia real | Corrección en la v2 |
|:-:|:---|:---|:---|
| 1 | Decía que `limit=1000` "funciona" sin más. | Al paginar 20 páginas con `limit=1000`, **4 devolvieron `HTTP 500`** (20%). | Reintentos obligatorios, `limit` configurable (500 por defecto) y un manifiesto que registra las páginas fallidas. La tasa de error por tamaño de página se mide en la Fase 1. |
| 2 | Proponía una extracción con *watermark* que se detenía al llegar a una fecha, asumiendo que la API ordena de más reciente a más antiguo. | El orden **no es estricto**: `procesos`, `contratos` y `ofertas` fallaron la prueba de orden descendente. | Se descarta el corte por fecha. La extracción usa una **ventana fija de N páginas** y el filtrado temporal se hace localmente en SQL. |
| 3 | La regla `short_bidding_window` (<24 h) era una alerta de riesgo. | En `Compras por Debajo del Umbral` el 91.4% de los procesos cierra en menos de 24 h, y en `Contratación Directa Sujeta al Umbral` el 95.1%. Es **legal**: esas modalidades no tienen plazo mínimo. La regla habría marcado más de la mitad de todos los procesos. | Se elimina. Se reemplaza por "plazo atípicamente corto **comparado con su propia modalidad**", aplicada solo a modalidades competitivas. |
| 4 | `amount_p95_outlier`: marcar los montos por encima del percentil 95. | Una regla de percentil marca **siempre ~5%** de los registros por definición. No detecta nada; es tautológica. Además, las modalidades ya se definen por tramos de monto. | Se usa un **z-score robusto (mediana/MAD) sobre `log(monto)`** por grupo comparable, con un mínimo de 30 registros por grupo. |
| 5 | `single_bidder` contaba ofertas dentro de la ventana extraída. | Solo el **69.6%** de los procesos referenciados por contratos aparece en una ventana de 16k procesos. Si las ofertas de un proceso caen fuera de la ventana, el conteo da 0 o 1 y la alerta es un **falso positivo**. | Se define una **cohorte evaluable** y se hace una **verificación dirigida** de cada candidato con `/ofertas?proceso=...`. |
| 6 | Trataba todas las modalidades como un solo régimen. | Los datos mezclan modalidades de la **Ley 340-06** (`Compras por Debajo del Umbral`, `Comparación de Precios`) con las de la **Ley 47-25**, vigente desde 2026 (`Contratación Directa Sujeta al Umbral`). | Se agrega una tabla semilla `seeds/modalidades.csv` que mapea cada modalidad a su régimen, si es competitiva y su grupo. Ninguna regla deja modalidades escritas a mano en el SQL. |
| 7 | Decía que `fecha_entrega_oferta = 2027-02-28` era una fecha "imposible". | `fecha_creacion` nunca está en el futuro; `fecha_entrega_oferta` sí lo está en 66 de 3,000 casos. Lo más probable es que sea una fecha programada, no un error. | Se clasifica como **anomalía de calidad por investigar**, no como fecha inválida. El error de calidad real es otro: **218 procesos con fin de recepción *anterior* a su publicación** (duración negativa). |
| 8 | No decía de dónde sale la divisa de las ofertas. | `/ofertas` **no tiene campo de divisa**. | `valor_oferta` hereda la divisa de su proceso. Las ofertas sin proceso asociado quedan sin divisa y fuera de las métricas monetarias. |
| 9 | La capa Bronze en Parquet se sobrescribía en cada corrida (`data/bronze/{endpoint}.parquet`) y aun así se "deduplicaba por `_ingested_at`". | Contradicción: si cada corrida pisa el archivo anterior, no hay historial que deduplicar ni que reprocesar. Además, inferir tipos en Parquet desde JSON crudo puede fallar con columnas que son todo nulo. | Bronze guarda **JSON crudo comprimido (`.jsonl.gz`) particionado por `run_id`**: es literalmente lo que devolvió la API. Los tipos se asignan en Silver con `TRY_CAST`. |
| 10 | Pydantic y SQL hacían la misma limpieza dos veces (responsabilidades duplicadas). | — | **Pydantic** valida el *contrato* (detecta campos nuevos o faltantes y pone en cuarentena los registros inválidos) y define los modelos de respuesta de FastAPI. **SQL** hace la limpieza y el tipado. |
| 11 | Usar Python 3.14 local "sin problema" y desplegar en Streamlit Cloud. | Streamlit Cloud usa versiones estables por defecto (3.12), y las librerías con extensiones en C/C++ (DuckDB, PyArrow) pueden no tener *wheels* para versiones muy nuevas. | El proyecto se fija en **Python 3.12** con `.python-version`, igual en local, CI y Cloud. |
| 12 | Decisiones abiertas: "argparse / Typer", "respx o unittest.mock". | — | Decidido: **Typer** y **respx**. Las dependencias se separan en grupos `api`, `dashboard` y `dev`. |
| 13 | El dashboard en la nube iba a leer una muestra de 500 filas. | Con 500 filas casi no hay cruces entre tablas (64 en la muestra), así que el dashboard saldría prácticamente vacío. | El dashboard lee un **snapshot publicado de las tablas Gold** (Parquet, < 10 MB) generado por el pipeline completo. Los tests usan *fixtures* sintéticas controladas. |
| 14 | No mencionaba datos personales ni licencias. | `/proveedores` trae teléfonos, correos y nombres de contacto, incluso de personas físicas. | Esas columnas se excluyen desde Silver. El README incluye la atribución a la DGCP (Apache 2.0) y el código propio lleva licencia MIT. |
| 15 | No mencionaba la descarga masiva disponible. | `/tablas/procesos?Type=csv` devuelve **todo el histórico** (252 MB, unos 105 s). | Se documenta como modo opcional `backfill` (Fase 5). No va en el núcleo porque solo existe para procesos y contratos, no para ofertas. |
| 16 | Mermaid con etiquetas `<br/>`, el ER conectaba tablas de hechos entre sí y se afirmaba que `CREATE OR REPLACE` era "atómico". | — | Diagramas corregidos. `codigo_proceso` se trata como **dimensión degenerada**, y la atomicidad se garantiza envolviendo Gold en una **transacción** (`BEGIN … COMMIT`). |

---

## 1. El problema y por qué este proyecto

### Qué resuelve
La DGCP publica más de 650k procesos, 747k contratos y 1.5M ofertas, pero:
- Están repartidos en endpoints separados, sin relaciones construidas entre sí.
- Hay tipos inconsistentes entre endpoints, duraciones negativas, mezcla de divisas, contratos cancelados (7.5% de las adjudicaciones en la muestra) y dos regímenes legales mezclados.
- No existe una capa lista para responder preguntas como "¿cuánto contrata cada institución?", "¿cuánta competencia real hubo?" o "¿qué procesos merecen revisión?".

El proyecto **ingesta, valida, modela y expone** esos datos con un pipeline Medallion, una API REST y un dashboard público.

### Por qué destaca sin ser nicho
- **Las habilidades son transferibles:** consumir APIs con fallos reales, contratos de datos, SQL analítico, modelado dimensional, tests, CI, APIs y visualización. Es el trabajo diario en cualquier empresa de datos.
- **Los problemas son reales y documentados:** cada decisión del proyecto responde a un fallo medido (las 16 filas de la Sección 0). Eso es justo lo que separa un proyecto real de un tutorial.
- **Se entiende rápido:** cualquiera sabe qué es una compra, un proveedor y un contrato. No hace falta leerse un manual regulatorio.

### Lo que este proyecto NO afirma
Las señales de riesgo **no acusan corrupción**. Son **prioridades de revisión** (*red flags*), el mismo enfoque que usa la metodología de Open Contracting Partnership. Esta frase va en el README y en la cabecera del dashboard.

---

## 2. Hechos medidos de la API (base de todas las decisiones)

### 2.1 Endpoints usados

| Endpoint | Registros totales | Campos | Latencia observada | Uso |
|:---|---:|:-:|:---|:---|
| `/procesos` | ~650,696 | 36 | 0.2 s (100) · 0.9 s (1000) | `fct_procesos` |
| `/contratos` | ~747,365 | 16 | ~0.1 s (100) | `fct_contratos` |
| `/ofertas` | ~1,525,556 | 14 | ~0.25 s (100) | `fct_ofertas` |
| `/unidades_compra` | 774 | 12 | ~1 s | `dim_unidad_compra` |
| `/ofertas?proceso=X` | — | 14 | ~0.07 s | verificación dirigida |
| `/tablas/procesos?Type=csv` | histórico completo | ~30 | ~105 s, 252 MB | backfill opcional |

### 2.2 Comportamientos que condicionan el diseño

| Hecho | Consecuencia |
|:---|:---|
| `limit=1000` falló con `HTTP 500` en 4 de 20 páginas. | Reintentos con *backoff* y `limit` configurable. Una página fallida no aborta la corrida: se registra en el manifiesto. |
| `startdate`/`enddate` devuelven `HTTP 500` en cualquier formato probado (`YYYY-MM-DD`, `DD/MM/YYYY`, `YYYYMMDD`). | No se filtra por fecha en el servidor. |
| El orden por fecha es aproximado, no estricto. | Ventana fija de N páginas y filtrado temporal local. |
| La misma página pedida dos veces con 20 s de diferencia devolvió exactamente lo mismo. | La paginación por *offset* es estable dentro de una corrida corta. Los duplicados ocasionales (la API se actualiza unas 4 veces al día) se resuelven con deduplicación en Silver. |
| `codigo_unidad_compra` y `rpe` cambian de `int` a `str` según el endpoint. | Llaves normalizadas en Silver (`codigo_unidad_compra INTEGER`, `rpe VARCHAR`). |
| Cada `rpe` tiene una sola `razon_social` (0 conflictos en la muestra). | `dim_proveedor` se construye de forma fiable a partir de contratos y ofertas. Hay un test que vigila que siga siendo así. |
| Un proceso puede tener muchos contratos (hasta 46 en la muestra; 270 procesos con más de uno). | Las métricas por proceso agregan contratos **antes** de compararlos con el monto estimado. |
| 16k procesos cubren unas 10 semanas, pero solo el 69.6% de los procesos que aparecen en contratos recientes está en esa ventana. | Hace falta una **cohorte evaluable** (Sección 6.1). |
| En las ofertas, `estado_evaluacion` es `Pendiente` en el 98% de los casos. | No se puede usar el resultado de la evaluación. Solo se cuentan las ofertas presentadas (excluyendo `Cancelada`). |

---

## 3. Arquitectura

```mermaid
flowchart LR
    API["API DGCP"] --> EXT["Extraccion: httpx + tenacity"]
    EXT --> BR["Bronze: JSONL.gz por run_id + manifest.json"]
    EXT --> CT["Contrato Pydantic: drift y cuarentena"]
    BR --> SV["Silver DuckDB: TRY_CAST, dedup, limpieza, sin PII"]
    SEED["Seeds CSV: modalidades y umbrales"] --> GD
    SV --> DQ["Data Quality: checks + reporte"]
    SV --> GD["Gold DuckDB: estrella + marts + senales"]
    GD --> VER["Verificacion dirigida de candidatos"]
    VER --> GD
    GD --> PUB["Snapshot Parquet publicado"]
    GD --> FA["FastAPI read_only"]
    PUB --> ST["Streamlit Cloud"]
```

### Contrato de cada capa

| Capa | Contiene | Regla de oro |
|:---|:---|:---|
| **Bronze** | Respuesta cruda de cada página en `data/bronze/{endpoint}/run_id={ts}/page_{n}.jsonl.gz` + `manifest.json` (páginas pedidas, fallidas, filas, latencias). | Nunca se modifica. Es la única fuente para reprocesar sin volver a llamar a la API. |
| **Silver** | Una tabla por entidad, tipada (`TRY_CAST`), deduplicada por llave natural, con textos normalizados, banderas de calidad y **sin columnas de contacto personal**. | Si un valor no se puede convertir, queda `NULL` + bandera, no rompe la corrida. |
| **Gold** | Modelo estrella, marts de KPIs y tabla `signal_*`. | Se reconstruye dentro de una transacción: o se actualiza todo, o no se actualiza nada. |

**¿Por qué Medallion?** Cambiar una regla de negocio no obliga a volver a descargar nada: se reprocesa desde Bronze en segundos. Y cada error queda aislado en la capa donde ocurre.

---

## 4. Decisiones tecnológicas

| Componente | Elección | Descartado | Por qué |
|:---|:---|:---|:---|
| Lenguaje | **Python 3.12** fijado en `.python-version` | 3.14 local | Que local, CI y Streamlit Cloud usen la misma versión elimina errores de "en mi PC funciona" y garantiza *wheels* de DuckDB y PyArrow. |
| Gestor de entorno | **uv** + `uv.lock` | pip + requirements.txt | Lockfile reproducible, instala muy rápido y es estándar en 2026. Si no está disponible, `pip install -e .[dev]` funciona igual porque todo vive en `pyproject.toml`. |
| Estructura | **`src/` layout + `pyproject.toml` (PEP 621)** | scripts sueltos | Evita imports accidentales desde la raíz y vuelve el paquete instalable. |
| HTTP | **httpx** | requests | Timeouts separados (conexión/lectura), *connection pooling* y un mock limpio con respx. |
| Reintentos | **tenacity** | bucles manuales | *Exponential backoff* con *jitter* declarativo, solo para errores transitorios (`429`, `5xx`, timeouts). El `400` no se reintenta. |
| Contrato de datos | **Pydantic v2** | validar a mano | Detecta *schema drift* (campos nuevos o faltantes), pone en cuarentena los registros inválidos y reutiliza los modelos en FastAPI. |
| Bronze | **JSONL.gz** | Parquet en Bronze | Guarda lo que devolvió la API sin inferir tipos, que es la definición misma de Bronze. DuckDB lo lee directo con `read_json`. |
| Motor analítico | **DuckDB** | Postgres/ClickHouse en Docker, SQLite | OLAP columnar en un solo archivo, sin servidor y con poco consumo de RAM (la restricción de 16 GB que descartó Docker). SQL moderno: `QUALIFY`, *window functions*, `MEDIAN`, `TRY_CAST`. |
| Transformaciones | **SQL versionado** (`sql/silver`, `sql/gold`) | todo en Pandas | SQL es el requisito número 1 de las vacantes en RD, y el SQL se revisa mejor en un *pull request* que una cadena de DataFrames. |
| Reglas configurables | **Seeds CSV** (`seeds/`) | constantes en el código | Las modalidades y los umbrales cambian con la ley (340-06 → 47-25). Actualizarlos es editar un CSV, no reescribir SQL. |
| CLI | **Typer** | argparse, Airflow | Comandos tipados con ayuda automática. Airflow es excesivo para un *batch* local. |
| API | **FastAPI** + DuckDB `read_only=True` | Flask | Swagger automático y validación de respuestas. Abrir en solo lectura evita conflictos con el escritor del pipeline (DuckDB admite un solo escritor). |
| Dashboard | **Streamlit** + snapshot Parquet | Power BI únicamente | Código versionado y demo pública gratuita. El mismo snapshot se puede abrir en Power BI como extra opcional. |
| Calidad | **pytest + respx + ruff + GitHub Actions** | — | Tests sin internet, *lint* en milisegundos y *badge* de CI visible. |

**Dependencias por grupo** en `pyproject.toml`:
- **base:** `httpx`, `tenacity`, `pydantic`, `pydantic-settings`, `duckdb`, `pyarrow`, `typer`
- **`[api]`:** `fastapi`, `uvicorn`
- **`[dashboard]`:** `streamlit`, `plotly`
- **`[dev]`:** `pytest`, `respx`, `ruff`

---

## 5. Modelo de datos (Gold)

```mermaid
erDiagram
    dim_unidad_compra ||--o{ fct_procesos : codigo_unidad_compra
    dim_unidad_compra ||--o{ fct_contratos : codigo_unidad_compra
    dim_modalidad ||--o{ fct_procesos : modalidad
    dim_proveedor ||--o{ fct_contratos : rpe
    dim_proveedor ||--o{ fct_ofertas : rpe
    dim_fecha ||--o{ fct_procesos : fecha_publicacion_key
    dim_fecha ||--o{ fct_contratos : fecha_adjudicacion_key

    dim_modalidad {
        string modalidad PK
        string regimen
        boolean es_competitiva
        string grupo
    }
    fct_procesos {
        string codigo_proceso PK
        int codigo_unidad_compra FK
        string modalidad FK
        int fecha_publicacion_key FK
        string objeto_proceso
        string divisa
        double monto_estimado
        double horas_recepcion
        boolean flag_duracion_negativa
        boolean es_lotificado
    }
    fct_contratos {
        string codigo_contrato PK
        string codigo_proceso
        int codigo_unidad_compra FK
        string rpe FK
        int fecha_adjudicacion_key FK
        string divisa
        double valor_contratado
        boolean es_vigente
    }
    fct_ofertas {
        string id_oferta PK
        string codigo_proceso
        string rpe FK
        double valor_oferta
        string divisa_heredada
        boolean es_presentada
    }
```

### Granularidad (*grain*) y reglas clave
- **`fct_procesos`:** 1 fila por `codigo_proceso`.
- **`fct_contratos`:** 1 fila por `codigo_contrato`.
- **`fct_ofertas`:** 1 fila por `id_oferta`.
- **`codigo_proceso` es una dimensión degenerada:** las tablas de hechos no se unen entre sí directamente. Se consultan "a lo ancho" (*drill-across*) agregando cada una al nivel de proceso y uniendo después. Esto evita el doble conteo clásico, por ejemplo sumar `valor_contratado` multiplicado por el número de ofertas.
- **`es_vigente`** = `estado_adjudicacion <> 'Cancelada'` AND `estado_contrato NOT IN ('Cancelado','Rescindido')`.
- **`es_presentada`** = `estado_oferta <> 'Cancelada'`.
- **Métricas monetarias:** solo en `DOP`. Las filas en `USD` se reportan aparte; no se convierten, porque inventar un tipo de cambio sería un sesgo.

---

## 6. Señales de riesgo (`signal_*`) — rediseñadas

### 6.1 Cohorte evaluable (resuelve el error #5)
Una señal solo se calcula sobre procesos cuyos datos relacionados están **completos** dentro de lo extraído:

```text
cohorte = procesos con fecha_publicacion
          >= min(fecha_creacion de las ofertas extraídas)   -- sus ofertas caen dentro de la ventana
          AND <= fecha_corte - 30 días                       -- tuvieron tiempo de adjudicarse
```

Cada corrida informa el **tamaño de la cohorte** y su **cobertura de cruce**, y el dashboard los muestra. Ocultar la cobertura sería maquillar los datos.

### 6.2 Reglas

| Regla | Ámbito | Lógica | Parámetros (en `config`) |
|:---|:---|:---|:---|
| **`single_bid`** | Cohorte · `es_competitiva` · proceso con contrato vigente | `COUNT(DISTINCT rpe)` de ofertas presentadas = 1. Después, **verificación dirigida**: se vuelve a consultar `/ofertas?proceso=X` y se confirma o descarta. | — |
| **`award_above_estimate`** | Contratos vigentes en DOP, agregados por proceso | `SUM(valor_contratado) > monto_estimado × (1 + tolerancia)`, solo si el proceso está en DOP. | `tolerancia = 0.15` |
| **`amount_outlier`** | Contratos vigentes en DOP | Por grupo (`objeto_proceso`, `grupo` de modalidad): z robusto = `(log(v) − mediana) / NULLIF(1.4826 × MAD, 0)`; se marca si z > 3.5. Grupos con n < 30 o `MAD = 0` se omiten. | `z = 3.5`, `n_min = 30` |
| **`short_window_vs_peers`** | Modalidades competitivas | `horas_recepcion` < percentil 5 de **su misma modalidad**, y el grupo tiene n ≥ 30. | `p = 0.05` |
| **`supplier_concentration`** | Instituciones con ≥ 10 contratos vigentes en la ventana | Un proveedor concentra > 40% del monto en DOP de la institución. El HHI se publica como KPI de contexto. | `share = 0.40`, `n_min = 10` |
| **`possible_split`** *(fraccionamiento)* | Modalidades de mínima cuantía | Misma institución + mismo proveedor + mismo `objeto_proceso`, ≥ 3 contratos en 30 días cuya suma supera el umbral de la modalidad para ese año (`seeds/umbrales.csv`). | `dias = 30`, `n_min = 3` |

**Por qué `possible_split` es la señal más relevante para RD:** unos 2 de cada 3 procesos de la muestra son de mínima cuantía (`Compras por Debajo del Umbral` + `Contratación Directa Sujeta al Umbral`). Dividir una compra para quedarse por debajo del umbral es la *red flag* clásica en este tipo de modalidades.

> [!IMPORTANT]
> **Tarea de investigación obligatoria (Fase 3):** llenar `seeds/modalidades.csv` (régimen, si es competitiva) y `seeds/umbrales.csv` (montos por año y objeto) **desde fuentes oficiales**: la Ley 47-25, el Decreto 52-26 y la Resolución PNP-03-2026 de la DGCP. Las fuentes secundarias consultadas indican un tope de RD\$268,111.37 para la Contratación Directa Sujeta al Umbral (bienes y servicios, 2026), pero **ese valor debe confirmarse en el documento oficial** antes de usarlo. Cada fila del seed lleva una columna `fuente` con el enlace.

Cada señal genera: `signal_type`, `codigo_proceso`, `metric_value`, `threshold`, `explanation` en español, `url` oficial y `verified` (para `single_bid`).

### 6.3 Checks de calidad de datos (separados de las señales)
Llave primaria única y no nula · `monto <= 0` · `horas_recepcion < 0` (218 casos observados) · fechas posteriores a la extracción · cobertura de cruce contratos→procesos y ofertas→procesos · un `rpe` con más de una `razon_social` · campos nuevos o faltantes contra el contrato Pydantic.

**Severidad:** un `error` (llave duplicada) detiene la publicación; un `warning` se reporta y la corrida continúa.

---

## 7. Estructura del repositorio

```text
rd-procurement-pipeline/
├── .github/workflows/ci.yml
├── .python-version                 # 3.12
├── pyproject.toml / uv.lock
├── LICENSE                         # MIT (código propio)
├── README.md / roadmap.md
├── seeds/
│   ├── modalidades.csv             # modalidad, regimen, es_competitiva, grupo, fuente
│   └── umbrales.csv                # anio, modalidad, objeto, monto_max, fuente
├── sql/
│   ├── silver/  01_unidades.sql  02_procesos.sql  03_contratos.sql  04_ofertas.sql
│   └── gold/    01_dims.sql  02_facts.sql  03_cohorte.sql  04_marts.sql  05_signals.sql
├── src/rd_procurement/
│   ├── config.py                   # pydantic-settings: URLs, limit, páginas, umbrales
│   ├── logging_config.py
│   ├── extract/  client.py  bronze.py  manifest.py
│   ├── contracts/  models.py       # contratos Pydantic por endpoint
│   ├── transform/  warehouse.py  quality.py  verify.py  publish.py
│   ├── api/  main.py  schemas.py
│   └── cli.py                      # Typer: extract | transform | verify | publish | run
├── app/dashboard.py
├── data/                           # todo ignorado por git excepto published/
│   ├── bronze/  warehouse/  quarantine/
│   └── published/                  # snapshot Gold en Parquet (< 10 MB), versionado en cada release
└── tests/
    ├── fixtures/                   # JSON sintético diseñado para disparar cada regla
    ├── test_client.py  test_contracts.py  test_silver.py
    ├── test_signals.py  test_quality.py  test_api.py
```

---

## 8. Plan de ejecución

### Fase 1 — Fundación + extracción Bronze (~14 h)
1. Repo: `git init`, `.gitignore`, `.python-version`, `pyproject.toml` con grupos, `uv sync`, `LICENSE`.
2. `config.py` (pydantic-settings, sobrescribible con variables de entorno) y logging estructurado.
3. `client.py`: `DGCPClient` con `httpx.Client(timeout=httpx.Timeout(60.0, connect=5.0))`, `User-Agent` identificable, *throttling* de unos 0.2 s entre páginas (respeto a un servicio público), `tenacity` (5 intentos, *backoff* exponencial con *jitter*, solo errores transitorios) y `iter_pages(endpoint, limit, max_pages)`.
4. `bronze.py` + `manifest.py`: escribir cada página como `.jsonl.gz` y el manifiesto de la corrida.
5. **Experimento medido:** tasa de `HTTP 500` con `limit` en 250, 500 y 1000 (20 páginas cada uno). Fija el valor por defecto con datos y lo documenta en el README.
6. CLI: `rdp extract --pages 20 --limit 500`.

**Criterio de "hecho":** `rdp extract` termina sin excepciones aunque falle alguna página, el manifiesto refleja exactamente las páginas fallidas y existe el primer test con respx (un 500 seguido de un 200 se recupera solo).

### Fase 2 — Contratos, Silver y calidad de datos (~14 h)
1. `contracts/models.py`: un modelo por endpoint con `extra="allow"` para **detectar** campos nuevos sin romper la corrida. Los registros que no pasan el contrato van a `data/quarantine/`.
2. `sql/silver/*`: `read_json` sobre Bronze, `TRY_CAST` de tipos y llaves, `TRIM`, deduplicación con `QUALIFY ROW_NUMBER() OVER (PARTITION BY llave ORDER BY _run_id DESC) = 1`, banderas de calidad y exclusión de columnas personales.
3. `quality.py`: los checks de la Sección 6.3 y un reporte en consola + `quality_report.json`.
4. Dimensiones y hechos de Gold (`01_dims.sql`, `02_facts.sql`), con `dim_modalidad` desde el seed.

**Criterio de "hecho":** correr `rdp transform` dos veces seguidas da conteos idénticos (idempotencia probada con un test), y el reporte muestra los problemas reales (llaves int/str normalizadas, duraciones negativas contadas).

### Fase 3 — Cohorte, señales, verificación y CI (~16 h)
1. Investigación legal → `seeds/modalidades.csv` y `seeds/umbrales.csv` con su columna `fuente`.
2. `03_cohorte.sql`, `04_marts.sql` (KPIs por institución, modalidad y mes; HHI) y `05_signals.sql`.
3. `verify.py`: consulta dirigida de los candidatos `single_bid` y actualiza `verified`.
4. Tests en `test_signals.py`: para **cada regla**, un caso que debe disparar y uno que no (por ejemplo: grupo con n < 30 → no evalúa; proceso en USD → no se compara; contrato cancelado → ignorado).
5. `ci.yml`: `uv sync`, `ruff check`, `ruff format --check`, `pytest`, en Python 3.12.

**Criterio de "hecho":** CI en verde, cada señal con su prueba positiva y negativa, y el reporte de corrida con el tamaño de la cohorte y su cobertura.

### Fase 4 — API, dashboard y publicación (~12 h)
1. FastAPI (DuckDB en `read_only`): `GET /health` (última corrida y cobertura), `GET /kpis`, `GET /instituciones?order_by=&limit=`, `GET /signals?type=&institucion=&verified=&page=` y `GET /procesos/{codigo}` (proceso + contratos + ofertas + señales). Tests con `TestClient`.
2. `publish.py`: exporta los marts y las señales a `data/published/*.parquet`.
3. Streamlit: KPIs, top instituciones, señales por tipo, explorador filtrable con enlace al portal oficial, y un bloque fijo de **metodología y limitaciones** (cohorte, cobertura, "no acusa corrupción").
4. README: problema → arquitectura → hallazgos reales con cifras → decisiones y trade-offs → cómo ejecutarlo → limitaciones → atribución a la DGCP. Video de 2–3 minutos.

**Criterio de "hecho":** alguien que clona el repo lo tiene corriendo con `uv sync && rdp run --pages 5` en menos de 5 minutos, y el dashboard público funciona sin ejecutar el pipeline.

### Fase 5 — Extensiones (solo después de publicar las fases 1–4)
- Modo `backfill` con `/tablas/procesos?Type=csv` y `/tablas/contratos` (histórico completo, con mapeo de columnas, porque el CSV usa otros nombres: `CARATULA`, `MONEDA`…).
- Corrida programada con GitHub Actions (`schedule`) que publique el snapshot como *release asset*, para no inflar el historial de git.
- Agrupar por clasificación UNSPSC (`/contratos/articulos`) para comparar montos de artículos equivalentes.
- dbt-duckdb, si el puesto al que apuntas lo pide.

---

## 9. Riesgos y mitigación

| Riesgo | Mitigación |
|:---|:---|
| La API falla o está lenta (ya pasó: 20% de `500` con `limit=1000`). | Reintentos, manifiesto, corridas parciales válidas y un dashboard que lee el snapshot publicado. |
| Cambia el esquema de la API. | Contrato Pydantic con detección de *drift* + cuarentena. Bronze conserva el crudo. |
| Cambian la ley o los umbrales. | Seeds versionados con su fuente. Las reglas no tienen valores escritos en el código. |
| Falsos positivos en las señales. | Cohorte evaluable, mínimos por grupo, verificación dirigida y metodología visible. |
| Exponer datos personales. | Exclusión en Silver + test que falla si aparecen columnas de contacto en Gold. |
| *Scope creep*. | Nada de la Fase 5 hasta publicar la 4. |

---

## 10. Preguntas de entrevista que podrás defender

1. **"¿Qué supuesto tuyo resultó falso?"** — Que la API ordenaba por fecha y que `limit=1000` era estable. Lo medí, rediseñé la extracción con una ventana fija y reintentos, y documenté la tasa de error.
2. **"¿Por qué no usaste un percentil para detectar montos atípicos?"** — Porque un percentil marca siempre el mismo porcentaje por construcción. Usé un z-score robusto sobre `log(monto)` dentro de grupos comparables, con un tamaño mínimo de grupo.
3. **"¿Cómo evitas falsos positivos en `single_bid`?"** — Con una cohorte evaluable cuyas ofertas caen dentro de la ventana, y una verificación dirigida contra la API para cada candidato.
4. **"¿Cómo garantizas la idempotencia?"** — Bronze es inmutable y está particionado por corrida, Silver deduplica por llave natural, Gold se reconstruye dentro de una transacción, y hay un test que compara dos corridas.
5. **"¿Por qué DuckDB y no Postgres o Spark?"** — La carga es analítica (OLAP), de cientos de miles de filas, en una máquina de 16 GB: DuckDB da rendimiento columnar sin servidor. Si el volumen creciera, el SQL se adapta a motores como BigQuery o Snowflake con cambios menores de dialecto.
6. **"¿Qué pasó con el cambio de ley?"** — Los datos mezclan modalidades de la Ley 340-06 y de la 47-25. Lo modelé con una tabla semilla de modalidades, en lugar de dejarlas escritas en el SQL.

---

## 11. Registro de cambios ejecutados (Fases 1–4 completadas)

Todas las fases base (**Fases 1, 2, 3 y 4**) fueron implementadas y verificadas:

- **Tamaño de página fijado en `250` por evidencia empírica:** El benchmark real (`rdp benchmark-api --pages 15`) mostró 6.7% de errores HTTP 500 con `limit=250` frente a 13.3% (`500`) y 26.7% (`1000`), debido a registros corruptos en el servidor de origen.
- **Lectura JSON robusta en DuckDB 2.0:** `sql/silver/*.sql` usa `read_json(..., columns={...: 'VARCHAR'})` + `TRY_CAST` en lugar de `all_varchar` (no soportado en `read_json` de DuckDB 2.0).
- **Cohorte configurable (`cohort_maturation_days`):** 30 días por defecto en producción; `0` días en `rdp demo` y pruebas cortas para evitar cohortes vacías.
- **Hardening de seguridad (`src/rd_procurement/security.py`):**
  - Validación obligatoria de HTTPS en `api_base_url`.
  - Allow-list de endpoints y regex estricta para `run_id` (previene *path traversal*).
  - Escape de literales de ruta en SQL y consultas 100% parametrizadas (`?`) en FastAPI.
  - Allow-list `Literal` para `order_by` y límites estrictos de paginación en FastAPI.
  - Redacción automática de campos PII en cuarentena (`[REDACTED]`) y sanitización de URLs externas (`http`/`https` únicamente, bloqueando `javascript:`/`data:`).
  - Cabeceras de seguridad HTTP (`X-Content-Type-Options`, `X-Frame-Options`, `Referrer-Policy`) y escucha local `127.0.0.1` por defecto en `rdp serve`.
- **Fase 4 completada:** API FastAPI (`src/rd_procurement/api/`) con fallback automático a Parquet publicado, Dashboard Streamlit + Plotly (`app/dashboard.py`), `requirements.txt` para despliegue en Streamlit Community Cloud, y CI actualizado con `--all-extras`.

