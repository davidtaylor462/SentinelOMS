"""Graph state (JSON-serializable only, no customer data) and the public result."""

import operator
from datetime import datetime
from typing import Annotated, TypedDict

from pydantic import BaseModel

from .schemas import Action


class State(TypedDict, total=False):
    incident_id: str
    text: str  # redacted
    order_id: str | None
    order: dict | None  # without the customer block
    affected_orders: int
    gate_reason: str | None  # set: go straight to a person
    category: str
    severity: str
    chunks: list[dict]
    briefing: str
    reads: list[dict]  # tool calls made, replayed after approval
    assessment: dict
    mode: str
    rating: float  # the model's own confidence
    in_flight: dict | None  # an action that has been started and not yet confirmed
    confidence: float
    decision: str
    root_cause: str
    citations: list[str]
    approver: str | None
    executed: list[dict]
    escalation_reason: str | None
    ticket: str | None
    status: str
    created_at: str
    evidence: str  # the redacted tool data the model saw
    processing_ms: Annotated[float, operator.add]  # node time, so approval waits are excluded
    trace: Annotated[list[dict], operator.add]
    usage: Annotated[list[dict], operator.add]  # model, input_tokens, output_tokens


class IncidentResult(BaseModel):
    incident_id: str
    status: str  # RESOLVED, AWAITING_APPROVAL or ESCALATED
    mode: str
    category: str
    severity: str
    confidence: float
    decision: str
    root_cause: str
    citations: list[str]
    actions: list[Action]
    executed: list[Action]
    escalation_reason: str | None
    ticket: str | None
    trace: list[dict]
    input_tokens: int
    output_tokens: int
    cost_usd: float | None  # None when a model's price is not known
    redacted_text: str = ""
    evidence: str = ""
    checks: list[dict] = []
    created_at: datetime | None = None
    processing_ms: float = 0.0
    approver: str | None = None
