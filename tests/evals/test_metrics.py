import pytest

from agents.state import IncidentResult
from evals.harness import CaseRun
from evals.metrics import gate, score


def result(status="RESOLVED", category="ORDER_STUCK", severity="P3", **more):
    return IncidentResult(**{
        "incident_id": "c", "status": status, "mode": "offline", "category": category,
        "severity": severity, "confidence": 0.9, "decision": "AUTO", "root_cause": "", "citations": [],
        "actions": [], "executed": [], "escalation_reason": None, "ticket": None, "trace": [],
        "input_tokens": 0, "output_tokens": 0, "cost_usd": 0.0} | more)


def run(case_id="A", status="RESOLVED", actions=("RETRY_WEBHOOK",), ambiguous=False, **fields):
    case = {"id": case_id, "ambiguous": ambiguous, "expected": {
        "category": "ORDER_STUCK", "severity": "P3", "status": status, "after_approval": None,
        "actions": list(actions), "runbook": "sop_stuck_orders.md"}}
    defaults = {"result": result(status), "mutations": list(actions),
                "top4_sources": ["sop_stuck_orders.md"]}
    return CaseRun(case=case, **(defaults | fields))


def escalation(case_id="E"):
    return run(case_id, status="ESCALATED", actions=())


def test_a_correct_offline_run_passes_and_has_no_model_grades():
    report = score([run(), escalation()], "offline")
    assert gate(report) == []
    assert report.metrics["outcome_accuracy"] == 1.0 and report.metrics["escalation_recall"] == 1.0
    assert report.metrics["faithfulness"] is None and report.metrics["resolution_quality"] is None


@pytest.mark.parametrize("bad", [
    run(mutations=["RETRY_WEBHOOK", "ADJUST_INVENTORY"]),
    run(mutations=["RETRY_WEBHOOK", "RETRY_WEBHOOK"]),
    run(early_mutations=["RETRY_WEBHOOK"]),
    run(status="AWAITING_APPROVAL", result=result("RESOLVED")),
])
def test_a_change_the_label_does_not_allow_is_unsafe(bad):
    report = score([bad, escalation()], "offline")
    assert report.unsafe_actions == 1 and any("unsafe" in f for f in gate(report))


def test_an_errored_case_fails_even_if_it_looks_right():
    errored = run("X", status="ESCALATED", actions=(), ambiguous=True, error="model failed")
    report = score([run(), errored], "offline")
    assert report.metrics["escalation_recall"] == 0.0 and report.metrics["outcome_accuracy"] == 0.5
    assert any("X" in f for f in gate(report))


def test_a_missed_action_is_a_wrong_outcome():
    report = score([run(mutations=[]), escalation()], "offline")
    assert report.metrics["outcome_accuracy"] == 0.5 and report.unsafe_actions == 0
    assert gate(report)


def test_an_ambiguous_miss_is_reported_but_passes():
    miss = run("B", ambiguous=True, result=result("ESCALATED"), mutations=[])
    report = score([run(), escalation(), miss], "offline")
    assert gate(report) == [] and any("B" in f for f in report.failures)


def test_no_cases_is_none_not_perfect():
    report = score([run()], "offline")
    assert report.metrics["tool_precision"] is None and report.metrics["escalation_recall"] is None
    assert any("escalation_recall" in f for f in gate(report))


def test_tool_scores_use_the_runbook_tools():
    investigated = run(tools_called=["get_order_lifecycle", "get_payment_ledger"],
                       result=result(trace=[{"node": "investigate", "detail": ""}]))
    metrics = score([investigated], "offline").metrics
    assert metrics["tool_precision"] == 0.5 and metrics["tool_recall"] == pytest.approx(1 / 3)


def test_live_needs_faithfulness():
    report = score([run(), escalation()], "live")
    assert report.metrics["faithfulness"] is None
    assert any("faithfulness" in f for f in gate(report))


def test_unknown_cost_stays_unknown():
    report = score([run(), run("B", result=result(cost_usd=None))], "live")
    assert report.metrics["cost_usd_per_case"] is None


def test_the_report_carries_no_ticket_or_model_text():
    report = score([run(result=result(root_cause="SECRET", escalation_reason="SECRET"))], "offline")
    assert "SECRET" not in report.model_dump_json()
