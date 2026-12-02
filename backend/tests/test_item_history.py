from fastapi.testclient import TestClient
from app.main import app

client = TestClient(app)
TENANT = "11111111-1111-4111-8111-111111111111"
HEADERS = {"X-Tenant-Id": TENANT}


def test_item_history_endpoint():
    items_res = client.get("/items", headers=HEADERS)
    assert items_res.status_code == 200
    items = items_res.json()
    assert len(items) > 0
    item_id = items[0]["id"]

    res = client.get(f"/items/{item_id}/history", headers=HEADERS)
    assert res.status_code == 200
    data = res.json()
    assert data["item_id"] == item_id
    assert isinstance(data["reads"], list)
