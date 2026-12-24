"""Deterministic checks on what the OMS returned, and the actions that follow from them."""

from collections import Counter
from datetime import datetime

from pydantic import BaseModel

from .schemas import Action, ActionType, Category

_WEBHOOK = "wms.pick_ticket_webhook"


class Check(BaseModel):
    name: str
    passed: bool
    required: bool


class Assessment(BaseModel):
    checks: list[Check]
    actions: list[Action]
    escalate_after: bool
    escalate_reason: str | None

    @property
    def evidence_score(self) -> float:
        return sum(c.passed for c in self.checks) / len(self.checks) if self.checks else 0.0

    @property
    def required_passed(self) -> bool:
        return bool(self.checks) and all(c.passed for c in self.checks if c.required)


def _result(checks, actions=(), escalate_after=False, reason=None) -> Assessment:
    checks = [Check(name=n, passed=bool(p), required=r) for n, p, r in checks]
    failed = [c.name for c in checks if c.required and not c.passed]
    if not checks or failed:
        actions = []
        escalate_after = True
        reason = (f"Required checks failed: {', '.join(failed)}." if failed
                  else "No runbook action applies, or no evidence was gathered.")
    elif escalate_after and reason is None:
        reason = "A person has to finish this case."
    return Assessment(checks=checks, actions=list(actions), escalate_after=escalate_after,
                      escalate_reason=reason)


def assess(category: Category, order: dict, records: list[dict], now: datetime) -> Assessment:
    if not records:
        return _result([])
    logs = [e for r in records if r["tool"] == "query_webhook_logs" for e in r["result"]]
    ledgers = [r["result"] for r in records if r["tool"] == "get_payment_ledger"]
    stock = {(p["sku"], p["location_id"]): p
             for r in records if r["tool"] == "check_inventory_atp" for p in r["result"]}
    wanted = Counter()
    for line in order["lines"]:
        wanted[line["sku"]] += line["quantity"]
    node, order_id = order["fulfillment_node"], order["order_id"]
    here = {sku: stock.get((sku, node)) for sku in wanted}

    if category == Category.ORDER_STUCK:
        failures, recovered = [], False
        for entry in logs:
            if entry["event"] != _WEBHOOK:
                continue
            if entry["http_status"] in (502, 503, 504):
                failures.append(entry["http_status"])
                recovered = False
            elif entry["http_status"] == 200:
                recovered = True
        return _result(
            [("order is ALLOCATED", order["status"] == "ALLOCATED", True),
             ("webhook failed and has not recovered", failures and not recovered, True),
             ("reservation held at node",
              all(p and p["reserved"] >= wanted[s] and p["atp"] >= 0 for s, p in here.items()), True),
             ("every failure is a timeout", failures and set(failures) == {504}, False)],
            [Action(type=ActionType.RETRY_WEBHOOK, order_id=order_id)])

    if category == Category.INVENTORY_ATP_MISMATCH:
        short = [(s, p) for s, p in here.items() if p and p["atp"] < 0]
        drifted = [(s, p) for s, p in short if p["pos_on_hand"] != p["ecom_on_hand"]]
        actions = [Action(type=ActionType.ADJUST_INVENTORY, sku=sku, location_id=node, ledger=ledger,
                          delta=p["pos_on_hand"] - p[ledger])
                   for sku, p in drifted for ledger in ("on_hand", "ecom_on_hand")
                   if p["pos_on_hand"] != p[ledger]]
        elsewhere = {loc for (sku, loc), p in stock.items()
                     if sku in wanted and p["pos_on_hand"] != p["ecom_on_hand"]}
        scanned = {r["args"].get("sku") for r in records
                   if r["tool"] == "check_inventory_atp" and r["args"].get("warehouse_id") is None}
        oversold = any(p["pos_on_hand"] - p["reserved"] < 0 for _, p in drifted)
        return _result(
            [("ATP is negative at node", short, True),
             ("POS and e-commerce ledgers differ", drifted, True),
             ("drift is confirmed at one location only",
              len(elsewhere) <= 1 and set(wanted) <= scanned, True),
             ("sync failure logged", any(e["event"] == "pos.sync_failed" for e in logs), False)],
            actions, oversold, "Stock is still oversold after correction." if oversold else None)

    if category == Category.PAYMENT_CAPTURE_FAIL:
        return _result(
            [("a capture failed",
              any(c["status"] == "FAILED" for led in ledgers for c in led["captures"]), True),
             ("an authorization has expired",
              any(datetime.fromisoformat(a["expires_at"]) < now
                  for led in ledgers for a in led["authorizations"]), False)],
            escalate_after=True, reason="Payment actions belong to the Payments team.")

    if category == Category.BOPIS_SLA_RISK:
        locations = {loc for _, loc in stock if loc != node}
        covering = [loc for loc in locations
                    if all((sku, loc) in stock and stock[(sku, loc)]["atp"] >= n
                           for sku, n in wanted.items())]
        covering.sort(key=lambda loc: (not loc.startswith("STORE-"),
                                       -min(stock[(s, loc)]["atp"] for s in wanted), loc))
        actions = []
        if covering:
            actions = [Action(type=ActionType.REROUTE, order_id=order_id, target_location_id=covering[0]),
                       Action(type=ActionType.RETRY_WEBHOOK, order_id=order_id)]
            for sku, quantity in wanted.items():
                for ledger in ("on_hand", "ecom_on_hand"):
                    missing = min(quantity, here[sku][ledger]) if here[sku] else 0
                    if missing > 0:
                        actions.append(Action(type=ActionType.ADJUST_INVENTORY, sku=sku,
                                              location_id=node, ledger=ledger, delta=-missing))
        return _result(
            [("BOPIS order not yet picked up",
              order["fulfillment_type"] == "BOPIS" and order["status"] in ("ALLOCATED", "RELEASED"), True),
             ("pick short logged", any(e["event"] == "store.pick_short" for e in logs), True),
             ("another location covers every line", covering, True)],
            actions)

    return _result([])
