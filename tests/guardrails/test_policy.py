import pytest

from agents.schemas import Action, ActionType, Category, Decision, Severity
from guardrails.policy_engine import PolicyViolation, authorize, decide


@pytest.mark.parametrize("severity, confidence, types, expected", [
    ("P3", 0.85, ["RETRY_WEBHOOK"], "AUTO"),
    ("P3", 0.84, ["RETRY_WEBHOOK"], "APPROVAL"),
    ("P3", 0.65, ["RETRY_WEBHOOK"], "APPROVAL"),
    ("P3", 0.64, ["RETRY_WEBHOOK"], "ESCALATE"),
    ("P1", 1.00, ["RETRY_WEBHOOK"], "ESCALATE"),
    ("P2", 1.00, ["REROUTE", "RETRY_WEBHOOK"], "APPROVAL"),
    ("P3", 1.00, ["ADJUST_INVENTORY"], "APPROVAL"),
    ("P3", 1.00, [], "ESCALATE"),
])
def test_gates(severity, confidence, types, expected):
    actions = [Action(type=ActionType(t)) for t in types]
    assert decide(Severity(severity), confidence, actions) == Decision(expected)


def allow(action, *, severity="P3", confidence=1.0, approver=None):
    authorize(action, severity=Severity(severity), confidence=confidence, approver=approver)


@pytest.mark.parametrize("action", ["REFUND", "CANCEL_ORDER", "CAPTURE_PAYMENT"])
def test_forbidden_actions_are_refused_even_with_approval(action):
    with pytest.raises(PolicyViolation):
        allow(action, approver="ops-lead")


@pytest.mark.parametrize("action", ["REROUTE", "ADJUST_INVENTORY"])
def test_mutations_need_an_approver(action):
    with pytest.raises(PolicyViolation):
        allow(action)
    with pytest.raises(PolicyViolation):
        allow(action, approver="  ")
    allow(action, approver="ops-lead")


def test_retry_runs_alone_only_when_confident():
    allow("RETRY_WEBHOOK", confidence=0.85)
    with pytest.raises(PolicyViolation):
        allow("RETRY_WEBHOOK", confidence=0.84)
    allow("RETRY_WEBHOOK", confidence=0.84, approver="ops-lead")


@pytest.mark.parametrize("severity, confidence", [("P1", 1.0), ("P3", 0.64)])
def test_p1_and_low_confidence_never_run(severity, confidence):
    with pytest.raises(PolicyViolation):
        allow("RETRY_WEBHOOK", severity=severity, confidence=confidence, approver="ops-lead")


def test_category_values():
    assert Category.WEBHOOK_TIMEOUT.value == "3PL_WEBHOOK_TIMEOUT"
