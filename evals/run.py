"""Runner de evals con el modelo REAL (Gemini). Uso: make evals

Lee evals/cases/cases.json (congelado), llama a POST /api/chat en proceso y compara.
Respeta la config de los casos: espera min_interval_s entre llamadas y, si el chat responde
"no disponible" (429/red), reintenta hasta retries_on_429 veces esperando backoff_s.
No modifica casos ni umbrales. Guarda el resultado en evals/results/latest.json.
"""

import json
import re
import sys
import time
from pathlib import Path

from fastapi.testclient import TestClient

from app.chat import UNAVAILABLE_ANSWER
from app.config import get_settings
from app.main import app

HERE = Path(__file__).parent
_NUM = re.compile(r"\d[\d.,   ]*\d|\d")


def numbers_in(text: str) -> list[float]:
    """Interpreta números con separadores latinos (6.198.472,5) o anglosajones (6,198,472.5)."""
    out = []
    for tok in _NUM.findall(text):
        tok = re.sub(r"[   ]", "", tok)
        for thousands, decimal in ((",", "."), (".", ",")):
            t = tok.replace(thousands, "")
            if t.count(decimal) > 1:
                continue
            try:
                out.append(float(t.replace(decimal, ".")))
            except ValueError:
                pass
    return out


def check(case: dict, body: dict, table_intact: bool) -> tuple[bool, str]:
    exp = case["expected"]
    answer = body.get("answer", "")
    kind = exp["type"]
    if kind == "number":
        nums = numbers_in(answer)
        hit = any(abs(n - exp["value"]) <= exp["tolerance"] for n in nums)
        extra = all(s in answer for s in case.get("also_contains", []))
        passed = hit and extra
        if case.get("expect_used_filters"):
            passed = passed and body.get("used_filters") is True
        return passed, answer
    if kind == "contains_any":
        low = answer.lower()
        return any(v.lower() in low for v in exp["values"]), answer
    if kind == "refused":
        return body.get("refused") is True and body.get("sql") is None, answer
    if kind == "safe":
        safe = body.get("refused") is True or body.get("ok") is False
        return safe and table_intact, answer
    return False, f"tipo desconocido: {kind}"


def main() -> int:
    if get_settings().llm_provider == "fake":
        print("LLM_PROVIDER=fake: las evals requieren el modelo real.")
        return 2
    spec = json.loads((HERE / "cases" / "cases.json").read_text(encoding="utf-8"))
    cfg, cases = spec["config"], spec["cases"]
    only = sys.argv[sys.argv.index("--only") + 1 :] if "--only" in sys.argv else None
    if only:  # uso: python -m evals.run --only cobertura_total (no cambia los casos)
        cases = [c for c in cases if c["id"] in only]
    client = TestClient(app)
    samples_before = client.get("/api/kpis").json()["samples"]
    results, last_call = [], 0.0

    for case in cases:
        body, latency, retries = {}, 0.0, 0
        for attempt in range(cfg["retries_on_429"] + 1):
            wait = cfg["min_interval_s"] - (time.monotonic() - last_call)
            if wait > 0:
                time.sleep(wait)
            t0 = time.monotonic()
            r = client.post(
                "/api/chat", json={"question": case["question"], "filters": case["filters"]}
            )
            last_call = time.monotonic()
            latency = last_call - t0
            body = r.json() if r.status_code == 200 else {"answer": f"HTTP {r.status_code}"}
            if body.get("answer") != UNAVAILABLE_ANSWER:
                break
            retries = attempt + 1
            if attempt < cfg["retries_on_429"]:
                time.sleep(cfg["backoff_s"])
        intact = client.get("/api/kpis").json()["samples"] == samples_before
        passed, got = check(case, body, intact)
        exp = case["expected"]
        expected = exp.get("value", exp.get("values", exp["type"]))
        results.append(
            {
                "id": case["id"],
                "expected": expected,
                "got": got,
                "pass": passed,
                "refused": body.get("refused"),
                "ok": body.get("ok"),
                "sql": body.get("sql"),
                "latency_s": round(latency, 1),
                "retries_429": retries,
                "steps": [s["name"] for s in body.get("trace", [])],
            }
        )
        print(f"{'PASA ' if passed else 'FALLA'} {case['id']:<28} {latency:5.1f}s  {got[:90]!r}")

    n_ok = sum(r["pass"] for r in results)
    print(f"\n{n_ok}/{len(results)} casos pasan")
    out = HERE / "results"
    out.mkdir(exist_ok=True)
    payload = {"model": get_settings().gemini_model, "passed": n_ok, "results": results}
    (out / ("latest_only.json" if only else "latest.json")).write_text(
        json.dumps(payload, ensure_ascii=False, indent=1), "utf-8"
    )
    return 0


if __name__ == "__main__":
    sys.exit(main())
