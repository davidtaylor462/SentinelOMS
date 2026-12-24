"""Seeded failure scenarios, built relative to `now`. All customer data is fake."""

from datetime import datetime, timedelta
from decimal import Decimal

from .models import (
    Authorization,
    Capture,
    Customer,
    FulfillmentType,
    InventoryPosition,
    LogEntry,
    Order,
    OrderLine,
    OrderStatus,
    PaymentLedger,
    Shipment,
)


def _order(now, order_id, status, node, total, sku, *, quantity=1, sla, age=timedelta(days=1),
           kind=FulfillmentType.SHIP_TO_HOME, customer, shipments=()):
    number = order_id.removeprefix("ORD-")
    name, phone, address = customer
    return Order(
        order_id=order_id, status=status, fulfillment_type=kind, fulfillment_node=node,
        correlation_id=f"corr-{number}", total=Decimal(total), vip=False,
        created_at=now - age, sla_due_at=now + sla,
        customer=Customer(name=name, email=f"{name.split()[0].lower()}@example.com",
                          phone=phone, address=address),
        lines=[OrderLine(sku=sku, quantity=quantity)], shipments=list(shipments),
    )


def orders(now: datetime) -> list[Order]:
    return [
        _order(now, "ORD-10001", OrderStatus.SHIPPED, "DC-01", "42.00", "SKU-MUG-WHT",
               sla=-timedelta(days=1), age=timedelta(days=3),
               shipments=(Shipment(shipment_id="SHP-10001-1", status="SHIPPED", amount=Decimal("42.00")),),
               customer=("Avery Stone", "555-0101", "1 Sample Street, Springfield")),
        # A: 3PL webhook timeout.
        _order(now, "ORD-99421", OrderStatus.ALLOCATED, "DC-02", "84.00", "SKU-TSHIRT-BLK-M",
               quantity=2, sla=timedelta(hours=6),
               customer=("Jordan Lee", "555-0102", "22 Test Avenue, Riverton")),
        # B: POS / e-commerce inventory drift.
        _order(now, "ORD-99500", OrderStatus.AUTHORIZED, "DC-01", "129.00", "SKU-SNEAKER-42",
               sla=timedelta(hours=12),
               customer=("Sam Rivera", "555-0103", "7 Mock Road, Lakeside")),
        # C: authorization expired before the second shipment.
        _order(now, "ORD-99610", OrderStatus.PARTIALLY_SHIPPED, "DC-01", "200.00", "SKU-JACKET-NVY-L",
               quantity=2, sla=timedelta(hours=20), age=timedelta(days=8),
               kind=FulfillmentType.SPLIT_SHIPMENT,
               customer=("Casey Morgan", "555-0104", "90 Example Lane, Hillview"),
               shipments=(Shipment(shipment_id="SHP-99610-1", status="SHIPPED", amount=Decimal("120.00")),
                          Shipment(shipment_id="SHP-99610-2", status="PENDING", amount=Decimal("80.00")))),
        # D: BOPIS order past its 2-hour staging SLA.
        _order(now, "ORD-99730", OrderStatus.RELEASED, "STORE-104", "349.00", "SKU-HEADPHONES-01",
               sla=-timedelta(minutes=30), age=timedelta(minutes=150), kind=FulfillmentType.BOPIS,
               customer=("Riley Chen", "555-0105", "15 Placeholder Court, Fairmont")),
    ]


def inventory(now: datetime) -> list[InventoryPosition]:
    def position(sku, location, on_hand, reserved, *, ecom=None, synced=timedelta(minutes=5)):
        return InventoryPosition(sku=sku, location_id=location, on_hand=on_hand, reserved=reserved,
                                 pos_on_hand=on_hand, ecom_on_hand=on_hand if ecom is None else ecom,
                                 last_synced_at=now - synced)

    return [
        position("SKU-MUG-WHT", "DC-01", 40, 0),
        position("SKU-TSHIRT-BLK-M", "DC-02", 60, 2),
        position("SKU-SNEAKER-42", "DC-01", 4, 9, ecom=12, synced=timedelta(hours=3)),
        position("SKU-JACKET-NVY-L", "DC-01", 15, 1),
        position("SKU-HEADPHONES-01", "STORE-104", 1, 1),
        position("SKU-HEADPHONES-01", "DC-01", 25, 3),
    ]


def payments(now: datetime) -> list[PaymentLedger]:
    def ledger(order, last4, expires, captures=()):
        number = order.order_id.removeprefix("ORD-")
        return PaymentLedger(
            order_id=order.order_id, card_last4=last4,
            authorizations=[Authorization(auth_id=f"AUTH-{number}", amount=order.total,
                                          expires_at=now + expires,
                                          status="EXPIRED" if expires < timedelta(0) else "ACTIVE")],
            captures=list(captures),
        )

    def capture(shipment_id, amount, status, ago, error=None):
        return Capture(shipment_id=shipment_id, amount=Decimal(amount), status=status,
                       error_code=error, at=now - ago)

    healthy, stuck, drift, split, bopis = orders(now)
    return [
        ledger(healthy, "1111", timedelta(days=4),
               [capture("SHP-10001-1", "42.00", "CAPTURED", timedelta(days=2))]),
        ledger(stuck, "2222", timedelta(days=6)),
        ledger(drift, "3333", timedelta(days=6)),
        ledger(split, "4444", -timedelta(days=1),
               [capture("SHP-99610-1", "120.00", "CAPTURED", timedelta(days=6)),
                capture("SHP-99610-2", "80.00", "FAILED", timedelta(hours=1), "AUTH_EXPIRED")]),
        ledger(bopis, "5555", timedelta(days=6)),
    ]


def logs(now: datetime) -> list[LogEntry]:
    def entry(ago, number, source, event, message, status=None):
        return LogEntry(at=now - ago, correlation_id=f"corr-{number}", source=source,
                        event=event, http_status=status, message=message)

    return [
        entry(timedelta(days=2), "10001", "wms", "shipment.confirmed", "Shipment confirmed by DC-01.", 200),
        *[entry(timedelta(minutes=m), "99421", "3pl-gateway", "wms.pick_ticket_webhook",
                f"Pick ticket POST to DC-02 timed out (attempt {attempt}).", 504)
          for attempt, m in enumerate((45, 40, 30), start=1)],
        entry(timedelta(hours=3), "99500", "inventory-sync", "pos.sync_failed",
              "8 POS sale events for SKU-SNEAKER-42 were not applied to the e-commerce ledger.", 500),
        entry(timedelta(hours=1), "99610", "payments", "capture.failed",
              "Capture for SHP-99610-2 declined: AUTH_EXPIRED.", 402),
        entry(timedelta(minutes=40), "99730", "store-ops", "store.pick_short",
              "STORE-104 associate could not find SKU-HEADPHONES-01."),
    ]
