---
name: eval-run
description: Úsala para medir la calidad de las partes con LLM real. Ejecuta make evals, reporta fallos por caso y nunca ajusta umbrales o casos sin que el humano lo decida.
---
1. Ejecuta `make evals` (usa el modelo real; respeta la cuota del free tier, máximo ~20 casos).
2. Reporta una tabla: caso, esperado, obtenido, pasa/falla. Incluye costo/latencia si están disponibles.
3. No modifiques evals/cases ni los umbrales para que pasen. Si el fallo es del prompt o del
   código, propón el cambio y vuelve a medir.
4. Guarda el resumen numérico en docs/decisiones.md.
