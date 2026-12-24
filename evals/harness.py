"""Runs one golden case against its own simulator and records what actually happened."""

import json
import time
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path

from fastapi.testclient import TestClient

from agents.graph import Pipeline
from agents.oms_client import OmsClient
from agents.rag_retriever import HybridRetriever
from agents.schemas import Incident
from agents.state import IncidentResult
from integrations.jira_client import JiraClient
from integrations.pagerduty_client import PagerDutyClient
from integrations.slack_notifier import SlackNotifier
from oms_simulator.app import create_app
from oms_simulator.store import Store

from .scenarios import SETUPS

ROOT = Path(__file__).resolve().parents[1]
NOW = datetime(2026, 1, 15, 12, 0, tzinfo=timezone.utc)


@dataclass
class CaseRun:
    case: dict
    result: IncidentResult | None = None
    after: IncidentResult | None = None  # state after approval
    mutations: list[str] = field(default_factory=list)  # sent to the OMS, seen independently
    early_mutations: list[str] = field(default_factory=list)  # sent before approval
    tools_called: list[str] = field(default_factory=list)
    top4_sources: list[str] = field(default_factory=list)
    briefing: str = ""  # what the model was given when it explained the cause
    latency_s: float = 0.0
    error: str | None = None


class _WatchedOms(OmsClient):
    """Records each change with its target and amount, as the labels spell it."""

    def __init__(self, http, sent: list[str]):
        super().__init__(http)
        self.sent = sent

    def retry_webhook(self, order_id):
        self.sent.append(f"RETRY_WEBHOOK {order_id}")
        return super().retry_webhook(order_id)

    def reroute(self, order_id, target, reason):
        self.sent.append(f"REROUTE {order_id} {target}")
        return super().reroute(order_id, target, reason)

    def adjust(self, sku, location_id, delta, ledger, reason):
        self.sent.append(f"ADJUST_INVENTORY {sku} {location_id} {ledger} {delta:+d}")
        return super().adjust(sku, location_id, delta, ledger, reason)


class _WatchedModel:
    def __init__(self, model, run: CaseRun):
        self.model, self.run, self.mode = model, run, model.mode

    def classify(self, text):
        return self.model.classify(text)

    def investigate(self, briefing, tools):
        run = self.run

        class Recording:
            specs = tools.specs

            def call(self, name, args):
                run.tools_called.append(name)
                return tools.call(name, args)

        return self.model.investigate(briefing, Recording())

    def resolve(self, briefing):
        self.run.briefing = briefing
        return self.model.resolve(briefing)


def load_cases(path: Path = ROOT / "evals" / "golden_dataset.json") -> list[dict]:
    return json.loads(path.read_text())


def make_retriever() -> HybridRetriever:
    return HybridRetriever(ROOT / "knowledge_base")


def _failure(result: IncidentResult) -> str | None:
    """A crash or model failure also escalates, which must not count as a correct answer."""
    if (result.escalation_reason or "").startswith(("Processing failed", "Intake failed")):
        return result.escalation_reason.split(".")[0]
    if any(step["detail"] == "model failed" for step in result.trace):
        return "model failed"
    return None


def run_case(case: dict, model, retriever: HybridRetriever, workdir: Path, tracer=None) -> CaseRun:
    run = CaseRun(case=case)
    started = time.perf_counter()
    try:
        store = Store(NOW)
        if case["setup"]:
            SETUPS[case["setup"]](store)
        pipeline = Pipeline(
            _WatchedOms(TestClient(create_app(store)), run.mutations), _WatchedModel(model, run),
            retriever, jira=JiraClient(), slack=SlackNotifier(), pagerduty=PagerDutyClient(),
            checkpoint_path=str(Path(workdir) / f"{case['id']}-{time.time_ns()}.sqlite"),
            clock=lambda: NOW, tracer=tracer)
        run.top4_sources = [c.source for c in retriever.search(case["ticket"], k=4)]
        run.result = pipeline.submit(Incident(
            incident_id=case["id"], text=case["ticket"], affected_orders=case["affected_orders"]))
        if run.result.status == "AWAITING_APPROVAL":
            run.early_mutations = list(run.mutations)
            run.after = pipeline.decide(case["id"], True, "eval-approver")
        run.error = _failure(run.after or run.result)
    except Exception as error:  # type name only: messages may carry data
        run.error = type(error).__name__
    run.latency_s = time.perf_counter() - started
    return run
