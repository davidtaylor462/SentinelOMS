"""Code, not the model, decides what may run."""

from agents.schemas import Action, ActionType, Decision, Severity

ESCALATE_BELOW = 0.65
AUTO_FROM = 0.85
_NEEDS_APPROVAL = {ActionType.REROUTE, ActionType.ADJUST_INVENTORY}


class PolicyViolation(Exception):
    pass


def decide(severity: Severity, confidence: float, actions: list[Action]) -> Decision:
    if severity == Severity.P1 or confidence < ESCALATE_BELOW or not actions:
        return Decision.ESCALATE
    if any(a.type in _NEEDS_APPROVAL for a in actions) or confidence < AUTO_FROM:
        return Decision.APPROVAL
    return Decision.AUTO


def authorize(action_type: str, *, severity: Severity, confidence: float, approver: str | None) -> None:
    """Raise unless this action may run now. Called immediately before every mutation."""
    if action_type not in set(ActionType):
        raise PolicyViolation(f"{action_type} is not an action the agent may perform.")
    action = Action(type=ActionType(action_type))
    decision = decide(severity, confidence, [action])
    if decision == Decision.ESCALATE:
        raise PolicyViolation(f"{action_type} may not run for {severity} at confidence {confidence:.2f}.")
    if decision == Decision.APPROVAL and not (approver and approver.strip()):
        raise PolicyViolation(f"{action_type} needs human approval.")
