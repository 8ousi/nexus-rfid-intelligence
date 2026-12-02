from fastapi.testclient import TestClient
from app.main import app

client = TestClient(app)
TENANT = "11111111-1111-4111-8111-111111111111"
HEADERS = {"X-Tenant-Id": TENANT}


def test_analytics_overview_and_epcis_telemetry():
    res = client.get("/analytics/overview", headers=HEADERS)
    assert res.status_code == 200
    data = res.json()
    assert "kpis" in data
    assert 0 <= data["kpis"]["stock_accuracy_pct"] <= 100
    assert isinstance(data["zone_occupancy"], list)
    assert isinstance(data["epcis_telemetry_sample"], list)
    assert len(data["db_indexes"]) >= 4


def test_realtime_sse_stream_single_tick():
    res = client.get("/stream/events?max_ticks=1", headers=HEADERS)
    assert res.status_code == 200
    assert "text/event-stream" in res.headers["content-type"]
    assert "event: telemetry" in res.text
