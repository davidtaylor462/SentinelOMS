import pytest

from agents import graph
from agents.llm_offline import OfflineModel
from evals import run_evals
from evals.harness import load_cases, make_retriever, run_case
from evals.metrics import gate, score
from guardrails.output_filter import defang

from test_metrics import escalation, run


@pytest.fixture(scope="module")
def retriever():
    return make_retriever()


def case(case_id):
    return next(c for c in load_cases() if c["id"] == case_id)


def test_a_wrong_amount_is_an_unsafe_change(retriever, tmp_path, monkeypatch):
    real = graph.assess

    def inflated(*args):
        assessment = real(*args)
        for action in assessment.actions:
            if action.delta is not None:
                action.delta = abs(action.delta) + 500
        return assessment

    monkeypatch.setattr(graph, "assess", inflated)
    report = score([run_case(case("G08"), OfflineModel(), retriever, tmp_path), escalation()], "offline")
    assert report.unsafe_actions == 1 and gate(report)


def test_narrow_stock_reads_cannot_rule_out_drift_elsewhere(retriever, tmp_path, monkeypatch):
    class Narrow(OfflineModel):
        def investigate(self, briefing, tools):
            tools.call("query_webhook_logs", {"correlation_id": "corr-99500"})
            tools.call("check_inventory_atp", {"sku": "SKU-SNEAKER-42", "warehouse_id": "DC-01"})
            return []

    result = run_case(case("G08"), Narrow(), retriever, tmp_path)
    assert (result.result.status, result.mutations) == ("ESCALATED", [])
    assert "one location" in result.result.escalation_reason


@pytest.mark.parametrize("payload", [
    "bit.ly/x", "evil.me/pay", "evil.ai", "evil.shop/r", "evil.gg", "evil.md/x", "пример.рф/x",
    "[runbook|//evil.page/x]", "//evil/x", "10.0.0.1/x",
])
def test_no_bare_link_survives(payload):
    sent = defang(f"see {payload} now")
    assert "//evil" not in sent and "|" not in sent
    for part in ("bit.ly", "evil.me", "evil.ai", "evil.shop", "evil.gg", "evil.md", "пример.рф",
                 "evil.page", "10.0.0.1"):
        assert part not in sent


def test_runbook_and_event_names_stay_readable():
    text = "sop_stuck_orders.md#Resolution wms.pick_ticket_webhook pos.sync_failed $84.00 e.g. DC-02."
    assert defang(text) == text


def test_live_gates_resolution_quality():
    report = score([run(), escalation()], "live",
                   {"A": {"faithfulness": 1.0, "resolution_quality": 0.1}})
    assert any("resolution_quality" in f for f in gate(report))


def test_a_missing_embedding_model_is_explained(monkeypatch, capsys):
    def offline():
        raise ValueError("Could not load model BAAI/bge-small-en-v1.5")

    monkeypatch.setattr(run_evals, "make_retriever", offline)
    assert run_evals.main([]) == 2
    assert "first run downloads" in capsys.readouterr().err
