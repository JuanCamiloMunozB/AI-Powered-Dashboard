"""Único punto de contacto con el modelo. Ningún otro módulo importa el SDK.

El chat avanza por pasos: en cada paso el modelo DEBE llamar a una herramienta
(modo ANY, sin llamada automática del SDK) y la app decide qué hacer con ella:
  - run_sql(sql)                               -> la app valida y ejecuta
  - final_answer(answer, refused, suggestion)  -> la app valida con pydantic y responde
El historial usa un formato neutro (Turn) que cada cliente traduce a su API.
"""

import json
import time
from dataclasses import dataclass, field
from typing import Literal, Protocol

from app.config import get_settings

TOOLS_SPEC = [
    {
        "name": "run_sql",
        "description": (
            "Ejecuta UNA consulta SELECT de DuckDB sobre las tablas permitidas y devuelve "
            "columnas y hasta 200 filas. Solo lectura."
        ),
        "parameters": {
            "type": "object",
            "properties": {"sql": {"type": "string", "description": "Una sola sentencia SELECT"}},
            "required": ["sql"],
        },
    },
    {
        "name": "final_answer",
        "description": (
            "Responde al usuario en español. Si la pregunta no se puede responder con estos "
            "datos (por tienda, por estado online/offline o fuera de tema), refused=true y "
            "suggestion con una pregunta alternativa que sí se pueda responder."
        ),
        "parameters": {
            "type": "object",
            "properties": {
                "answer": {"type": "string"},
                "refused": {"type": "boolean"},
                "suggestion": {"type": "string"},
            },
            "required": ["answer", "refused"],
        },
    },
]


@dataclass
class Turn:
    role: Literal["user", "call", "result"]
    text: str = ""  # user
    name: str = ""  # call / result
    args: dict = field(default_factory=dict)  # call
    content: dict = field(default_factory=dict)  # result
    raw: object = None  # call: contenido original del proveedor (p. ej. thought_signature)


@dataclass
class ToolCall:
    name: str
    args: dict
    model: str
    latency_ms: int
    raw: object = None


class LLMUnavailable(RuntimeError):
    """Falla del proveedor. retryable=True: cuota (429), 5xx o red tras el reintento.
    El mensaje es solo el tipo de error, nunca detalles ni claves."""

    def __init__(self, kind: str, retryable: bool = True) -> None:
        super().__init__(kind)
        self.retryable = retryable


class LLMClient(Protocol):
    def step(self, system: str, history: list[Turn], only: list[str] | None = None) -> ToolCall: ...


class FakeLLM:
    """Determinista, sin red. Protocolo de pruebas: si la pregunta empieza con "sql:", propone
    ese SQL en cada intento; tras un resultado correcto responde con la primera celda."""

    PREFIX = "sql:"

    def step(self, system: str, history: list[Turn], only: list[str] | None = None) -> ToolCall:
        # La app añade una nota de filtros tras una línea en blanco; el protocolo usa solo la
        # pregunta original.
        question = next(t.text for t in history if t.role == "user").split("\n\n[")[0]
        last = history[-1]
        if last.role == "result" and "rows" in last.content:
            rows = last.content["rows"]
            first = rows[0][0] if rows and rows[0] else "sin filas"
            return self._call("final_answer", answer=f"Resultado: {first}", refused=False)
        wants_sql = question.lower().startswith(self.PREFIX)
        if wants_sql and (only is None or "run_sql" in only):
            return self._call("run_sql", sql=question[len(self.PREFIX) :].strip())
        if wants_sql:
            return self._call("final_answer", answer="No pude ejecutar la consulta.", refused=False)
        return self._call("final_answer", answer="Respuesta del modelo falso.", refused=False)

    @staticmethod
    def _call(name: str, **args) -> ToolCall:
        return ToolCall(name=name, args=args, model="fake", latency_ms=0)


class GeminiLLM:
    """Cliente real. No interpreta el texto del usuario: lo envía tal cual."""

    RETRY_WAIT_S = 2.0

    def __init__(self, api_key: str, model: str) -> None:
        from google import genai
        from google.genai import types

        self._types = types
        self._client = genai.Client(api_key=api_key)
        self.model = model
        self._tools = [
            types.Tool(
                function_declarations=[
                    types.FunctionDeclaration(
                        name=t["name"],
                        description=t["description"],
                        parameters_json_schema=t["parameters"],
                    )
                    for t in TOOLS_SPEC
                ]
            )
        ]

    def _contents(self, history: list[Turn]):
        T = self._types
        out = []
        for t in history:
            if t.role == "user":
                out.append(T.Content(role="user", parts=[T.Part.from_text(text=t.text)]))
            elif t.role == "call":
                # Se reenvía el contenido original: Gemini 3 exige su thought_signature.
                if t.raw is not None:
                    out.append(t.raw)
                else:
                    part = T.Part.from_function_call(name=t.name, args=t.args)
                    out.append(T.Content(role="model", parts=[part]))
            else:
                # La API solo acepta roles user/model: la respuesta de función va como user.
                part = T.Part.from_function_response(name=t.name, response=t.content)
                out.append(T.Content(role="user", parts=[part]))
        return out

    def step(self, system: str, history: list[Turn], only: list[str] | None = None) -> ToolCall:
        T = self._types
        config = T.GenerateContentConfig(
            system_instruction=system,
            tools=self._tools,
            temperature=0,
            automatic_function_calling=T.AutomaticFunctionCallingConfig(disable=True),
            tool_config=T.ToolConfig(
                function_calling_config=T.FunctionCallingConfig(
                    mode="ANY", allowed_function_names=only
                )
            ),
        )
        contents = self._contents(history)
        for attempt in range(2):  # un reintento ante 429 / 5xx / red
            t0 = time.perf_counter()
            try:
                resp = self._client.models.generate_content(
                    model=self.model, contents=contents, config=config
                )
                break
            except Exception as e:  # noqa: BLE001 - se clasifica sin exponer detalles
                if attempt == 0 and _retryable(e):
                    time.sleep(self.RETRY_WAIT_S)
                    continue
                raise LLMUnavailable(type(e).__name__, retryable=_retryable(e)) from None
        ms = int((time.perf_counter() - t0) * 1000)
        calls = resp.function_calls or []
        if not calls:
            # El modo ANY debería impedirlo; si llega texto libre, no se ejecuta nada.
            return ToolCall(
                "final_answer", {"answer": resp.text or "", "refused": False}, self.model, ms
            )
        c = calls[0]
        args = json.loads(json.dumps(dict(c.args or {})))
        raw = resp.candidates[0].content if resp.candidates else None
        return ToolCall(c.name, args, self.model, ms, raw=raw)


def _retryable(e: Exception) -> bool:
    code = getattr(e, "code", None) or getattr(e, "status_code", None)
    if code in (429, 500, 502, 503, 504):
        return True
    name = type(e).__name__.lower()
    return any(k in name for k in ("timeout", "connect", "network", "transport"))


def get_llm() -> LLMClient:
    s = get_settings()
    if s.llm_provider == "fake":
        return FakeLLM()
    if not s.gemini_api_key:
        raise LLMUnavailable("sin clave", retryable=False)
    return GeminiLLM(s.gemini_api_key, s.gemini_model)
