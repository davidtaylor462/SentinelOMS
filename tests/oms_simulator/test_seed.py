from datetime import timedelta

from oms_simulator.models import OrderStatus
from oms_simulator.store import Store


def test_seeds_five_orders(now):
    assert set(Store(now).orders) == {"ORD-10001", "ORD-99421", "ORD-99500", "ORD-99610", "ORD-99730"}


def test_drift_scenario_has_negative_atp(now):
    assert Store(now).inventory[("SKU-SNEAKER-42", "DC-01")].atp == -5


def test_bopis_order_is_past_sla(now):
    assert Store(now).orders["ORD-99730"].sla_due_at == now - timedelta(minutes=30)


def test_split_shipment_auth_is_expired(now):
    assert Store(now).payments["ORD-99610"].authorizations[0].expires_at < now


def test_webhook_timed_out_three_times(now):
    logs = Store(now).logs["corr-99421"]
    assert [e.http_status for e in logs if e.event == "wms.pick_ticket_webhook"] == [504, 504, 504]


def test_reset_restores_seed(now):
    s = Store(now)
    s.orders["ORD-99421"].status = OrderStatus.SHIPPED
    s.reset()
    assert s.orders["ORD-99421"].status == OrderStatus.ALLOCATED
