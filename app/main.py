from datetime import datetime
from pathlib import Path
from typing import Literal

from fastapi import FastAPI, HTTPException, Query
from fastapi.staticfiles import StaticFiles

from app import chat, metrics
from app.config import get_settings
from app.data import get_db
from app.llm import LLMUnavailable, get_llm

app = FastAPI(title="Rappi · visible_stores")

Start = Query(None, description="Inicio inclusivo, ISO, hora de Colombia (UTC-5)")
End = Query(None, description="Fin inclusivo, ISO, hora de Colombia (UTC-5)")


def _range(start: datetime | None, end: datetime | None) -> metrics.Range:
    if start and end and start > end:
        raise HTTPException(status_code=422, detail="start debe ser anterior o igual a end")
    try:
        return metrics.resolve_range(get_db(), start, end)
    except metrics.EmptyRange as e:
        raise HTTPException(status_code=404, detail="Sin datos en el rango pedido") from e


@app.get("/api/health")
def health():
    s = get_settings()
    return {"status": "ok", "provider": s.llm_provider}


@app.get("/api/kpis")
def kpis(start: datetime | None = Start, end: datetime | None = End):
    return metrics.kpis(get_db(), _range(start, end))


@app.get("/api/series")
def series(
    grain: Literal["10s", "1min", "1h", "1d"] = "1h",
    start: datetime | None = Start,
    end: datetime | None = End,
):
    try:
        return metrics.series(get_db(), _range(start, end), grain)
    except metrics.TooManyPoints as e:
        raise HTTPException(status_code=422, detail=str(e)) from e


@app.get("/api/table")
def table(
    by: Literal["day", "hour"] = "day",
    start: datetime | None = Start,
    end: datetime | None = End,
):
    return metrics.table(get_db(), _range(start, end), by)


@app.get("/api/heatmap")
def heatmap(start: datetime | None = Start, end: datetime | None = End):
    return metrics.heatmap(get_db(), _range(start, end))


@app.get("/api/incidents")
def incidents(start: datetime | None = Start, end: datetime | None = End):
    return metrics.incidents(get_db(), _range(start, end))


@app.get("/api/quality")
def quality():
    return metrics.quality(get_db())


@app.post("/api/chat", response_model=chat.ChatOut)
def chat_endpoint(body: chat.ChatIn):
    try:
        llm = get_llm()
    except LLMUnavailable as e:
        msg = chat.UNAVAILABLE_ANSWER if e.retryable else chat.ERROR_ANSWER
        return chat.ChatOut(answer=msg, ok=False, used_filters=body.filters is not None)
    return chat.answer(body, get_db(), llm)


# Debe ir al final: el montaje en "/" captura todo lo que no sea una ruta definida arriba.
_public = Path(__file__).resolve().parent.parent / "public"
if _public.is_dir():
    app.mount("/", StaticFiles(directory=_public, html=True), name="public")
