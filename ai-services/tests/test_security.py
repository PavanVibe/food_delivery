import pytest
from fastapi.testclient import TestClient

from app.config import Settings
from app.main import create_app

KEY = "test-internal-key-123"


def settings(**overrides):
    return Settings(_env_file=None, internal_api_key=KEY, **overrides)


@pytest.fixture
def client(make_recommender):
    with TestClient(create_app(lambda: make_recommender(), settings())) as test_client:
        yield test_client


def test_recommend_requires_key(client):
    body = {"query": "spicy chicken"}
    assert client.post("/recommend", json=body).status_code == 401
    assert client.post("/recommend", json=body, headers={"X-Internal-Key": "wrong"}).status_code == 401
    assert client.post("/recommend", json=body, headers={"X-Internal-Key": KEY}).status_code == 200


def test_for_you_requires_key(client):
    assert client.get("/recommend/for-you/42").status_code == 401
    assert client.get("/recommend/for-you/42", headers={"X-Internal-Key": KEY}).status_code == 200


def test_rebuild_requires_key(client):
    assert client.post("/index/rebuild").status_code == 401


def test_health_is_public(client):
    assert client.get("/health").status_code == 200


def test_docs_disabled_in_production(make_recommender):
    app = create_app(lambda: make_recommender(), settings(app_env="production"))
    with TestClient(app) as prod:
        assert prod.get("/docs").status_code == 404
        assert prod.get("/openapi.json").status_code == 404


def test_production_refuses_default_key(make_recommender):
    with pytest.raises(RuntimeError):
        create_app(lambda: make_recommender(), Settings(_env_file=None, app_env="production"))


def test_non_ascii_key_is_rejected_not_crashed(client):
    res = client.post("/recommend", json={"query": "spicy chicken"}, headers={"X-Internal-Key": "clé".encode("latin-1")})
    assert res.status_code == 401
