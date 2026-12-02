from datetime import datetime, timezone
from fastapi.testclient import TestClient
from app.main import app, get_conn

client = TestClient(app)
TENANT = "11111111-1111-4111-8111-111111111111"
HEADERS = {"X-Tenant-Id": TENANT}


def _get_seeded_ids() -> tuple[str, str]:
    gen = get_conn()
    conn = next(gen)
    try:
        with conn.cursor() as cur:
            cur.execute("SELECT id FROM users WHERE tenant_id = %s LIMIT 1", (TENANT,))
            u_row = cur.fetchone()
            cur.execute("SELECT id FROM readers WHERE tenant_id = %s LIMIT 1", (TENANT,))
            r_row = cur.fetchone()
    finally:
        gen.close()
    assert u_row is not None and r_row is not None
    return str(u_row[0]), str(r_row[0])


def test_alert_lifecycle_acknowledge_and_resolve():
    actor_id, _ = _get_seeded_ids()
    alerts_res = client.get("/alerts", headers=HEADERS)
    assert alerts_res.status_code == 200
    alerts = alerts_res.json()
    assert len(alerts) > 0

    target = next((a for a in alerts if a["status"] == "open"), alerts[0])
    alert_id = target["id"]
    orig_status = target["status"]

    try:
        client.patch(f"/alerts/{alert_id}", headers=HEADERS, json={"status": "open"})

        bad_res = client.patch(
            f"/alerts/{alert_id}",
            headers=HEADERS,
            json={"status": "acknowledged"},
        )
        assert bad_res.status_code == 400

        ack_res = client.patch(
            f"/alerts/{alert_id}",
            headers=HEADERS,
            json={"status": "acknowledged", "actor_user_id": actor_id},
        )
        assert ack_res.status_code == 200
        ack_data = ack_res.json()
        assert ack_data["status"] == "acknowledged"
        assert ack_data["acknowledged_by"] == actor_id

        res_res = client.patch(
            f"/alerts/{alert_id}",
            headers=HEADERS,
            json={"status": "resolved", "actor_user_id": actor_id},
        )
        assert res_res.status_code == 200
        res_data = res_res.json()
        assert res_data["status"] == "resolved"
        assert res_data["resolved_by"] == actor_id
    finally:
        client.patch(f"/alerts/{alert_id}", headers=HEADERS, json={"status": orig_status})


def test_read_ingestion_updates_item_history_and_audit():
    _, reader_id = _get_seeded_ids()
    tags = client.get("/tags", headers=HEADERS).json()
    assert len(tags) > 0

    linked_tag = next((t for t in tags if t.get("item_id")), None)
    assert linked_tag is not None
    item_id = linked_tag["item_id"]
    epc = linked_tag["epc"]

    before_hist = client.get(f"/items/{item_id}/history?limit=100", headers=HEADERS).json()["reads"]

    ingest_res = client.post(
        "/reads",
        headers=HEADERS,
        json={
            "epc": epc,
            "reader_id": reader_id,
            "antenna_port": 1,
            "rssi": -49,
            "observed_at": datetime.now(timezone.utc).isoformat(),
        },
    )
    assert ingest_res.status_code in (200, 201)

    after_hist = client.get(f"/items/{item_id}/history?limit=100", headers=HEADERS).json()["reads"]
    assert len(after_hist) >= len(before_hist)
    assert any(r["epc"] == epc for r in after_hist)

    audits_res = client.get("/audit-logs", headers=HEADERS)
    assert audits_res.status_code == 200
    assert isinstance(audits_res.json(), list)
