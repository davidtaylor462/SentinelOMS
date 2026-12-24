"""A stand-in for `ui.client.Api` that records what the UI asked it to do."""

from pathlib import Path

from streamlit.testing.v1 import AppTest

from ui.client import ApiError

APP = str(Path(__file__).resolve().parents[2] / "ui" / "app.py")
HOSTILE = "[x](http://evil.example) <img src=x onerror=alert(1)> **evil**"
# Elements whose text Streamlit renders as Markdown.
MARKDOWN = ("markdown", "caption", "error", "warning", "info", "success", "title", "header",
            "subheader", "table")


def incident(**more):
    return {
        "incident_id": "ui-1", "status": "AWAITING_APPROVAL", "mode": "offline",
        "category": "BOPIS_SLA_RISK", "severity": "P2", "confidence": 0.95, "decision": "APPROVAL",
        "root_cause": "Phantom stock.", "citations": ["sop_bopis_sla_reroute.md#Resolution"],
        "actions": [{"type": "REROUTE", "order_id": "ORD-99730", "target_location_id": "DC-01"}],
        "executed": [], "escalation_reason": None, "ticket": None, "trace": [], "input_tokens": 0,
        "output_tokens": 0, "cost_usd": 0.0, "redacted_text": "ORD-99730 pickup for <NAME_1>",
        "evidence": "[{\"event\": \"store.pick_short\"}]",
        "checks": [{"name": "pick short logged", "passed": True, "required": True}],
        "created_at": "2026-01-15T12:00:00Z", "processing_ms": 40.0, "approver": None} | more


class FakeApi:
    def __init__(self, result=None, incidents=(), role=None, name=None):
        self.result = result or incident()
        self.rows, self.role, self.name = list(incidents), role, name
        self.submits, self.decisions, self.resets = [], [], 0
        self.down = self.stale = False
        self.cut_off = False

    def _check(self):
        if self.down:
            raise ApiError("connection refused")

    def me(self):
        self._check()
        return {"role": self.role, "name": self.name}

    def runbooks(self):
        return {"sop_bopis_sla_reroute.md#Resolution": "Reroute only after approval."}

    def submit_stream(self, ticket):
        self._check()
        repeated = ticket["incident_id"] in {t["incident_id"] for t in self.submits}
        self.submits.append(ticket)
        if repeated:
            raise ApiError("Incident already exists.", code="DUPLICATE_INCIDENT")
        if self.cut_off:
            raise ApiError("The answer was cut off.")
        yield {"step": {"node": "classify", "detail": self.result["category"], "ms": 3.0}}
        yield {"result": self.result}

    def incident(self, incident_id):
        return self.result | {"incident_id": incident_id}

    def incidents(self, status=None):
        self._check()
        return [r for r in self.rows if status is None or r["status"] == status]

    def decide(self, incident_id, approved, approver):
        if self.stale:
            raise ApiError("Incident ui-1 is not waiting for approval.", status=409)
        self.decisions.append((incident_id, approved, approver))
        return incident(status="RESOLVED")

    def reset_simulator(self):
        self.resets += 1


def start(api):
    at = AppTest.from_file(APP, default_timeout=30)
    at.session_state["api"] = api
    return at.run()


def rendered(at, kinds=MARKDOWN) -> str:
    return "\n".join(str(element.value) for kind in kinds for element in at.get(kind))


def plain(at) -> str:
    return rendered(at, ("text", "code"))
