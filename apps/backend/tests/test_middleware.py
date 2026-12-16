"""Correlation-ID middleware: echo caller IDs, generate otherwise."""

from fastapi.testclient import TestClient

from synkra_civic.main import create_app


def _client() -> TestClient:
    return TestClient(create_app())


def test_request_id_generated_and_returned() -> None:
    client = _client()
    response = client.get("/health/live")
    assert response.status_code == 200
    request_id = response.headers["X-Request-ID"]
    assert len(request_id) == 32  # uuid4().hex


def test_caller_request_id_is_echoed() -> None:
    client = _client()
    response = client.get("/health/live", headers={"X-Request-ID": "trace-abc-123"})
    assert response.headers["X-Request-ID"] == "trace-abc-123"
