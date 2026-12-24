from datetime import timedelta
from decimal import Decimal

from oms_simulator.models import FulfillmentType, OrderLine, OrderStatus
from oms_simulator.store import Store


def reroute(client, order_id="ORD-99730", target="DC-01"):
    return client.post(f"/oms/orders/{order_id}/reroute",
                       json={"target_location_id": target, "reason": "pick short"})


def adjust(client, sku, location, delta, **extra):
    return client.post(f"/oms/inventory/{sku}/adjust",
                       json={"location_id": location, "delta": delta, "reason": "count", **extra})


def position(client, sku, location):
    return client.get(f"/oms/inventory/{sku}", params={"warehouse_id": location}).json()[0]


def snapshot(store):
    return {key: p.model_dump() for key, p in store.inventory.items()}


# Runbook walk-throughs: each performs its SOP's own calculation over HTTP.

def test_drift_runbook_corrects_ecommerce_ledger_and_stays_oversold(client):
    before = position(client, "SKU-SNEAKER-42", "DC-01")
    delta = before["pos_on_hand"] - before["ecom_on_hand"]
    assert delta == -8
    after = adjust(client, "SKU-SNEAKER-42", "DC-01", delta, ledger="ecom_on_hand").json()
    assert (after["on_hand"], after["pos_on_hand"], after["ecom_on_hand"]) == (4, 4, 4)
    assert after["atp"] == -5  # genuinely oversold: a person must handle the orders


def test_bopis_runbook_reroutes_releases_and_removes_phantom_stock(client):
    moved = reroute(client).json()
    assert moved["fulfillment_type"] == "SHIP_TO_HOME"  # nobody can collect from a DC
    released = client.post("/oms/orders/ORD-99730/retry-webhook").json()
    assert released["status"] == "RELEASED"
    for ledger in ("on_hand", "ecom_on_hand"):
        adjust(client, "SKU-HEADPHONES-01", "STORE-104", -1, ledger=ledger)
    store_stock = position(client, "SKU-HEADPHONES-01", "STORE-104")
    assert (store_stock["on_hand"], store_stock["ecom_on_hand"], store_stock["atp"]) == (0, 0, 0)


def test_reroute_to_another_store_stays_bopis(client, store):
    other = store.inventory[("SKU-HEADPHONES-01", "DC-01")].model_copy(update={"location_id": "STORE-117"})
    store.inventory[("SKU-HEADPHONES-01", "STORE-117")] = other
    assert reroute(client, target="STORE-117").json()["fulfillment_type"] == FulfillmentType.BOPIS


# Clock

def test_reset_and_logs_follow_the_clock(now):
    current = [now]
    store = Store(clock=lambda: current[0])
    current[0] = now + timedelta(hours=5)
    store.retry_webhook("ORD-99421")
    assert store.log_entries("corr-99421")[-1].at == current[0]
    store.reset()
    assert store.orders["ORD-99421"].sla_due_at == current[0] + timedelta(hours=6)


# Seed facts the runbooks and severity rules rely on

def test_shipped_control_order_has_the_shipment_its_capture_names(now):
    store = Store(now)
    shipments = store.orders["ORD-10001"].shipments
    assert [(s.shipment_id, s.status, s.amount) for s in shipments] == [("SHP-10001-1", "SHIPPED", Decimal("42.00"))]
    assert store.payments["ORD-10001"].captures[0].shipment_id == "SHP-10001-1"


def test_runbook_seed_facts(now):
    store = Store(now)
    drift = store.inventory[("SKU-SNEAKER-42", "DC-01")]
    assert (drift.on_hand, drift.reserved, drift.pos_on_hand, drift.ecom_on_hand) == (4, 9, 4, 12)
    assert [e.event for e in store.logs["corr-99500"]] == ["pos.sync_failed"]
    assert [e.event for e in store.logs["corr-99730"]] == ["store.pick_short"]


# Rule boundaries

def test_refused_reroute_leaves_every_position_unchanged(client, store):
    store.inventory[("SKU-HEADPHONES-01", "DC-01")].reserved = 25
    before = snapshot(store)
    assert reroute(client).status_code == 409
    assert snapshot(store) == before


def test_multi_line_reroute_is_all_or_nothing(client, store):
    order = store.orders["ORD-99730"]
    order.lines.append(OrderLine(sku="SKU-MUG-WHT", quantity=2))
    store.inventory[("SKU-MUG-WHT", "STORE-104")] = store.inventory[("SKU-MUG-WHT", "DC-01")].model_copy(
        update={"location_id": "STORE-104", "reserved": 2})
    store.inventory[("SKU-MUG-WHT", "DC-01")].reserved = 39  # ATP 1, needs 2
    before = snapshot(store)
    assert reroute(client).json()["code"] == "INSUFFICIENT_ATP"
    assert snapshot(store) == before

    store.inventory[("SKU-MUG-WHT", "DC-01")].reserved = 38  # ATP exactly 2
    assert reroute(client).status_code == 200
    assert store.inventory[("SKU-MUG-WHT", "DC-01")].reserved == 40
    assert store.inventory[("SKU-MUG-WHT", "STORE-104")].reserved == 0
    assert store.logs["corr-99730"][-1].event == "order.rerouted"


def test_partially_shipped_order_cannot_be_rerouted(client, store):
    assert store.orders["ORD-99610"].status == OrderStatus.PARTIALLY_SHIPPED
    assert reroute(client, "ORD-99610", "DC-02").json()["code"] == "INVALID_STATE"


def test_adjusting_to_exactly_zero_is_allowed(client):
    assert adjust(client, "SKU-SNEAKER-42", "DC-01", -4).json()["on_hand"] == 0


def test_unknown_ledger_is_refused(client):
    assert adjust(client, "SKU-SNEAKER-42", "DC-01", -1, ledger="pos_on_hand").status_code == 422
