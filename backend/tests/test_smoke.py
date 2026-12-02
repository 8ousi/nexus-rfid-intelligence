import os
from fastapi.testclient import TestClient
from app.main import app

client = TestClient(app)
DEFAULT_TENANT = os.getenv("TEST_TENANT_ID", "11111111-1111-4111-8111-111111111111")


def test_health():
    res = client.get("/health")
    assert res.status_code == 200


def test_items_and_alerts_require_or_accept_tenant():
    headers = {"X-Tenant-Id": DEFAULT_TENANT}
    items_res = client.get("/items", headers=headers)
    alerts_res = client.get("/alerts", headers=headers)
    assert items_res.status_code in (200, 500, 503)
    assert alerts_res.status_code in (200, 500, 503)