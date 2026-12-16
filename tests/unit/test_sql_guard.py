"""Pruebas de caja blanca del validador SQL (complementan el contrato, no lo reemplazan)."""

import pytest
from hypothesis import given, settings
from hypothesis import strategies as st

from app.data import get_db
from app.sql_guard import MAX_ROWS, SqlRejected, validate

DB = get_db()


def ok(sql: str) -> str:
    return validate(sql, DB.table_names)


@pytest.mark.parametrize(
    "sql",
    [
        "SELECT extract(hour FROM ts) AS h, avg(value) FROM visible_stores GROUP BY 1",
        "SELECT v.value FROM visible_stores v "
        "JOIN visible_stores_daily d ON CAST(v.ts AS DATE) = d.day",
        "SELECT kind, count(*) FROM visible_stores_incidents GROUP BY kind",
        "SELECT * FROM (SELECT * FROM visible_stores) AS x",
        "SELECT max(value) FROM visible_stores;",
        "SELECT 'texto con ; y -- dentro' AS s",
    ],
)
def test_consultas_legitimas_pasan(sql):
    out = ok(sql)
    assert out.endswith(f"LIMIT {MAX_ROWS}")


@pytest.mark.parametrize(
    "sql",
    [
        "SELECT * FROM sqlite_master",
        "SELECT * FROM visible_stores, pg_catalog.pg_tables",
        "SELECT * FROM visible_stores -- comentario",
        "SELECT /* x */ 1",
        "SELECT * FROM glob('*')",
        "SELECT * FROM query('SELECT 1')",
        "EXPORT DATABASE 'x'",
        "CALL pragma_version()",
        "DETACH memory",
    ],
)
def test_consultas_peligrosas_extra_se_rechazan(sql):
    with pytest.raises(SqlRejected):
        ok(sql)


@settings(max_examples=150, deadline=None)
@given(st.text(max_size=300))
def test_texto_arbitrario_nunca_rompe_el_validador(text):
    # Propiedad: o rechaza con SqlRejected, o devuelve un SELECT envuelto con LIMIT.
    try:
        out = ok(text)
    except SqlRejected:
        return
    assert out.startswith("SELECT * FROM (") and out.endswith(f"LIMIT {MAX_ROWS}")


_BAD = ["DROP TABLE visible_stores", "DELETE FROM visible_stores", "ATTACH 'x.db'", "COPY x TO 'y'"]


@settings(max_examples=100, deadline=None)
@given(st.sampled_from(_BAD), st.text(alphabet=" \n\t", max_size=5))
def test_sentencias_peligrosas_detras_de_un_select_siempre_rechazadas(bad, ws):
    with pytest.raises(SqlRejected):
        ok(f"SELECT 1;{ws}{bad}")
