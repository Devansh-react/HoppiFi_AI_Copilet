from fastapi.testclient import TestClient

from app.main import app


def test_dev_login_returns_jwt():
    client = TestClient(app)

    response = client.post("/auth/dev-login")

    assert response.status_code == 200
    payload = response.json()
    assert payload["token_type"] == "bearer"
    assert isinstance(payload["access_token"], str)
    assert payload["access_token"]


def test_openapi_exposes_bearer_auth_scheme():
    client = TestClient(app)

    response = client.get("/openapi.json")

    assert response.status_code == 200
    openapi = response.json()
    assert "bearerAuth" in openapi["components"]["securitySchemes"]
