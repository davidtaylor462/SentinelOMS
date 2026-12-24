import pytest


def test_health(client):
    assert client.get("/health").json() == {"status": "ok"}


def test_get_order(client):
    assert client.get("/oms/orders/ORD-99421").json()["status"] == "ALLOCATED"


def test_get_inventory_for_one_warehouse(client):
    body = client.get("/oms/inventory/SKU-SNEAKER-42", params={"warehouse_id": "DC-01"}).json()
    assert [p["atp"] for p in body] == [-5]


def test_get_payments_and_logs(client):
    assert client.get("/oms/payments/ORD-99610").json()["captures"][-1]["error_code"] == "AUTH_EXPIRED"
    assert len(client.get("/oms/logs/corr-99421").json()) >= 3


@pytest.mark.parametrize("path", [
    "/oms/orders/ORD-0", "/oms/inventory/NOPE", "/oms/payments/ORD-0",
    "/oms/logs/corr-0", "/oms/inventory/SKU-SNEAKER-42?warehouse_id=DC-99",
])
def test_unknown_ids_are_404(client, path):
    response = client.get(path)
    assert response.status_code == 404
    assert response.json()["code"] == "NOT_FOUND"
