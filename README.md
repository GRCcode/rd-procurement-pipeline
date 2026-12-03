# `rd-procurement-pipeline`

Pipeline de datos **Medallion (`Bronze → Silver → Gold`)**, control de calidad y motor de señales de riesgo (*audit red flags*) sobre las **Compras Públicas de la República Dominicana** usando la API oficial de la [Dirección General de Contrataciones Públicas (DGCP)](https://datosabiertos.dgcp.gob.do/api-dgcp/v1).

> **Stack:** Python 3.12 · DuckDB · Apache Parquet · Pydantic v2 · httpx + tenacity · FastAPI · Streamlit + Plotly · Typer · Pytest + respx · Ruff · GitHub Actions

---

## Ejecutar en 15 segundos (sin internet)

El repositorio incluye un dataset realista embebido en `tests/fixtures/demo_data/bronze/` para que puedas ejecutar el pipeline completo (`Bronze → Pydantic → Silver → Quality → Gold → Signals`) en **menos de 5 segundos** sin depender de la API externa:

```bash
git clone <URL-DEL-REPO>
cd rd-procurement-pipeline

# Opción A — con uv (recomendado, ~10 s)
uv sync --all-extras
uv run rdp demo

# Opción B — con pip estándar (Python 3.11–3.13)
python -m venv .venv && .venv/Scripts/activate   # Linux/macOS: source .venv/bin/activate
pip install -e ".[api,dashboard,dev]"
rdp demo
```

### Levantar la API REST (Swagger) y el Dashboard visual

```bash
# API REST en solo lectura (Swagger interactivo en http://127.0.0.1:8000/docs)
rdp serve

# Dashboard interactivo (lee directamente data/published/*.parquet sin correr extracción)
streamlit run app/dashboard.py
```

Para correr la suite completa de tests (100% offline con mocks HTTP, DuckDB en memoria, FastAPI TestClient y pruebas de seguridad):

```bash
pytest -v
ruff check .
```

### Ejecutar con datos reales en vivo (API DGCP)

```bash
# Extrae 8 páginas reales por endpoint (~6,700 filas), transforma, verifica y publica Parquet (~22 s)
uv run rdp run --pages 8 --limit 250 --maturation-days 0 --do-publish

# Medir estabilidad y tasa de HTTP 500 de la API según tamaño de página
uv run rdp benchmark-api --pages 15
```

---

## Arquitectura

```mermaid
flowchart LR
    API["API DGCP REST"] --> EXT["Extraccion: httpx + tenacity"]
    EXT --> BR["Bronze: JSONL.gz por run_id + manifest.json"]
    BR --> CT["Contratos Pydantic v2: drift y cuarentena"]
    BR --> SV["Silver DuckDB: TRY_CAST, dedup, sin PII"]
    SEED["Seeds CSV: Ley 340-06 / 47-25 y PNP-03-2026"] --> GD
    SV --> GD["Gold DuckDB (transaccional): Star Schema + Marts + Signals"]
    GD --> DQ["Data Quality: errores bloqueantes vs warnings"]
    GD --> VER["Verificacion dirigida: /ofertas?proceso=X"]
    GD --> PUB["Snapshot Parquet ZSTD (data/published/)"]
```

---

## Resultados reales medidos (corrida en vivo, 2026-12-02)

En una corrida real de 22 segundos (`rdp run --pages 8 --limit 250 --maturation-days 0 --do-publish`):

- **Datos extraídos:** 774 unidades de compra, 2,000 procesos, 2,000 contratos y 1,999 ofertas (**0% error** con `limit=250`).
- **Métricas Gold:** 1,843 contratos vigentes en DOP por **RD\$ 893,614,445.00** (+ 4 contratos en USD separados explícitamente), 435 instituciones activas y 1,931 proveedores únicos.
- **Calidad de datos:** 0 errores bloqueantes (llaves únicas, cero columnas PII en Gold), 2 advertencias reales detectadas (duraciones negativas y fechas de entrega futuras).
- **Señales de riesgo detectadas (128):** 79 desviaciones sobre monto estimado, 33 plazos atípicamente cortos vs. su modalidad, 12 concentraciones de proveedor y **4 posibles fraccionamientos** en mínima cuantía (> RD\$ 268,111.37 en 30 días).

### Benchmark empírico de la API DGCP (`rdp benchmark-api --pages 15`)

| Tamaño de página (`limit`) | Páginas OK | Fallos `HTTP 500` | Tasa de error | Filas obtenidas | Tiempo |
| :---: | :---: | :---: | :---: | :---: | :---: |
| **`250` *(default)*** | 14 / 15 | 1 | **6.7%** | 3,500 | 1.82 s |
| `500` | 13 / 15 | 2 | 13.3% | 6,500 | 2.17 s |
| `1000` | 11 / 15 | 4 | 26.7% | 11,000 | 2.55 s |

El patrón de páginas fallidas (página 12 en `limit=250`, página 6 en `500`, página 3 en `1000` — todas cubren las filas ~2,750–3,000) apunta a registros corruptos en el servidor de origen. Por eso el cliente tolera fallos por página, los registra en `manifest.json` sin abortar la corrida y usa `limit=250` por defecto.

---

## Señales de riesgo (`gold_signals`)

> **Nota metodológica:** Estas señales **no acusan corrupción**; priorizan revisión técnica (*audit red flags*), siguiendo el enfoque de Open Contracting Partnership.

| Señal | Ámbito | Criterio |
| :--- | :--- | :--- |
| **`single_bid`** | Cohorte evaluable · modalidades competitivas · contrato vigente | 1 único oferente presentado, seguido de **verificación dirigida** vía `/ofertas?proceso=X`. |
| **`award_above_estimate`** | Contratos vigentes DOP agregados por proceso | `SUM(valor_contratado) > monto_estimado × 1.15`. |
| **`amount_outlier`** | Contratos vigentes DOP por `(objeto_proceso, grupo)` | Z-score robusto (`mediana / MAD`) sobre `ln(valor_contratado)` > `3.5` (requiere `n ≥ 30` y `MAD > 0`). |
| **`short_window_vs_peers`** | Modalidades competitivas (`n ≥ 30`) | `horas_recepcion` < percentil 5 de **su propia modalidad** (excluye duraciones negativas). |
| **`supplier_concentration`** | Instituciones con `≥ 10` contratos vigentes DOP | Un proveedor concentra `> 40%` del monto total (HHI publicado como contexto). |
| **`possible_split`** | Modalidades de mínima cuantía (Ley 340-06 y 47-25) | `≥ 3` contratos al mismo proveedor, institución y objeto en 30 días cuya suma supera el umbral legal de `seeds/umbrales.csv` (Resolución PNP-03-2026: RD\$ 268,111.37). |

---

## Comandos disponibles (`rdp`)

| Comando | Descripción |
| :--- | :--- |
| `rdp demo` | Corre todo el pipeline offline sobre fixtures embebidos (< 5 s). |
| `rdp extract --pages 10 --limit 250` | Extrae páginas reales a `data/bronze/` (`.jsonl.gz` + `manifest.json`). |
| `rdp transform --maturation-days 30` | Ejecuta contratos Pydantic, Silver, Gold (transaccional) y checks de calidad. |
| `rdp verify --max-candidates 30` | Confirma o descarta señales `single_bid` consultando `/ofertas?proceso=X`. |
| `rdp publish` | Exporta los marts y señales Gold a Parquet ZSTD en `data/published/`. |
| `rdp serve` | Inicia la API REST FastAPI (solo lectura) con Swagger en `/docs`. |
| `rdp run` | Ejecuta el flujo completo (`extract → transform → verify → publish`). |
| `rdp benchmark-api` | Mide latencia y tasa de error HTTP 500 por tamaño de página. |

---

## Seguridad y buenas prácticas implementadas

- **Sin inyección SQL:** todas las consultas en FastAPI usan parámetros `?` y allow-list estricta (`Literal`) para `order_by`; las rutas en DuckDB se escapan explícitamente.
- **Solo lectura en consumo:** FastAPI abre DuckDB con `read_only=True` (con fallback a `data/published/*.parquet`) y escucha en `127.0.0.1` por defecto.
- **Privacidad (PII):** columnas de contacto personal (`telefono`, `correo`, `direccion`) excluidas en Silver, redactadas como `[REDACTED]` en cuarentena y verificadas con un check bloqueante en Gold.
- **Sanitización de URLs y cabeceras HTTP:** solo se permiten URLs `http`/`https` (bloquea `javascript:`/`data:`), HTTPS obligatorio en `api_base_url`, y cabeceras `X-Content-Type-Options`, `X-Frame-Options` y `Referrer-Policy`.

---

## Estructura del proyecto

```text
├── .github/workflows/ci.yml        # CI: Ruff (lint + format) y Pytest en Python 3.12
├── seeds/                          # Tablas legales editables (Ley 340-06/47-25 y PNP-03-2026)
├── sql/
│   ├── silver/                     # 01_unidades .. 04_ofertas (TRY_CAST, dedup, sin PII)
│   └── gold/                       # 01_dims .. 05_signals (Star Schema, cohorte, marts, señales)
├── src/rd_procurement/
│   ├── config.py                   # pydantic-settings (sobrescribible vía RDP_*)
│   ├── extract/                    # client.py (httpx+tenacity), bronze.py, manifest.py
│   ├── contracts/                  # models.py (Pydantic v2: drift + cuarentena)
│   ├── transform/                  # warehouse.py, quality.py, verify.py, publish.py
│   └── cli.py                      # CLI Typer (rdp)
├── tests/                          # 11 tests offline (respx + DuckDB en memoria) + demo_data
├── roadmap.md                      # Arquitectura y decisiones técnicas completas
└── IMPLEMENTATION_SUMMARY.md       # Resumen de implementación y decisiones tomadas
```

---

## Licencias y atribución

- **Código fuente:** Licencia [MIT](LICENSE).
- **Datos públicos:** Dirección General de Contrataciones Públicas (DGCP) de la República Dominicana, distribuidos bajo licencia **Apache 2.0** (`https://datosabiertos.dgcp.gob.do/api-dgcp/v1`). Las columnas de contacto personal (PII) se excluyen desde la capa Silver y un check bloqueante impide su presencia en Gold.
