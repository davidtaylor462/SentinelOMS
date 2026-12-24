"""Scripted stand-in so the demo and tests run without an API key.

It proves the plumbing and the safety gates. It says nothing about model quality.
"""

import re

from .llm import ToolBox, Usage
from .schemas import Category, Classification, Proposal

_USAGE = [Usage("offline", 0, 0)]

# First match wins.
_RULES = [
    (Category.BOPIS_SLA_RISK, r"bopis|pick-?up|store pick|pick short|not staged"),
    (Category.PAYMENT_CAPTURE_FAIL, r"capture|payment|authori[sz]ation|auth expired"),
    (Category.INVENTORY_ATP_MISMATCH, r"\batp\b|inventory|stock count|oversold|drift"),
    (Category.ORDER_STUCK, r"stuck|not released|allocated"),
    (Category.WEBHOOK_TIMEOUT, r"webhook|timeout|\b504\b"),
]

_PLANS = {
    Category.ORDER_STUCK: ("order", "logs", "inventory"),
    Category.INVENTORY_ATP_MISMATCH: ("order", "inventory", "logs"),
    Category.PAYMENT_CAPTURE_FAIL: ("order", "payments", "logs"),
    Category.BOPIS_SLA_RISK: ("order", "logs", "inventory"),
}


def _field(briefing: str, name: str) -> str:
    match = re.search(rf"^{name}: (.*)$", briefing, re.M)
    return match.group(1).strip() if match else ""


class OfflineModel:
    mode = "offline"

    def classify(self, text: str) -> tuple[Classification, list[Usage]]:
        category = next((c for c, pattern in _RULES if re.search(pattern, text, re.I)), Category.UNKNOWN)
        return Classification(category=category, summary=text[:200]), _USAGE

    def investigate(self, briefing: str, tools: ToolBox) -> list[Usage]:
        category = _field(briefing, "category")
        for step in _PLANS.get(category, ("order", "logs")):
            if step == "order":
                tools.call("get_order_lifecycle", {"order_id": _field(briefing, "order_id")})
            elif step == "payments":
                tools.call("get_payment_ledger", {"order_id": _field(briefing, "order_id")})
            elif step == "logs":
                tools.call("query_webhook_logs", {"correlation_id": _field(briefing, "correlation_id")})
            else:
                for sku in _field(briefing, "skus").split(","):
                    tools.call("check_inventory_atp", {"sku": sku, "warehouse_id": None})
        return _USAGE

    def resolve(self, briefing: str) -> tuple[Proposal, list[Usage]]:
        category = _field(briefing, "category")
        proposal = Proposal(
            root_cause=f"Offline template: the evidence matches the {category} runbook "
                       f"for {_field(briefing, 'order_id')}.",
            recommend_action=True, confidence=0.95,
            citations=re.findall(r"^\[(\S+\.md#Resolution)\]$", briefing, re.M))
        return proposal, _USAGE
