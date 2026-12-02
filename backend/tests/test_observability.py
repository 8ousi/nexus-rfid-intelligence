import psycopg2
from fastapi.testclient import TestClient
from app.main import app

client = TestClient(app)


def test_observability_headers_on_health():
    res = client.get("/health")
    assert res.status_code == 200
    assert "X-Request-Id" in res.headers
    assert res.headers["X-Request-Id"].strip() != ""
    assert "X-Process-Time" in res.headers
    assert res.headers["X-Process-Time"].endswith("ms")


def test_custom_request_id_echoed():
    custom_id = "req-test-12345"
    res = client.get("/health", headers={"X-Request-Id": custom_id})
    assert res.status_code == 200
    assert res.headers.get("X-Request-Id") == custom_id


def test_database_error_handler_returns_json_detail():
    exc = psycopg2.OperationalError("connection refused")
    resp = app.exception_handlers[psycopg2.Error](None, exc)
    assert resp.status_code == 503
    assert b"Database request failed" in resp.body or b"connection refused" in resp.body
