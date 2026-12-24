import json
from datetime import datetime, timezone
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from opentelemetry.sdk.trace.export import SpanExporter
from opentelemetry.sdk.trace.export.in_memory_span_exporter import InMemorySpanExporter
from opentelemetry.trace import StatusCode

from agents.graph import Pipeline
from agents.llm import ModelError, Usage
from agents.llm_offline import OfflineModel
from agents.oms_client import OmsClient
from agents.rag_retriever import HybridRetriever
from agents.schemas import Incident
from integrations.jira_client import JiraClient
from integrations.pagerduty_client import PagerDutyClient
from integrations.slack_notifier import SlackNotifier
from observability.pricing import cost_usd
from observability.tracer import Tracer, build_tracer
from oms_simulator.app import create_app
from oms_simulator.store import Store

NOW = datetime(2026, 1, 15, 12, 0, tzinfo=timezone.utc)
STUCK = "ORD-99421 stuck in ALLOCATED, webhook timeouts. Jordan Lee jordan@example.com is waiting"


@pytest.fixture(scope="module")
def runbooks():
    return HybridRetriever(Path(__file__).resolve().parents[2] / "knowledge_base")


@pytest.fixture
def store():
    return Store(NOW)


@pytest.fixture
def run(runbooks, store, tmp_path):
    spans = InMemorySpanExporter()

    def submit(text=STUCK, model=None, exporter=None):
        pipeline = Pipeline(
            OmsClient(TestClient(create_app(store))), model or OfflineModel(), runbooks,
            jira=JiraClient(), slack=SlackNotifier(), pagerduty=PagerDutyClient(),
            checkpoint_path=str(tmp_path / "c.sqlite"), clock=lambda: NOW,
            tracer=Tracer([exporter or spans]))
        return pipeline.submit(Incident(incident_id="i1", text=text)), pipeline

    class Spans:
        def __call__(self):
            return {s.name: s for s in spans.get_finished_spans()}

        def all(self):
            return spans.get_finished_spans()

    submit.spans = Spans()
    return submit


class Metered(OfflineModel):
    def __init__(self, model="claude-sonnet-5-6"):
        self.name = model

    def resolve(self, briefing):
        proposal, _ = super().resolve(briefing)
        return proposal, [Usage(self.name, 1000, 500)]


def test_each_node_and_tool_call_has_a_span(run):
    run()
    spans = run.spans()
    for name in ("node.classify", "node.retrieve", "node.investigate", "node.resolve", "node.perform",
                 "tool.get_order_lifecycle", "tool.query_webhook_logs", "action.RETRY_WEBHOOK"):
        assert name in spans, name
    assert spans["action.RETRY_WEBHOOK"].attributes["success"] is True
    assert spans["node.resolve"].attributes["decision"] == "AUTO"


def test_failed_retry_span_is_unsuccessful(run, store):
    store.failing_retries.add("ORD-99421")
    run()
    attributes = run.spans()["action.RETRY_WEBHOOK"].attributes
    assert (attributes["success"], attributes["error_code"]) == (False, "WEBHOOK_FAILED")


def test_model_tokens_and_cost_reach_the_result(run):
    result, _ = run(model=Metered())
    assert (result.input_tokens, result.output_tokens) == (1000, 500)
    assert result.cost_usd == pytest.approx(0.007)
    assert run.spans()["node.resolve"].attributes["cost_usd"] == pytest.approx(0.007)


def test_unknown_model_costs_none(run):
    result, _ = run(model=Metered("claude-mystery"))
    assert result.cost_usd is None and result.input_tokens == 1000
    assert cost_usd("claude-mystery", 1, 1) is None


def test_offline_costs_nothing_and_haiku_has_a_long_prompt_rate():
    assert cost_usd("offline", 0, 0) == 0
    assert cost_usd("claude-haiku-5-5", 200_000, 0) == pytest.approx(0.1)


def test_tokens_spent_before_a_failure_are_counted(run):
    class Fails(OfflineModel):
        def resolve(self, briefing):
            error = ModelError("refused")
            error.usage = [Usage("claude-sonnet-5-6", 1000, 500)]
            raise error

    result, _ = run(model=Fails())
    assert result.status == "ESCALATED" and result.cost_usd == pytest.approx(0.007)


def test_no_ticket_or_customer_text_in_spans(run):
    class Crash(OfflineModel):
        def resolve(self, briefing):
            raise RuntimeError("Jordan Lee jordan@example.com")

    run(model=Crash())
    dumped = json.dumps([(s.name, dict(s.attributes), s.status.description,
                          [dict(e.attributes) for e in s.events]) for s in run.spans().values()])
    for secret in ("Jordan", "jordan@", "stuck in", "waiting"):
        assert secret not in dumped, secret
    assert run.spans()["node.resolve"].status.status_code == StatusCode.ERROR


def test_crashing_exporter_does_not_fail_the_incident(run):
    class Down(SpanExporter):
        def export(self, spans):
            raise ConnectionError("collector down")

    result, _ = run(exporter=Down())
    assert result.status == "RESOLVED"


def test_approval_pause_is_not_an_error_span(run):
    result, _ = run("ORD-99730 pickup not staged, item not found")
    assert result.status == "AWAITING_APPROVAL"
    assert run.spans()["node.await_approval"].status.status_code != StatusCode.ERROR


def test_trace_file_has_one_line_per_span(tmp_path):
    path = tmp_path / "t.jsonl"
    with build_tracer({"SENTINEL_TRACE_FILE": str(path)}).span("node.x", incident_id="i1"):
        pass
    line = json.loads(path.read_text())
    assert line["name"] == "node.x" and line["attributes"] == {"incident_id": "i1"}
    assert line["duration_ms"] >= 0 and line["ok"] is True


def test_one_run_is_one_trace(run):
    result, pipeline = run("ORD-99730 pickup not staged, item not found")
    pipeline.decide("i1", True, "ops")
    spans = run.spans.all()
    roots = [s for s in spans if s.parent is None]
    assert [s.name for s in roots] == ["incident", "incident"]  # submit, then the decision
    assert {s.context.trace_id for s in spans} == {r.context.trace_id for r in roots}
    assert all(r.attributes["incident_id"] == "i1" for r in roots)
