"""Types shared by the guardrails and the agent pipeline."""

import re
from enum import StrEnum


from pydantic import BaseModel, Field, field_validator


class Category(StrEnum):
    ORDER_STUCK = "ORDER_STUCK"
    INVENTORY_ATP_MISMATCH = "INVENTORY_ATP_MISMATCH"
    PAYMENT_CAPTURE_FAIL = "PAYMENT_CAPTURE_FAIL"
    BOPIS_SLA_RISK = "BOPIS_SLA_RISK"
    WEBHOOK_TIMEOUT = "3PL_WEBHOOK_TIMEOUT"
    UNKNOWN = "UNKNOWN"


class Severity(StrEnum):
    P1 = "P1"
    P2 = "P2"
    P3 = "P3"
    P4 = "P4"


class ActionType(StrEnum):
    """Everything the agent can change. Refund, cancel and capture are deliberately absent."""

    RETRY_WEBHOOK = "RETRY_WEBHOOK"
    REROUTE = "REROUTE"
    ADJUST_INVENTORY = "ADJUST_INVENTORY"


class Decision(StrEnum):
    AUTO = "AUTO"
    APPROVAL = "APPROVAL"
    ESCALATE = "ESCALATE"


class Incident(BaseModel):
    incident_id: str = Field(pattern=r"^[A-Za-z0-9_.-]{1,64}$")  # goes into URLs and tickets
    text: str = Field(max_length=20000)
    order_id: str | None = None
    affected_orders: int = Field(default=1, ge=1)

    @field_validator("order_id")
    @classmethod
    def _order_number(cls, value: str | None) -> str | None:
        if value is None:
            return None
        value = value.strip().upper()
        if not re.fullmatch(r"ORD-\d{1,12}", value):
            raise ValueError("order_id must look like ORD-12345")
        return value


class Action(BaseModel):
    type: ActionType
    order_id: str | None = None
    sku: str | None = None
    location_id: str | None = None
    target_location_id: str | None = None
    delta: int | None = None
    ledger: str | None = None


class Classification(BaseModel):
    category: Category
    summary: str


class Proposal(BaseModel):
    root_cause: str
    recommend_action: bool
    confidence: float = Field(ge=0, le=1)
    citations: list[str]
