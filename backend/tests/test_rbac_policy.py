from fastapi.testclient import TestClient
from app.main import app

client = TestClient(app)
TENANT = "11111111-1111-4111-8111-111111111111"


def test_rbac_role_enforcement_on_export():
    forbidden = client.get(
        "/analytics/export?fmt=json",
        headers={"X-Tenant-Id": TENANT, "X-User-Role": "viewer"},
    )
    assert forbidden.status_code == 403

    allowed = client.get(
        "/analytics/export?fmt=json",
        headers={"X-Tenant-Id": TENANT, "X-User-Role": "admin"},
    )
    assert allowed.status_code == 200
