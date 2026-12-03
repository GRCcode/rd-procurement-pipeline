# Resumen de Implementación — Fases 1, 2, 3 y 4 (Proyecto Completo)

Documento conciso con todo lo construido, cómo se implementó, las medidas de seguridad aplicadas y qué soluciones se eligieron o descartaron.

---

## 1. Qué se construyó

- **Entorno y empaquetado profesional:** repositorio Git (`main`), `.python-version` fijado en **Python 3.12**, `pyproject.toml` (PEP 621, `src/` layout, grupos `api`, `dashboard`, `dev`), `uv.lock`, `.gitignore`, `LICENSE` (MIT) y CLI instalable `rdp`.
- **Fase 1 — Extracción resiliente y capa Bronze:**
  - `src/rd_procurement/config.py`: configuración centralizada con `pydantic-settings` (variables `RDP_*`).
  - `src/rd_procurement/extract/client.py`: `DGCPClient` con `httpx.Timeout(60.0, connect=5.0)`, *throttling* de 0.2 s, reintentos con *exponential backoff* + *jitter* (`tenacity`) solo en errores transitorios (`429`, `5xx`, red) y tolerancia a páginas fallidas.
  - `src/rd_procurement/extract/bronze.py` + `manifest.py`: persistencia inmutable en `.jsonl.gz` particionado por `run_id` + `manifest.json` con latencias, filas y páginas fallidas.
  - Comando `rdp benchmark-api` para medir estabilidad real de la API.
- **Fase 2 — Contratos, Silver, Calidad de Datos y Star Schema:**
  - `src/rd_procurement/contracts/models.py`: contratos Pydantic v2 (`extra="allow"`) por endpoint que detectan *schema drift* (campos nuevos) y envían registros inválidos a `data/quarantine/`.
  - `sql/silver/01_unidades.sql` .. `04_ofertas.sql`: lectura directa de Bronze en DuckDB con `columns` explícitas en `VARCHAR` + `TRY_CAST`, deduplicación por llave natural (`QUALIFY ROW_NUMBER()`), exclusión de PII (`telefono`, `correo`, `direccion`) y banderas de calidad.
  - `src/rd_procurement/transform/quality.py`: separación entre **errores bloqueantes** (PK duplicada/nula, presencia de PII en Gold) y **advertencias** (duración negativa, montos <= 0, fechas de entrega futuras, conflictos `rpe` → `razon_social`, cobertura de cruce).
  - `sql/gold/01_dims.sql` y `02_facts.sql`: modelo estrella (`dim_modalidad`, `dim_umbrales`, `dim_unidad_compra`, `dim_proveedor`, `dim_fecha`, `fct_procesos`, `fct_contratos`, `fct_ofertas`) con `codigo_proceso` como dimensión degenerada y herencia de `divisa` en ofertas.
- **Fase 3 — Semillas legales, Cohorte, Marts, Señales, Verificación y CI:**
  - `seeds/modalidades.csv` y `seeds/umbrales.csv`: mapeo oficial de **Ley 340-06**, **Ley 47-25** y umbrales 2026 de la **Resolución PNP-03-2026** (DGCP), incluyendo el tope de **RD\$ 268,111.37** para Contratación Directa Sujeta al Umbral.
  - `sql/gold/03_cohorte.sql`, `04_marts.sql` y `05_signals.sql`: cohorte evaluable configurable, KPIs institucionales con **HHI**, resumen ejecutivo y las **6 señales de riesgo** (`single_bid`, `award_above_estimate`, `amount_outlier`, `short_window_vs_peers`, `supplier_concentration`, `possible_split`), ejecutados dentro de una **transacción** (`BEGIN ... COMMIT`).
  - `src/rd_procurement/transform/verify.py`: verificación dirigida de `single_bid` contra `/ofertas?proceso=X`.
  - `src/rd_procurement/transform/publish.py`: exportación a Parquet ZSTD en `data/published/`.
  - `rdp demo`: ejecución offline completa en < 5 s sobre fixtures embebidos (`tests/fixtures/demo_data/bronze/`).
  - **Tests + CI:** 11 tests offline (`pytest` + `respx` + DuckDB en memoria) cubriendo cliente, contratos, idempotencia, PII, cada una de las 6 señales (casos positivos y negativos), verificación dirigida y CLI `rdp demo`, más `.github/workflows/ci.yml`.

- **Fase 4 — API REST, Dashboard, Seguridad y Empaquetado:**
  - `src/rd_procurement/security.py`: utilidades centralizadas de seguridad (escape SQL de rutas, validación de `run_id`/endpoints contra *path traversal*, sanitización de URLs `http`/`https` y redacción `[REDACTED]` de PII en cuarentena).
  - `src/rd_procurement/api/main.py` + `schemas.py`: API REST FastAPI de solo lectura (`GET /health`, `/kpis`, `/instituciones`, `/signals`, `/procesos/{codigo}`) con DuckDB `read_only=True`, fallback automático a `data/published/*.parquet`, queries 100% parametrizadas, allow-list para `order_by`, límites de paginación y cabeceras de seguridad HTTP. Comando CLI `rdp serve`.
  - `app/dashboard.py` + `requirements.txt`: Dashboard interactivo en Streamlit + Plotly (tarjetas KPI, bloque fijo de metodología/limitaciones, Top 15 instituciones con HHI, procesos por modalidad/régimen legal y explorador filtrable de señales con enlaces sanitizados).
  - **Tests + CI:** suite ampliada a 19 tests offline (`test_security.py`, `test_api.py`, `test_dashboard.py` sumados a Fases 1–3) y CI actualizado con `uv sync --all-extras`.

---

## 2. Soluciones elegidas vs. descartadas

| Decisión | Solución elegida | Descartada | Por qué |
| :--- | :--- | :--- | :--- |
| **Tamaño de página por defecto** | `limit=250` | `limit=1000` / `500` | En el benchmark real (`15` páginas), `1000` falló en 26.7% de páginas y `500` en 13.3%, frente a **6.7%** con `250`. El patrón de páginas fallidas indicó registros corruptos en el servidor: páginas más pequeñas pierden 4x menos filas. |
| **Lectura JSON en Silver (DuckDB 2.0)** | `read_json(..., columns={...: 'VARCHAR'})` + `TRY_CAST` | `all_varchar=true` / inferencia automática | `read_json` en DuckDB 2.0 no admite `all_varchar` (solo `read_csv`). Declarar columnas explícitas como `VARCHAR` evita fallos por tipos mixtos (`int`/`str`), columnas faltantes o archivos vacíos. |
| **Protección en `amount_outlier`** | `NULLIF(1.4826 * mad, 0)` + `HAVING mad > 0` | Dividir directo por `MAD` | En grupos con precios estandarizados idénticos, `MAD = 0` produciría división por cero; probado explícitamente en `test_signals.py`. |
| **Cohorte en corridas cortas / demo** | `cohort_maturation_days` configurable (`30` prod, `0` demo) | `30 días` fijos en SQL | En pruebas rápidas (`--pages 5` o `demo`), exigir 30 días de maduración dejaría la cohorte en 0 filas. |
| **Entorno Python** | `uv` + Python **3.12** (`.python-version`) | Python 3.14 global sin lockfile | Garantiza paridad entre local, GitHub Actions y Streamlit Cloud, con *wheels* precompilados de DuckDB y PyArrow. |
| **Demo para reclutadores** | `rdp demo` offline sobre fixtures `.jsonl.gz` (~4 KB) | Depender de la API en vivo al clonar | Corre en < 5 segundos sin internet y dispara las 6 señales, evitando fallos si la API gubernamental está lenta o caída. |

---

## 3. Verificación final realizada

- **`pytest -v`:** 11/11 tests pasando en verde (0 warnings, 100% offline).
- **`ruff check .` y `ruff format --check .`:** 0 errores de estilo ni formato.
- **Corrida real en vivo (`rdp run --pages 8 --limit 250 --maturation-days 0 --do-publish`):** 6,773 filas reales procesadas en ~22 s, 0% error HTTP, 0 errores bloqueantes de calidad, 128 señales reales detectadas y 4 archivos Parquet publicados en `data/published/`.
- **Corrida demo offline (`rdp demo`):** < 3 s, 0 errores, 6/6 tipos de señales detectados.
