"""Data model for the simulated retail order management system."""

from datetime import datetime
from decimal import Decimal
from enum import StrEnum

from pydantic import BaseModel, computed_field


class OrderStatus(StrEnum):
    CREATED = "CREATED"
    AUTHORIZED = "AUTHORIZED"
    ALLOCATED = "ALLOCATED"
    RELEASED = "RELEASED"
    PARTIALLY_SHIPPED = "PARTIALLY_SHIPPED"
    SHIPPED = "SHIPPED"


class FulfillmentType(StrEnum):
    SHIP_TO_HOME = "SHIP_TO_HOME"
    BOPIS = "BOPIS"
    SPLIT_SHIPMENT = "SPLIT_SHIPMENT"


class Customer(BaseModel):
    name: str
    email: str
    phone: str
    address: str


class OrderLine(BaseModel):
    sku: str
    quantity: int


class Shipment(BaseModel):
    shipment_id: str
    status: str
    amount: Decimal


class Order(BaseModel):
    order_id: str
    status: OrderStatus
    fulfillment_type: FulfillmentType
    fulfillment_node: str
    correlation_id: str
    total: Decimal
    vip: bool
    created_at: datetime
    sla_due_at: datetime
    customer: Customer
    lines: list[OrderLine]
    shipments: list[Shipment]


class InventoryPosition(BaseModel):
    sku: str
    location_id: str
    on_hand: int
    reserved: int
    pos_on_hand: int
    ecom_on_hand: int
    last_synced_at: datetime

    @computed_field
    @property
    def atp(self) -> int:
        """Available-to-Promise: stock not already committed to an order."""
        return self.on_hand - self.reserved


class Authorization(BaseModel):
    auth_id: str
    amount: Decimal
    expires_at: datetime
    status: str


class Capture(BaseModel):
    shipment_id: str
    amount: Decimal
    status: str
    error_code: str | None = None
    at: datetime


class PaymentLedger(BaseModel):
    order_id: str
    card_last4: str
    authorizations: list[Authorization]
    captures: list[Capture]


class LogEntry(BaseModel):
    at: datetime
    correlation_id: str
    source: str
    event: str
    http_status: int | None = None
    message: str
