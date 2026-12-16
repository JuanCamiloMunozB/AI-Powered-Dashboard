from fastapi.testclient import TestClient

from app.main import app

client = TestClient(app)


def test_health():
    r = client.get("/api/health")
    assert r.status_code == 200
    assert r.json()["status"] == "ok"


def test_endpoint_temporal_ping_eliminado():
    r = client.post("/api/llm/ping", json={"prompt": "hola"})
    assert r.status_code in (404, 405)
