import pytest


def reroute(client, order_id, target):
    return client.post(f"/oms/orders/{order_id}/reroute",
                       json={"target_location_id": target, "reason": "test"})


def adjust(client, delta, location="DC-01"):
    return client.post("/oms/inventory/SKU-SNEAKER-42/adjust",
                       json={"location_id": location, "delta": delta, "reason": "recount"})


def test_retry_releases_order_once(client):
    assert client.post("/oms/orders/ORD-99421/retry-webhook").json()["status"] == "RELEASED"
    again = client.post("/oms/orders/ORD-99421/retry-webhook")
    assert (again.status_code, again.json()["code"]) == (409, "INVALID_STATE")
    events = [e["http_status"] for e in client.get("/oms/logs/corr-99421").json()]
    assert events.count(200) == 1


def test_reroute_moves_reservation(client, store):
    response = reroute(client, "ORD-99730", "DC-01")
    assert response.json()["fulfillment_node"] == "DC-01"
    assert response.json()["status"] == "ALLOCATED"
    assert store.inventory[("SKU-HEADPHONES-01", "DC-01")].reserved == 4
    assert store.inventory[("SKU-HEADPHONES-01", "STORE-104")].reserved == 0


def test_reroute_without_stock_changes_nothing(client, store):
    store.inventory[("SKU-HEADPHONES-01", "DC-01")].reserved = 25
    assert reroute(client, "ORD-99730", "DC-01").json()["code"] == "INSUFFICIENT_ATP"
    assert store.orders["ORD-99730"].fulfillment_node == "STORE-104"
    assert store.inventory[("SKU-HEADPHONES-01", "STORE-104")].reserved == 1


@pytest.mark.parametrize("target, status, code", [
    ("STORE-104", 409, "SAME_NODE"),
    ("DC-99", 404, "NOT_FOUND"),
])
def test_reroute_to_bad_target_is_refused(client, target, status, code):
    response = reroute(client, "ORD-99730", target)
    assert (response.status_code, response.json()["code"]) == (status, code)


def test_shipped_order_cannot_be_retried_or_rerouted(client):
    assert client.post("/oms/orders/ORD-10001/retry-webhook").status_code == 409
    assert reroute(client, "ORD-10001", "DC-02").json()["code"] == "INVALID_STATE"


def test_adjust_inventory(client):
    assert adjust(client, 5).json()["atp"] == 0
    assert client.get("/oms/logs/corr-adjust-SKU-SNEAKER-42").json()[0]["event"] == "inventory.adjusted"


@pytest.mark.parametrize("delta", [0, -5])
def test_bad_adjustment_is_refused(client, store, delta):
    assert adjust(client, delta).status_code == 422
    assert store.inventory[("SKU-SNEAKER-42", "DC-01")].on_hand == 4


def test_adjust_unknown_location_is_404(client):
    assert adjust(client, 1, "DC-99").status_code == 404


def test_admin_reset_restores_seed(client):
    client.post("/oms/orders/ORD-99421/retry-webhook")
    assert client.post("/oms/admin/reset").status_code == 200
    assert client.get("/oms/orders/ORD-99421").json()["status"] == "ALLOCATED"


def test_no_refund_or_cancel_routes(client):
    paths = " ".join(client.get("/openapi.json").json()["paths"])
    assert "/oms/orders" in paths
    assert "refund" not in paths and "cancel" not in paths
