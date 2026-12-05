from fastapi.testclient import TestClient

from listing_moderation.main import app


client = TestClient(app)


def test_liveness() -> None:
    response = client.get("/livez")
    assert response.status_code == 200
    assert response.json() == {"status": "ok"}


def test_readiness() -> None:
    response = client.get("/readyz")
    assert response.status_code == 200
    assert response.json() == {"status": "ok"}

