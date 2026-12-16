"""Contrato HTTP del dashboard. Timestamps en hora de Colombia (UTC-5), formato
YYYY-MM-DDTHH:MM:SS sin sufijo de zona. Rango [start, end] inclusivo; sin filtros = todo."""

import pytest
from fastapi.testclient import TestClient

from app.main import app
from tests.contract._expected import EXPECTED, same

client = TestClient(app)
DAY5 = {"start": "2026-02-05T00:00:00", "end": "2026-02-05T23:59:59"}


def test_kpis_rango_completo():
    r = client.get("/api/kpis")
    assert r.status_code == 200
    body = r.json()
    assert same(body, EXPECTED["kpis_all"])
    assert "UTC-5" in body["timezone"]


def test_kpis_un_dia():
    r = client.get("/api/kpis", params=DAY5)
    assert r.status_code == 200
    assert same(r.json(), EXPECTED["kpis_day_2026_02_05"])


def test_serie_por_hora_con_cortes_en_huecos():
    r = client.get("/api/series", params={"grain": "1h"})
    assert r.status_code == 200
    body = r.json()
    assert body["grain"] == "1h"
    assert same(body["points"], EXPECTED["series_1h_all"])
    assert any(p[1] is None for p in body["points"])  # huecos = null, sin interpolar


def test_serie_por_dia_y_por_minuto():
    r = client.get("/api/series", params={"grain": "1d"})
    assert r.status_code == 200
    assert len(r.json()["points"]) == 11
    r = client.get("/api/series", params={"grain": "1min"})
    assert r.status_code == 200


def test_serie_10s_de_un_dia():
    r = client.get("/api/series", params={"grain": "10s", **DAY5})
    assert r.status_code == 200
    pts = r.json()["points"]
    exp = EXPECTED["kpis_day_2026_02_05"]
    assert len(pts) == exp["expected_samples"] == 8640
    assert pts[0][0] == "2026-02-05T00:00:00"
    assert sum(1 for p in pts if p[1] is not None) == exp["samples"]


def test_serie_rechaza_demasiados_puntos():
    # 10 s sobre todo el periodo supera el máximo de 20,000 puntos
    r = client.get("/api/series", params={"grain": "10s"})
    assert r.status_code == 422


def test_tabla_por_dia():
    r = client.get("/api/table", params={"by": "day"})
    assert r.status_code == 200
    body = r.json()
    assert body["by"] == "day"
    assert len(body["rows"]) == 11
    assert same(body["rows"], EXPECTED["table_day_all"])


def test_tabla_por_hora():
    r = client.get("/api/table", params={"by": "hour"})
    assert r.status_code == 200
    assert same(r.json()["rows"], EXPECTED["table_hour_all"])


def test_mapa_de_calor_hora_por_fecha():
    r = client.get("/api/heatmap")
    assert r.status_code == 200
    cells = r.json()["cells"]
    assert len(cells) == 11 * 24
    assert same(cells, EXPECTED["heatmap_all"])
    assert any(c["value"] is None for c in cells)


@pytest.mark.parametrize(
    "path,params",
    [
        ("/api/kpis", {"start": "2026-02-06T00:00:00", "end": "2026-02-05T00:00:00"}),
        ("/api/kpis", {"start": "ayer"}),
        ("/api/series", {"grain": "5s"}),
        ("/api/table", {"by": "week"}),
        ("/api/heatmap", {"end": "no-es-fecha"}),
    ],
)
def test_filtros_invalidos_responden_422(path, params):
    r = client.get(path, params=params)
    assert r.status_code == 422
    assert "Traceback" not in r.text


def test_rango_sin_datos_responde_404():
    r = client.get(
        "/api/kpis", params={"start": "2026-03-01T00:00:00", "end": "2026-03-02T00:00:00"}
    )
    assert r.status_code == 404
