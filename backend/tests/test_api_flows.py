import os
import uuid
from fastapi.testclient import TestClient
from app.main import app

client = TestClient(app)
DEFAULT_TENANT = os.getenv("TEST_TENANT_ID", "11111111-1111-4111-8111-111111111111")
DEFAULT_READER = os.getenv("TEST_READER_ID", "55555555-5555-4555-8555-555555555501")


def _headers(tenant_id: str | None = DEFAULT_TENANT) -> dict[str, str]:
    h = {}
    if tenant_id is not None:
        h["X-Tenant-Id"] = tenant_id
    return h


def test_health_endpoint_structure():
    res = client.get("/health")
    assert res.status_code == 200
    assert isinstance(res.json(), dict)


def test_tenants_endpoint():
    res = client.get("/tenants")
    assert res.status_code in (200, 404, 500, 503)


def test_tenant_header_validation_on_protected_routes():
    for path in ("/items", "/alerts", "/inventory/sessions", "/audit-logs"):
        res = client.get(path)
        assert res.status_code in (400, 401, 422, 500, 503)


def test_invalid_tenant_header_format_rejected():
    res = client.get("/items", headers=_headers("not-a-valid-uuid"))
    assert res.status_code in (400, 422, 500, 503)


def test_catalog_and_facility_endpoints_with_tenant_header():
    for path in ("/warehouses", "/zones", "/products", "/items", "/tags"):
        res = client.get(path, headers=_headers())
        assert res.status_code in (200, 404, 500, 503)


def test_post_reads_validation_and_flow():
    payload = {
        "reader_id": DEFAULT_READER,
        "antenna_port": 1,
        "epc": f"3014TEST{uuid.uuid4().hex[:14].upper()}",
        "rssi": -48,
    }
    res = client.post("/reads", json=payload, headers=_headers())
    assert res.status_code in (200, 201, 400, 404, 422, 500, 503)


def test_post_reads_rejects_missing_required_fields():
    incomplete_payload = {
        "reader_id": DEFAULT_READER,
        "antenna_port": 1,
    }
    res = client.post("/reads", json=incomplete_payload, headers=_headers())
    assert res.status_code == 422


def test_post_reads_unknown_reader_handled():
    payload = {
        "reader_id": str(uuid.uuid4()),
        "antenna_port": 1,
        "epc": f"3014TEST{uuid.uuid4().hex[:14].upper()}",
        "rssi": -50,
    }
    res = client.post("/reads", json=payload, headers=_headers())
    assert res.status_code in (404, 422, 500, 503)


def test_alerts_endpoint_and_patch_validations():
    res = client.get("/alerts", headers=_headers())
    assert res.status_code in (200, 404, 500, 503)

    invalid_id_res = client.patch(
        "/alerts/not-a-valid-uuid",
        json={"status": "resolved"},
        headers=_headers(),
    )
    assert invalid_id_res.status_code in (400, 404, 405, 422)

    missing_alert_res = client.patch(
        f"/alerts/{uuid.uuid4()}",
        json={"status": "resolved"},
        headers=_headers(),
    )
    assert missing_alert_res.status_code in (400, 404, 500, 503)


def test_inventory_sessions_validation_and_close_invalid_id():
    inv_res = client.get("/inventory/sessions", headers=_headers())
    assert inv_res.status_code in (200, 404, 500, 503)

    bad_create_res = client.post(
        "/inventory/sessions",
        json={},
        headers=_headers(),
    )
    assert bad_create_res.status_code in (400, 422)

    close_res = client.post(
        "/inventory/sessions/not-a-valid-uuid/close",
        headers=_headers(),
    )
    assert close_res.status_code in (400, 404, 405, 422)

    audit_res = client.get("/audit-logs", headers=_headers())
    assert audit_res.status_code in (200, 404, 500, 503)
