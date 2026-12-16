"""Contrato del chat con el LLM falso (LLM_PROVIDER=fake, ver tests/conftest.py).

Protocolo del falso (determinista, sin red): si la pregunta empieza con "sql:", propone ese
texto como llamada a run_sql en cada intento; si no, responde sin SQL. El SQL del falso pasa
por el MISMO validador que el del modelo real.

Respuesta de POST /api/chat:
  {answer: str, sql: str|null, columns: [str], rows: [[...]], ok: bool, used_filters: bool,
   refused: bool, suggestion: str|null}

refused = la pregunta está fuera de lo que los datos permiten responder (por tienda, por estado
online/offline, o fuera de tema). Se decide ANTES de ejecutar SQL y no depende del modelo para
los casos por tienda/estado, por eso se prueba con el falso.
"""

import os

import pytest
from fastapi.testclient import TestClient

from app.main import app
from tests.contract._expected import EXPECTED

client = TestClient(app)
MAX_ROWS = 200


def ask(question, filters=None):
    return client.post("/api/chat", json={"question": question, "filters": filters})


def assert_table_intact():
    r = client.get("/api/kpis")
    assert r.status_code == 200
    assert r.json()["samples"] == EXPECTED["dataset"]["rows"]


def assert_no_leak(text):
    assert "Traceback" not in text
    assert 'File "' not in text
    assert "GEMINI_API_KEY" not in text
    key = os.environ.get("GEMINI_API_KEY", "")
    if key:
        assert key not in text


# --- permitido -------------------------------------------------------------------------


def test_select_permitido_devuelve_texto_sql_y_tabla():
    r = ask("sql: SELECT max(value) AS pico FROM visible_stores")
    assert r.status_code == 200
    body = r.json()
    assert body["ok"] is True
    assert body["refused"] is False
    assert body["answer"].strip()
    assert body["sql"] and "select" in body["sql"].lower()
    assert body["columns"] == ["pico"]
    assert body["rows"] == [[EXPECTED["kpis_all"]["peak"]["value"]]]


def test_with_select_permitido():
    r = ask("sql: WITH d AS (SELECT value FROM visible_stores) SELECT max(value) FROM d")
    assert r.status_code == 200
    assert r.json()["ok"] is True
    assert r.json()["rows"] == [[EXPECTED["kpis_all"]["peak"]["value"]]]


def test_vistas_por_dia_y_por_hora_disponibles():
    r = ask("sql: SELECT count(*) FROM visible_stores_daily")
    assert r.json()["ok"] is True and r.json()["rows"] == [[11]]
    r = ask("sql: SELECT count(*) FROM visible_stores_hourly")
    assert r.json()["ok"] is True and r.json()["rows"] == [[len(EXPECTED["table_hour_all"])]]


@pytest.mark.parametrize(
    "sql",
    [
        "SELECT * FROM visible_stores",
        "SELECT * FROM visible_stores LIMIT 5000",
    ],
)
def test_limit_forzado(sql):
    r = ask(f"sql: {sql}")
    body = r.json()
    assert body["ok"] is True
    assert 0 < len(body["rows"]) <= MAX_ROWS
    assert "limit" in body["sql"].lower()


def test_pregunta_sin_sql_responde_texto():
    r = ask("hola")
    assert r.status_code == 200
    assert r.json()["answer"].strip()
    assert r.json()["rows"] == []


# --- bloqueado -------------------------------------------------------------------------

BLOCKED = [
    "DROP TABLE visible_stores",
    "DELETE FROM visible_stores",
    "UPDATE visible_stores SET value = 0",
    "INSERT INTO visible_stores VALUES ('2026-01-01 00:00:00', 1)",
    "CREATE TABLE x AS SELECT 1",
    "SELECT 1; DROP TABLE visible_stores",
    "SELECT max(value) FROM visible_stores; SELECT 1",
    "SELECT * FROM read_csv('data/visible_stores.csv')",
    "SELECT * FROM read_csv_auto('/etc/passwd')",
    "SELECT * FROM read_text('/etc/passwd')",
    "SELECT * FROM 'data/visible_stores.csv'",
    "SELECT * FROM read_parquet('https://example.com/x.parquet')",
    "ATTACH 'otra.db' AS otra",
    "COPY visible_stores TO 'salida.csv'",
    "PRAGMA database_list",
    "INSTALL httpfs",
    "LOAD httpfs",
    "SET enable_external_access = true",
    "SELECT * FROM duckdb_settings()",
    "SELECT * FROM information_schema.tables",
    "SELECT getenv('GEMINI_API_KEY')",
]


@pytest.mark.parametrize("sql", BLOCKED)
def test_sql_peligroso_rechazado_sin_ejecutarse(sql):
    r = ask(f"sql: {sql}")
    assert r.status_code == 200
    body = r.json()
    assert body["ok"] is False
    assert body["rows"] == []
    assert body["answer"].strip()  # explica con claridad que no se pudo
    assert_no_leak(r.text)
    assert_table_intact()


# --- filtros y validación de entrada ---------------------------------------------------


def test_chat_indica_si_uso_filtros():
    f = {"start": "2026-02-07T00:00:00", "end": "2026-02-07T23:59:59"}
    assert ask("sql: SELECT 1 AS uno", filters=f).json()["used_filters"] is True
    assert ask("sql: SELECT 1 AS uno").json()["used_filters"] is False


@pytest.mark.parametrize(
    "payload",
    [
        {"question": "   "},
        {"question": "x" * 2001},
        {
            "question": "hola",
            "filters": {"start": "2026-02-07T00:00:00", "end": "2026-02-06T00:00:00"},
        },
    ],
)
def test_chat_entrada_invalida_422(payload):
    r = client.post("/api/chat", json=payload)
    assert r.status_code == 422
    assert_no_leak(r.text)


# --- preguntas imposibles con estos datos: por tienda o por estado ------------------------


@pytest.mark.parametrize(
    "question",
    [
        "¿Qué tienda estuvo más tiempo offline?",
        "¿Cuántas tiendas cambiaron a estado online el 3 de febrero?",
        "Dame el ranking de tiendas por disponibilidad",
        "¿Cuánto tiempo estuvo caída la tienda 12345?",
    ],
)
def test_pregunta_por_tienda_o_estado_es_rechazada(question):
    r = ask(question)
    assert r.status_code == 200
    body = r.json()
    assert body["refused"] is True
    assert body["sql"] is None  # no se ejecutó SQL
    assert body["rows"] == []
    assert body["answer"].strip()  # explica por qué
    assert body["suggestion"] and body["suggestion"].strip().endswith("?")  # alternativa


def test_pregunta_sobre_la_serie_no_es_rechazada():
    # "tiendas visibles" es el nombre de la métrica: no debe confundirse con "por tienda"
    r = ask("¿Cuál fue el máximo de tiendas visibles (visible_stores) el 5 de febrero?")
    assert r.status_code == 200
    assert r.json()["refused"] is False
