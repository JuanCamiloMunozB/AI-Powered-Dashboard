"""El prefijo "sql:" es un protocolo exclusivo del cliente falso.

El cliente de Gemini no lo interpreta: cualquier texto llega al modelo tal cual y solo una
llamada a función devuelta por el modelo puede producir SQL (que además pasa el validador).
Se busca el prefijo como literal de cadena ("sql: / 'sql:), no anotaciones como `sql: str`.
"""

import inspect
import pathlib
import re

import app.llm as llm

APP = pathlib.Path(llm.__file__).parent
PREFIX_LITERAL = re.compile(r"""["']sql:""", re.IGNORECASE)


def test_prefijo_sql_solo_en_el_cliente_falso():
    assert PREFIX_LITERAL.search(inspect.getsource(llm.FakeLLM))
    assert not PREFIX_LITERAL.search(inspect.getsource(llm.GeminiLLM))


def test_ningun_otro_modulo_de_app_conoce_el_prefijo():
    hits = [
        p.name
        for p in APP.glob("*.py")
        if p.name != "llm.py" and PREFIX_LITERAL.search(p.read_text(encoding="utf-8"))
    ]
    assert hits == []


def test_cache_marca_la_traza_en_preguntas_repetidas():
    from app.chat import ChatIn, answer
    from app.data import get_db

    q = ChatIn(question="sql: SELECT count(*) AS n FROM visible_stores_daily")
    first = answer(q, get_db(), llm.FakeLLM())
    second = answer(q, get_db(), llm.FakeLLM())
    assert first.rows == second.rows == [[11]]
    assert second.trace[0]["name"] == "cache_hit"
    assert all(s["name"] != "cache_hit" for s in first.trace)


def test_vista_de_cobertura_global_igual_que_quality():
    from app.data import get_db
    from app.metrics import quality

    db = get_db()
    _, rows = db.query("SELECT coverage, gaps, missing_seconds FROM visible_stores_coverage")
    q = quality(db)
    assert rows[0][0] == q["coverage"]
    assert rows[0][1] == q["gaps"]["count"]
    assert rows[0][2] == q["gaps"]["missing_seconds"]
