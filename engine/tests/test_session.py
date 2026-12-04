from fastapi.testclient import TestClient

from assetfinder.app import create_app


def test_session_requires_token(settings):
    client = TestClient(create_app(settings))
    assert client.get("/api/session").status_code == 401


def test_session_returns_version(settings):
    client = TestClient(create_app(settings))
    r = client.get("/api/session", headers={"X-AssetFinder-Token": settings.token})
    assert r.status_code == 200
    assert r.json()["version"] == "0.1.0"
    assert r.json()["model"]["status"] == "missing"


def test_session_accepts_query_token(settings):
    client = TestClient(create_app(settings))
    assert client.get(f"/api/session?token={settings.token}").status_code == 200


def test_options_preflight_is_unauthenticated(settings):
    client = TestClient(create_app(settings))
    assert client.options("/api/session", headers={"Origin": "http://localhost:5173"}).status_code == 200