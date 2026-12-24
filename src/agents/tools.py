"""The read-only tools the model may call, limited to the incident's own order."""

import json

from guardrails.injection_detector import detect_injection
from guardrails.pii_scrubber import Scrubber
from observability.tracer import Tracer

from .oms_client import OmsCallError, OmsClient


def _spec(name: str, description: str, **properties) -> dict:
    return {"name": name, "description": description, "strict": True, "input_schema": {
        "type": "object", "properties": properties, "required": list(properties),
        "additionalProperties": False}}


_STRING = {"type": "string"}
MAX_CALLS = 20  # per incident; a runbook needs about five

SPECS = [
    _spec("get_order_lifecycle", "Read the order: status, fulfillment node, lines, shipments and SLA.",
          order_id=_STRING),
    _spec("check_inventory_atp", "Read stock for a SKU. Pass warehouse_id null for every location.",
          sku=_STRING, warehouse_id={"type": ["string", "null"]}),
    _spec("get_payment_ledger", "Read payment authorizations and captures for the order.",
          order_id=_STRING),
    _spec("query_webhook_logs", "Read integration and event logs for the order's correlation ID.",
          correlation_id=_STRING),
]


def _strings(value):
    if isinstance(value, str):
        yield value
    elif isinstance(value, dict):
        for item in value.values():
            yield from _strings(item)
    elif isinstance(value, list):
        for item in value:
            yield from _strings(item)


_ORDER_FIELDS = ("order_id", "status", "fulfillment_type", "fulfillment_node", "correlation_id",
                 "total", "vip", "sla_due_at")


def project_order(order: dict) -> dict:
    """Only the fields the agent uses; anything else in an order may be unscreened free text."""
    return {k: order[k] for k in _ORDER_FIELDS} | {
        "lines": [{"sku": line["sku"], "quantity": line["quantity"]} for line in order["lines"]],
        "shipments": [{k: s[k] for k in ("shipment_id", "status", "amount")} for s in order.get("shipments", [])],
    }


class ReadTools:
    specs = SPECS

    def __init__(self, oms: OmsClient, scrubber: Scrubber, order: dict, tracer: Tracer | None = None):
        self.tracer = tracer or Tracer()
        self.oms = oms
        self.scrubber = scrubber
        self.order = order
        self.records: list[dict] = []  # raw results, for code only
        self.shown: list = []  # the redacted copies the model saw
        self.flags: list[str] = []
        self.unreachable = False
        self.calls = 0

    def call(self, name: str, args: dict) -> tuple[str, bool]:
        # The model chose `name`, so only known names may label a span.
        known = name if name in {s["name"] for s in self.specs} else "unknown"
        with self.tracer.span(f"tool.{known}") as span:
            content, is_error = self._call(name, args)
            span.set_attribute("success", not is_error)
            return content, is_error

    def _call(self, name: str, args: dict) -> tuple[str, bool]:
        self.calls += 1
        if self.calls > MAX_CALLS:
            return "Refused: tool call limit reached for this incident.", True
        skus = {line["sku"] for line in self.order["lines"]}
        order_id = self.order["order_id"]
        try:
            if name == "get_order_lifecycle" and args.get("order_id") == order_id:
                result = self.oms.order(order_id)
            elif name == "get_payment_ledger" and args.get("order_id") == order_id:
                result = self.oms.payments(order_id)
            elif name == "query_webhook_logs" and args.get("correlation_id") == self.order["correlation_id"]:
                result = self.oms.logs(self.order["correlation_id"])
            elif name == "check_inventory_atp" and args.get("sku") in skus:
                result = self.oms.inventory(args["sku"], args.get("warehouse_id"))
            else:
                return "Refused: only this incident's order, correlation ID and SKUs can be read.", True
        except OmsCallError as error:
            self.unreachable = self.unreachable or error.code == "UNREACHABLE"
            return f"Error: {error.code}", True

        self.records.append({"tool": name, "args": args, "result": result})
        for text in _strings(result):
            self.flags += [rule for rule in detect_injection(text) if rule not in self.flags]
        visible = project_order(result) if name == "get_order_lifecycle" else result
        self.shown.append(self.scrubber.redact_data(visible))
        return json.dumps(self.shown[-1]), False
