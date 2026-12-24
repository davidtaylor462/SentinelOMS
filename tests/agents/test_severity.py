from datetime import timedelta

import pytest

from agents.classifier import severity


@pytest.mark.parametrize("order_id, expected", [
    ("ORD-99421", "P3"), ("ORD-99500", "P3"), ("ORD-99610", "P3"), ("ORD-99730", "P2"), ("ORD-10001", "P4"),
])
def test_seeded_orders(oms, now, order_id, expected):
    assert severity(oms.order(order_id), 1, now) == expected


def order(now, *, hours=48, total="10.00", vip=False, status="ALLOCATED"):
    return {"sla_due_at": (now + timedelta(hours=hours)).isoformat(), "total": total, "vip": vip,
            "status": status}


@pytest.mark.parametrize("kwargs, affected, expected", [
    ({}, 10, "P1"),
    ({"hours": 1, "vip": True}, 1, "P1"),
    ({"hours": 1, "total": "500.00"}, 1, "P1"),
    ({"hours": 2}, 1, "P2"),
    ({"hours": 3}, 1, "P3"),
    ({"total": "500.00"}, 1, "P2"),
    ({"vip": True}, 1, "P2"),
    ({"hours": 25}, 1, "P4"),
    ({"hours": -1, "status": "SHIPPED"}, 1, "P4"),
])
def test_rules(now, kwargs, affected, expected):
    assert severity(order(now, **kwargs), affected, now) == expected


def test_no_order_is_p2(now):
    assert severity(None, 1, now) == "P2"
