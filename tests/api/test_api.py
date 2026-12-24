from datetime import datetime, timezone
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from agents.graph import Pipeline
from agents.llm_offline import OfflineModel
from agents.oms_client import OmsClient
from agents.rag_retriever import HybridRetriever
from api.app import create_app
from integrations.jira_client import JiraClient
from integrations.pagerduty_client import PagerDutyClient
from integrations.slack_notifier import SlackNotifier
from oms_simulator.app import create_app as create_oms
from oms_simulator.store import Store

NOW = datetime(2026, 1, 15, 12, 0, tzinfo=timezone.utc)
TICKET = {"incident_id": "i1", "text": "ORD-99730 pickup not staged, item not found"}


@pytest.fixture(scope="module")
def runbooks():
    return HybridRetriever(Path(__file__).resolve().parents[2] / "knowledge_base")


@pytest.fixture
def api(runbooks, tmp_path):
    pipeline = Pipeline(OmsClient(TestClient(create_oms(Store(NOW)))), OfflineModel(), runbooks,
                        jira=JiraClient(), slack=SlackNotifier(), pagerduty=PagerDutyClient(),
                        checkpoint_path=str(tmp_path / "c.sqlite"), clock=lambda: NOW)
    return TestClient(create_app(pipeline))


def test_submit_then_approve(api):
    created = api.post("/incidents", json=TICKET)
    assert (created.status_code, created.json()["status"]) == (201, "AWAITING_APPROVAL")
    assert api.get("/incidents/i1").json()["status"] == "AWAITING_APPROVAL"
    decided = api.post("/incidents/i1/decision", json={"approved": True, "approver": "ops-lead"})
    assert decided.json()["status"] == "RESOLVED"


def test_errors(api):
    missing = api.get("/incidents/nope")
    assert (missing.status_code, missing.json()["code"]) == (404, "UNKNOWN_INCIDENT")
    api.post("/incidents", json=TICKET)
    again = api.post("/incidents", json=TICKET)
    assert (again.status_code, again.json()["code"]) == (409, "DUPLICATE_INCIDENT")
    api.post("/incidents/i1/decision", json={"approved": False, "approver": "ops-lead"})
    late = api.post("/incidents/i1/decision", json={"approved": True, "approver": "ops-lead"})
    assert (late.status_code, late.json()["code"]) == (409, "NOT_AWAITING_APPROVAL")


def test_blank_approver_is_refused(api):
    api.post("/incidents", json=TICKET)
    response = api.post("/incidents/i1/decision", json={"approved": True, "approver": "  "})
    assert response.status_code == 422
