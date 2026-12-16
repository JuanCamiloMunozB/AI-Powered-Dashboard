"""Contrato de GET /api/incidents y GET /api/quality (algoritmo documentado en _oracle.py)."""

from datetime import datetime, timedelta

from fastapi.testclient import TestClient

from app.main import app
from tests.contract._expected import EXPECTED, same

client = TestClient(app)
EXP_INC = EXPECTED["incidents"]
EXP_Q = EXPECTED["quality"]


def _dt(s):
    return datetime.fromisoformat(s)


def _incidents():
    r = client.get("/api/incidents")
    assert r.status_code == 200
    return r.json()


def _deepest(incs):
    # mayor profundidad; en empate, el que empieza primero
    return min(incs, key=lambda i: (-i["depth"], i["start"]))


# --- incidentes ------------------------------------------------------------------------


def test_incidentes_parametros_declarados():
    assert same(_incidents()["params"], EXP_INC["params"])


def test_numero_de_incidentes():
    assert len(_incidents()["incidents"]) == len(EXP_INC["incidents"]) == 13


def test_mayor_incidente_por_profundidad():
    got = _deepest(_incidents()["incidents"])
    exp = _deepest(EXP_INC["incidents"])
    assert got["start"] == exp["start"]
    assert got["end"] == exp["end"]
    assert same(got["depth"], exp["depth"])


def test_incidentes_coinciden_con_oraculo():
    assert same(_incidents()["incidents"], EXP_INC["incidents"])


def test_invariantes_estructurales():
    incs = _incidents()["incidents"]
    gaps = EXP_Q["gap_list"]
    for i in incs:
        start, end = _dt(i["start"]), _dt(i["end"])
        assert end > start
        assert i["duration_s"] == i["samples"] * 10
        assert i["duration_s"] == int((end - start).total_seconds()) + 10
        assert 0 < i["depth"] <= 1
        if i["recovered"]:
            assert _dt(i["recovery_ts"]) == end + timedelta(seconds=10)
        else:
            assert i["recovery_ts"] is None
        for g in gaps:  # ningún incidente cruza un hueco
            assert not (start <= _dt(g["after"]) and end >= _dt(g["before"]))
    starts = [i["start"] for i in incs]
    assert starts == sorted(starts)
    for a, b in zip(incs, incs[1:], strict=False):  # no se solapan
        assert _dt(a["end"]) < _dt(b["start"])


# --- calidad de datos ------------------------------------------------------------------


def test_calidad_de_datos():
    r = client.get("/api/quality")
    assert r.status_code == 200
    body = r.json()
    assert same(body, EXP_Q)
    assert body["source_files"] == 201
    assert body["duplicate_files"] == 4
    assert body["gaps"]["count"] == 17
    # consistencia: segundos faltantes = muestras faltantes * 10
    assert body["gaps"]["missing_seconds"] == (body["expected_samples"] - body["samples"]) * 10
