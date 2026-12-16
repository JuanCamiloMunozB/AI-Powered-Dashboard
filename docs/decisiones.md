# Decisiones (una línea por decisión: qué, por qué, qué se descartó)

## Datos
- 2026-12-16 · Datos reales = una serie agregada (synthetic_monitoring_visible_stores, 1 muestra/10 s, 201 exports de ~1 h), no eventos por tienda: el dashboard muestra la serie y el chat rechaza preguntas por tienda/estado. Descartado: inventar eventos por tienda.
- 2026-12-16 · Incógnita declarada: no sabemos qué cuenta exactamente visible_stores; rango 0 a 6,198,472, cae a ~0 cada noche (~23:05) y sube durante el día. Se etiqueta literalmente.
- 2026-12-16 · Consolidación reproducible (scripts/build_dataset.py) → data/visible_stores.csv (67,141 filas) + meta.json; 4 archivos duplicados exactos, solapes de 20 s sin conflictos; originales en .gitignore. Descartado: leer los 201 CSV en cada arranque.
- 2026-12-16 · Hora de Colombia (UTC-5) sin conversión; huecos (>10 s) como cortes, sin interpolar; cobertura = observadas/esperadas (74.96 %, 17 huecos, ~62 h sin dato).
- 2026-12-16 · Contrato: valores esperados de un oráculo independiente (stdlib) congelados en expected.json para que corra en CI sin los originales. Límite: si se vuelve a correr el oráculo con data/visible_stores.csv presente, su glob lo leería; hay que correrlo sobre un directorio solo con originales.

## Fase 3 · capa de datos y métricas
- 2026-12-16 · DuckDB en memoria (+1 dependencia) porque el chat necesita SQL analítico; se carga, luego se desactiva acceso externo y autocarga de extensiones y se bloquea la configuración. Descartado: pandas (sin SQL para el chat) y sqlite3 (sin median ni ventanas cómodas; queda como fallback).
- 2026-12-16 · Incidentes = caída ≥ 20 % frente a la mediana de los 30 min previos (contiguos), sostenida ≥ 60 s, base ≥ 10,000, base congelada; nunca cruzan un hueco. Resultado: 13 (10 son la caída nocturna ~23:05, 3 diurnos recuperados). Los parámetros son estables: con 15–30 % y 60 s–3 min sigue saliendo lo mismo.
- 2026-12-16 · Incidentes con kind: 'nocturna' si empieza entre 22:00 y 06:00 o termina en el hueco de madrugada (datos reanudan antes de 07:00); si no, 'diurna'. Resultado: 10 nocturnas (patrón diario) y 3 diurnas. La UI muestra por defecto solo las diurnas. El chat consulta la tabla visible_stores_incidents.

## Fase 4 · chat
- 2026-12-16 · Bucle manual de function calling (modo ANY, llamada automática del SDK desactivada) con dos herramientas: run_sql y final_answer. Así cada SQL pasa por el validador y queda en la traza; final_answer se valida con pydantic. Descartado: llamada automática del SDK (ejecuta la función sin pasar por nuestra traza ni nuestro control de intentos) y frameworks de agentes (hay una sola herramienta de datos).
- 2026-12-16 · Validador SQL en capas: sin comentarios, una sentencia (parser de DuckDB), tipo SELECT, lista blanca de funciones, sin lectura de archivos, lista blanca de tablas tras FROM/JOIN, y LIMIT 200 envolviendo la consulta; además la conexión no tiene acceso externo y la configuración está bloqueada, y hay un tiempo máximo de 5 s. Hallazgo: get_table_names de DuckDB no ve information_schema/sqlite_master y llega a ejecutar read_csv, por eso la lista blanca va antes.
- 2026-12-16 · Rechazo por tienda/estado con un filtro determinista (regex) antes del modelo: no gasta cuota y no depende del modelo. "Tiendas visibles" no se rechaza. Fuera de tema lo decide el modelo con refused=true.
- 2026-12-16 · La traza devuelta no repite SQL rechazado (podría contener texto sensible como getenv('GEMINI_API_KEY')); solo motivo y longitud.
- 2026-12-16 · 429/red: un reintento con 2 s de espera dentro del cliente; después, mensaje amable con ok=false. El prefijo "sql:" existe solo en FakeLLM (prueba unitaria lo verifica).
- 2026-12-16 · Evals reales (gemini-3.5-flash-lite, 1 corrida completa): 16/16. Latencia 0.8–28 s; 2 casos necesitaron 1 reintento por 429; 1 caso tuvo 1 SQL rechazado y se recuperó. Salvedades: cobertura_total pasó con 75.02 % (promedió coberturas diarias; lo correcto es 74.96 %, dentro de la tolerancia de 0.5) y los 4 casos imposibles los resuelve el filtro determinista, no el modelo. Antes hubo 2 corridas abortadas: una excedió el tiempo (salida en búfer) y otra destapó un bug (rol 'tool' no soportado y falta de thought_signature), corregido.
- 2026-12-16 · Cobertura: definición explícita en la ficha de datos (presentes/esperadas en todo el rango, no promedio de diarias) y vista visible_stores_coverage igual a /api/quality. Re-medido solo cobertura_total: 74.96 % (antes 75.02 % con el método incorrecto).
- 2026-12-16 · Caché en memoria (LRU 128) de respuestas correctas del chat, clave = pregunta normalizada + filtros; la traza marca cache_hit. No se cachean rechazos ni errores. Límite: se pierde en cada arranque en frío de Vercel.

## Fase 5 · interfaz
- 2026-12-16 · HTML estático único (Tailwind + ECharts por CDN, JS sin build): KPIs, serie con granularidad automática (≤ 3,000 puntos; el servidor limita a 20,000) y huecos como cortes ('-' en ECharts), bandas de incidentes (diurnos por defecto, interruptor para nocturnos), calidad de datos, mapa de calor y resumen diario, chat con sugerencias, spinner, SQL/tabla colapsables, rechazo con sugerencia clicable y mensaje amable ante cuota. Descartado: React/Vite (paso de build y más superficie para 2 h).
- 2026-12-16 · Verificación con Playwright (CLI + script, Chromium headless descargado en la caché del usuario porque el MCP buscaba Chrome en /opt): capturas escritorio 1440 y móvil 390, interruptor (13 ↔ 3 filas), chat real y rechazo, sin errores de consola.

## Fase 6 · despliegue
- 2026-12-16 · Vercel (FastAPI + DuckDB funcionan sin el fallback a sqlite3). El bundle lleva solo data/visible_stores.csv y meta.json; originales, zip, PDF, scripts, tests y evals excluidos por .vercelignore. Producción: https://rappi-case.vercel.app. Verificado: /api/health, kpis, quality, incidents, series con datos reales; /api/llm/ping eliminado (404); chat real correcto (pico 6,198,472 el 2026-02-06 16:01:10) y rechazo por tienda. Un primer intento devolvió "no disponible" por 429 (cuota tras las evals): el mensaje amable funcionó y al reintentar respondió bien.
- 2026-12-16 · Límite conocido: la caché del chat y los incidentes se recalculan en cada arranque en frío; la cuota gratuita de Gemini es el cuello de botella del chat.

## Fase 7 · cierre
- 2026-12-16 · Preguntas sugeridas verificadas una por una contra Gemini real y contra valores calculados con stdlib (pico, día de mayor promedio, incidentes diurnos, cobertura 74.96 %, hora del día 17:00). Se quitó la sugerencia "¿Qué tienda estuvo más tiempo offline?" porque no se puede responder con estos datos. Se agregaron "Limpiar chat" y "Limpiar filtros".
- 2026-12-16 · CD con GitHub Actions (check → vercel deploy --prod → prueba de humo); CI queda para PR y ramas. Descartado: integración Git de Vercel (desplegaría sin pasar por make check). .gitignore endurecido: .env.* (había un .env.local con secretos sin ignorar) y el PDF del enunciado.
