# AI-Powered Dashboard · `visible_stores`

Dashboard de disponibilidad con un chatbot que responde preguntas sobre los datos con
text-to-SQL validado. Prueba técnica Rappi (AI Interns, 2 h).

**Producción:** https://rappi-case.vercel.app

## Qué hay en los datos (y qué no)

El caso describe eventos online/offline por tienda, pero el CSV entregado es otra cosa, y así
se declara:

- **Una sola serie temporal agregada:** `synthetic_monitoring_visible_stores` (en la app,
  `visible_stores`), con una muestra cada 10 s, en hora de Colombia (UTC-5).
- **201 exports de ~1 h en formato ancho:** se consolidan en 67,141 muestras, del 2026-02-01
  06:11:20 al 2026-02-11 15:00:00. Hay 4 archivos duplicados exactos y solapes de 20 s sin
  conflictos.
- **Sin identificador de tienda ni estado:** no se calcula nada por tienda, y el chat rechaza
  esas preguntas con una alternativa.
- **Incógnita:** qué cuenta exactamente el valor. Va de 0 a 6,198,472 con un patrón diario:
  sube durante el día y cae casi a 0 hacia las 23:05.
- **Cobertura del 74.96 %:** hay 17 huecos (~62 h sin dato), casi todos de madrugada.

## Funcionalidades

- **KPIs:** valor actual, pico y mínimo (con su hora), promedio, mediana y cobertura.
- **Serie temporal:** granularidad automática (10 s / 1 min / 1 h / 1 día) según el rango; los
  huecos se dibujan como cortes, sin interpolar.
- **Incidentes:** caída ≥ 20 % frente a la mediana de los 30 min previos, sostenida ≥ 60 s.
  Se clasifican en `diurna` (anómala) o `nocturna` (patrón diario); por defecto se muestran
  solo los diurnos, y aparecen como bandas en el gráfico.
- **Calidad de datos:** cobertura, huecos, duplicados y rango de valores.
- **Mapa de calor** de hora por fecha y **resumen por día**.
- **Chat:** Gemini propone SQL, la app lo valida y lo ejecuta, y la respuesta muestra el texto,
  el SQL y la tabla. Usa los filtros activos, rechaza lo que los datos no permiten responder e
  incluye preguntas sugeridas verificadas y botones para limpiar el chat y los filtros.

## Arquitectura

```mermaid
flowchart TD
    raw["data/AVAILABILITY-data*.csv<br/>201 exports, no versionados"]
    build["scripts/build_dataset.py<br/>consolida, deduplica y falla si hay conflictos"]
    derived[("data/visible_stores.csv<br/>+ visible_stores_meta.json<br/>versionados, van en el bundle")]
    db["app/data.py<br/>DuckDB en memoria<br/>sin acceso externo, configuración bloqueada"]
    metrics["app/metrics.py<br/>ÚNICA fuente de definiciones:<br/>KPIs, serie, incidentes, calidad,<br/>vistas SQL y ficha de datos"]
    api["app/main.py · FastAPI<br/>/api/kpis · series · table<br/>heatmap · incidents · quality"]
    chat["app/chat.py · POST /api/chat<br/>caché + traza por paso"]
    scope{"¿Pregunta por<br/>tienda o estado?"}
    refused["refused = true<br/>+ pregunta sugerida"]
    loop["Bucle de function calling<br/>máx. 3 SQL<br/>run_sql | final_answer"]
    llm["app/llm.py<br/>único módulo con google-genai<br/>(+ cliente falso para pruebas)"]
    gemini(["Gemini<br/>solo esquema, agregados<br/>y ≤ 50 filas"])
    guard["app/sql_guard.py<br/>validador en capas<br/>LIMIT 200 · timeout 5 s"]
    ui["public/index.html<br/>Tailwind + ECharts por CDN<br/>JS sin paso de build"]

    raw --> build --> derived --> db --> metrics
    metrics --> api
    metrics --> chat
    chat --> scope
    scope -- sí --> refused
    scope -- no --> loop
    loop <--> llm <--> gemini
    loop -- SQL propuesto --> guard -- SQL validado --> db
    ui -- fetch --> api
    ui -- fetch --> chat
```

**Seguridad del chat:**
- Solo se ejecuta una sentencia `SELECT`/`WITH … SELECT`.
- Hay listas blancas de funciones y de tablas.
- Se rechazan comentarios, lectura de archivos, `ATTACH`, `COPY`, `PRAGMA`, `INSTALL`, `LOAD`
  y `SET`.
- La conexión no tiene acceso externo.
- Al modelo solo le llegan el esquema, los agregados, la pregunta y como mucho 50 filas de
  resultado; nunca el CSV.

## Cómo ejecutar

Requisitos: [uv](https://docs.astral.sh/uv/) y Python 3.13.

```bash
uv sync
cp .env.example .env          # agrega GEMINI_API_KEY (y opcional GEMINI_MODEL)
make dev                      # http://localhost:8000
```

| Comando | Qué hace |
|---|---|
| `make check` | lint (ruff) + pruebas (contrato congelado + unitarias), con el LLM falso |
| `make evals` | 16 preguntas con Gemini real; los resultados van a `evals/results/` |
| `uv run python -m scripts.build_dataset` | regenera el CSV derivado desde los originales en `data/` |
| `make freeze` / `make verify-frozen` | congela o verifica el hash del contrato |

## Pruebas y evals

- **Contrato** (`tests/contract/`, congelado con hash):
  - pruebas de caja negra por HTTP;
  - los valores esperados los calcula un **oráculo independiente** (`_oracle.py`, solo
    biblioteca estándar) sobre los 201 originales y quedan en `expected.json`, así corren en CI
    sin los originales;
  - cubren el dataset, los KPIs, la serie, la tabla, el mapa de calor, los incidentes (con
    invariantes), la calidad de datos, 21 consultas SQL peligrosas, los rechazos y la
    validación de entrada.
- **Unitarias** (`tests/unit/`): incluyen propiedades con Hypothesis para el validador SQL.
- **Evals** (`evals/cases/`, congeladas): 16 casos. Resultado con `gemini-3.5-flash-lite`:
  **16/16**. Hay dos salvedades en `docs/decisiones.md`.

## Despliegue (CI/CD)

- **CI** (`.github/workflows/ci.yml`): `make check` en pull requests y en ramas que no son
  `main`.
- **CD** (`.github/workflows/cd.yml`): en cada push a `main` corre `make check`; si pasa,
  ejecuta `vercel deploy --prod` y una prueba de humo contra producción. Necesita los secretos
  `VERCEL_TOKEN`, `VERCEL_ORG_ID` y `VERCEL_PROJECT_ID`. La clave de Gemini vive solo en las
  variables de entorno de Vercel.

## Decisiones principales

Están completas en [`docs/decisiones.md`](docs/decisiones.md).

- **DuckDB y no pandas ni sqlite3:** el chat necesita SQL analítico (mediana, ventanas). sqlite3
  queda como fallback documentado.
- **Bucle manual de function calling, no la llamada automática del SDK ni un framework de
  agentes:** cada SQL pasa por el validador y queda en la traza, y solo hay una herramienta de
  datos.
- **Rechazo por tienda/estado con reglas deterministas:** no gasta cuota ni depende del modelo.
- **HTML estático, no React/Vite:** no hay paso de build y es menos superficie para 2 h.

## Herramientas de AI usadas

- **Claude Code** (agente de desarrollo):
  - perfiló los datos y planificó por fases con aprobación humana en cada una;
  - escribió primero el contrato y los evals (TDD con contrato congelado por un hook);
  - implementó, verificó con Playwright y desplegó.
  - Skills propias: `tdd-frozen`, `explain-back` y `eval-run`.
  - MCP: Context7 (documentación actual de DuckDB, google-genai y ECharts) y Playwright.
- **Gemini** (`gemini-3.5-flash-lite`, free tier) en runtime para el chat, con function calling.

## Límites y trabajo futuro

- **Límites:**
  - No se sabe qué cuenta `visible_stores`.
  - No hay datos por tienda.
  - La cuota gratuita de Gemini limita el chat: ante un 429 hay un reintento y luego un
    mensaje amable.
  - La caché y los incidentes se recalculan en cada arranque en frío.
  - Los umbrales de incidentes son heurísticos, aunque estables entre 15 % y 30 % y entre
    60 s y 3 min.
- **Trabajo futuro:**
  - Obtener los eventos reales por tienda para medir disponibilidad (% online, MTTR).
  - Ingesta incremental en Parquet.
  - Alertas sobre incidentes diurnos.
  - Evals en CI con presupuesto de cuota.
  - Caché persistente.
