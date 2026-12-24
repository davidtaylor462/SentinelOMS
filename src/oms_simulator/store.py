"""In-memory OMS state and business rules."""

from collections import Counter
from collections.abc import Callable
from datetime import datetime, timezone
from typing import Literal

from . import seed
from .errors import OmsError
from .models import (
    FulfillmentType,
    InventoryPosition,
    LogEntry,
    Order,
    OrderStatus,
    PaymentLedger,
)

Ledger = Literal["on_hand", "ecom_on_hand"]


class Store:
    def __init__(self, now: datetime | None = None, clock: Callable[[], datetime] | None = None):
        """`now` freezes time (for tests); otherwise `clock`, by default the real time, is read."""
        self.clock = clock or (lambda: now or datetime.now(timezone.utc))
        self.reset()

    @property
    def now(self) -> datetime:
        return self.clock()

    def reset(self) -> None:
        now = self.now  # one reading, so all seeded times agree
        self.orders = {o.order_id: o for o in seed.orders(now)}
        self.inventory = {(p.sku, p.location_id): p for p in seed.inventory(now)}
        self.payments = {p.order_id: p for p in seed.payments(now)}
        self.logs: dict[str, list[LogEntry]] = {}
        self.failing_retries: set[str] = set()
        for entry in seed.logs(now):
            self.logs.setdefault(entry.correlation_id, []).append(entry)

    def retry_webhook(self, order_id: str) -> Order:
        order = self.order(order_id)
        self._require_status(order, OrderStatus.ALLOCATED)
        if order_id in self.failing_retries:
            self._log(order.correlation_id, "3pl-gateway", "wms.pick_ticket_webhook",
                      f"Pick ticket POST to {order.fulfillment_node} timed out.", 504)
            raise OmsError("WEBHOOK_FAILED", 502, f"{order.fulfillment_node} did not accept the pick ticket.")
        order.status = OrderStatus.RELEASED
        self._log(order.correlation_id, "3pl-gateway", "wms.pick_ticket_webhook",
                  f"Pick ticket accepted by {order.fulfillment_node}.", 200)
        return order

    def reroute(self, order_id: str, target_location_id: str, reason: str) -> Order:
        order = self.order(order_id)
        self._require_status(order, OrderStatus.ALLOCATED, OrderStatus.RELEASED)
        source = order.fulfillment_node
        if target_location_id == source:
            raise OmsError("SAME_NODE", 409, f"{order_id} is already at {source}.")

        wanted = Counter()
        for line in order.lines:
            wanted[line.sku] += line.quantity
        # Check every line before moving any, so a refusal changes nothing.
        moves = []
        for sku, quantity in wanted.items():
            target = self.positions(sku, target_location_id)[0]
            if target.atp < quantity:
                raise OmsError("INSUFFICIENT_ATP", 409,
                               f"{target_location_id} has ATP {target.atp} for {sku}, needs {quantity}.")
            moves.append((self.positions(sku, source)[0], target, quantity))

        for origin, target, quantity in moves:
            origin.reserved -= quantity
            target.reserved += quantity
        order.fulfillment_node = target_location_id
        if order.fulfillment_type == FulfillmentType.BOPIS and not target_location_id.startswith("STORE-"):
            order.fulfillment_type = FulfillmentType.SHIP_TO_HOME  # no pickup at a warehouse
        order.status = OrderStatus.ALLOCATED
        self._log(order.correlation_id, "oms", "order.rerouted",
                  f"Rerouted from {source} to {target_location_id}: {reason}")
        return order

    def adjust_inventory(self, sku: str, location_id: str, delta: int, reason: str,
                         ledger: Ledger = "on_hand") -> InventoryPosition:
        position = self.positions(sku, location_id)[0]
        current = getattr(position, ledger)
        if delta == 0 or current + delta < 0:
            raise OmsError("INVALID_ADJUSTMENT", 422, f"Cannot adjust {ledger} {current} by {delta}.")
        setattr(position, ledger, current + delta)
        self._log(f"corr-adjust-{sku}", "oms", "inventory.adjusted",
                  f"{location_id} {ledger} changed by {delta:+d}: {reason}")
        return position

    def order(self, order_id: str) -> Order:
        return self._found(self.orders.get(order_id), f"order {order_id}")

    def payment(self, order_id: str) -> PaymentLedger:
        return self._found(self.payments.get(order_id), f"payment ledger for {order_id}")

    def positions(self, sku: str, location_id: str | None = None) -> list[InventoryPosition]:
        matches = [p for (s, loc), p in self.inventory.items()
                   if s == sku and location_id in (None, loc)]
        where = f" at {location_id}" if location_id else ""
        return self._found(matches or None, f"inventory for {sku}{where}")

    def log_entries(self, correlation_id: str) -> list[LogEntry]:
        return self._found(self.logs.get(correlation_id), f"logs for {correlation_id}")

    def _log(self, correlation_id: str, source: str, event: str, message: str,
             http_status: int | None = None) -> None:
        self.logs.setdefault(correlation_id, []).append(LogEntry(
            at=self.now, correlation_id=correlation_id, source=source, event=event,
            http_status=http_status, message=message))

    @staticmethod
    def _require_status(order: Order, *allowed: OrderStatus) -> None:
        if order.status not in allowed:
            raise OmsError("INVALID_STATE", 409,
                           f"{order.order_id} is {order.status}; needs {' or '.join(allowed)}.")

    @staticmethod
    def _found(value, what: str):
        if value is None:
            raise OmsError("NOT_FOUND", 404, f"No {what}.")
        return value
