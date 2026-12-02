from fastapi.testclient import TestClient
from app.main import app

client = TestClient(app)
TENANT = "11111111-1111-4111-8111-111111111111"
HEADERS = {"X-Tenant-Id": TENANT}


def test_smart_rules_evaluation_and_exports():
    r_res = client.get("/rules/evaluate", headers=HEADERS)
    assert r_res.status_code == 200
    r_data = r_res.json()
    assert "total_findings" in r_data
    assert isinstance(r_data["findings"], list)

    c_res = client.get("/analytics/export?fmt=csv", headers=HEADERS)
    assert c_res.status_code == 200
    assert "text/csv" in c_res.headers["content-type"]
    assert "stock_accuracy_pct" in c_res.text

    j_res = client.get("/analytics/export?fmt=json", headers=HEADERS)
    assert j_res.status_code == 200
    assert "application/json" in j_res.headers["content-type"]
    j_data = j_res.json()
    assert "kpis" in j_data and "zone_occupancy" in j_data


def test_missing_tenant_header_rejected():
    res = client.get("/analytics/overview")
    assert res.status_code in (400, 422)
