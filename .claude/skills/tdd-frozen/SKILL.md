---
name: tdd-frozen
description: Úsala al implementar un criterio de aceptación del caso. Escribe primero pruebas de contrato (caja negra), espera aprobación humana, congela con make freeze y luego implementa sin tocarlas.
---
1. Lee el enunciado y los ejemplos del caso. No escribas código de aplicación todavía.
2. Escribe pruebas en tests/contract/ (HTTP o interfaz pública, LLM falso) y casos en
   evals/cases/ (LLM real). Calcula los resultados esperados a mano, no con el código.
3. Muestra al humano la lista de pruebas y espera su aprobación. Luego ejecuta `make freeze`.
4. Implementa hasta que `make check` pase. Itera sobre los errores reales.
5. Si una prueba congelada parece incorrecta, detente y propón el cambio; no la edites.
6. Puedes agregar pruebas de caja blanca en tests/unit/ (incluye propiedades con Hypothesis
   para validadores), sin debilitar el contrato.
