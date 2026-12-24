"""Severity is computed here; the category comes from the model."""

from datetime import datetime, timedelta
from decimal import Decimal

from .schemas import Severity

_URGENT = timedelta(hours=2)
_HIGH_VALUE = Decimal("500")


def severity(order: dict | None, affected_orders: int, now: datetime) -> Severity:
    """HLFS section 5. The first matching rule wins."""
    if affected_orders >= 10:
        return Severity.P1
    if order is None:
        return Severity.P2
    remaining = datetime.fromisoformat(order["sla_due_at"]) - now
    open_order = order["status"] != "SHIPPED"
    urgent = open_order and remaining <= _URGENT
    valuable = order["vip"] or Decimal(order["total"]) >= _HIGH_VALUE
    if urgent and valuable:
        return Severity.P1
    if urgent or valuable:
        return Severity.P2
    if open_order and remaining <= timedelta(hours=24):
        return Severity.P3
    return Severity.P4
