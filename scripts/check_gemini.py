"""Prueba la clave: lista modelos visibles y hace una llamada real."""

from google import genai

from app.config import get_settings
from app.llm import Turn, get_llm

s = get_settings()
if not s.gemini_api_key:
    raise SystemExit("Falta GEMINI_API_KEY en .env")

client = genai.Client(api_key=s.gemini_api_key)
names = sorted(m.name for m in client.models.list())
print("Modelos con 'flash' visibles para tu clave:")
for n in names:
    if "flash" in n:
        print("  ", n)

print(f"\nProbando {s.gemini_model} ...")
call = get_llm().step(
    "Responde con final_answer.",
    [Turn(role="user", text="Responde solo: OK")],
    only=["final_answer"],
)
print("Herramienta:", call.name, call.args, f"({call.latency_ms} ms)")
