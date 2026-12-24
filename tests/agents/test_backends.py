"""Postgres and Qdrant server support. Server tests run when their URL is set:

SENTINEL_TEST_DATABASE_URL=postgresql://... SENTINEL_TEST_QDRANT_URL=http://... uv run pytest
"""

import os
import uuid

import pytest
from conftest import KNOWLEDGE_BASE

from agents.checkpoints import postgres_checkpointer
from agents.graph import Pipeline
from agents.llm_offline import OfflineModel
from agents.rag_retriever import HybridRetriever
from agents.schemas import Category, Incident
from integrations.jira_client import JiraClient
from integrations.pagerduty_client import PagerDutyClient
from integrations.slack_notifier import SlackNotifier

DATABASE = os.environ.get("SENTINEL_TEST_DATABASE_URL")
QDRANT = os.environ.get("SENTINEL_TEST_QDRANT_URL")
QUERIES = {
    Category.ORDER_STUCK: ("webhook 504 order stuck in allocated", "sop_stuck_orders.md",
                           "postmortem_webhook_outage.md"),
    Category.INVENTORY_ATP_MISMATCH: ("negative ATP POS and online disagree",
                                      "sop_inventory_atp_drift.md", "postmortem_inventory_drift.md"),
    Category.PAYMENT_CAPTURE_FAIL: ("capture failed on second shipment",
                                    "sop_payment_split_shipment.md", "postmortem_auth_expiry.md"),
    Category.BOPIS_SLA_RISK: ("pickup order not staged", "sop_bopis_sla_reroute.md",
                              "postmortem_bopis_pick_short.md"),
}


@pytest.mark.parametrize("category", list(QUERIES))
def test_each_category_gets_its_runbook_and_supporting_documents(retriever, category):
    query, runbook, postmortem = QUERIES[category]
    runbooks = retriever.search(query, k=6, category=category)
    assert {c.source for c in runbooks} == {runbook}
    assert f"{runbook}#Resolution" in [c.id for c in runbooks]
    assert [c.source for c in retriever.supporting(query, category)] == [postmortem, "sla_policy.md"]


def test_no_category_means_no_supporting_documents(retriever):
    assert retriever.supporting("anything", Category.UNKNOWN) == []


def test_postmortems_say_they_are_fictional():
    for path in KNOWLEDGE_BASE.glob("postmortem_*.md"):
        assert "fictional" in path.read_text()


def test_an_unreachable_database_fails_without_showing_the_password():
    with pytest.raises(RuntimeError) as error:
        postgres_checkpointer("postgresql://app:hunter2@127.0.0.1:1/x", attempts=2, delay=0,
                              timeout=1)
    assert "2 attempts" in str(error.value) and "hunter2" not in str(error.value)


def test_an_unreachable_qdrant_fails_instead_of_using_memory():
    with pytest.raises(RuntimeError, match="Qdrant"):
        HybridRetriever(KNOWLEDGE_BASE, qdrant_url="http://127.0.0.1:1", attempts=2, delay=0)


@pytest.mark.skipif(not DATABASE, reason="SENTINEL_TEST_DATABASE_URL not set")
def test_a_waiting_incident_survives_a_restart_on_postgres(oms, retriever, now, tmp_path):
    def build():
        return Pipeline(oms, OfflineModel(), retriever, jira=JiraClient(), slack=SlackNotifier(),
                        pagerduty=PagerDutyClient(), checkpoint_path=str(tmp_path / "unused"),
                        checkpointer=postgres_checkpointer(DATABASE), clock=lambda: now)

    incident_id = f"pg-{uuid.uuid4().hex[:8]}"
    waiting = build().submit(Incident(incident_id=incident_id,
                                      text="ORD-99730 pickup not staged, item not found"))
    assert waiting.status == "AWAITING_APPROVAL"
    restarted = build()
    assert incident_id in [r.incident_id for r in restarted.list("AWAITING_APPROVAL")]
    assert restarted.decide(incident_id, True, "ops").status == "RESOLVED"
    assert not (tmp_path / "unused").exists()


@pytest.mark.skipif(not QDRANT, reason="SENTINEL_TEST_QDRANT_URL not set")
def test_qdrant_server_ranks_like_memory(retriever):
    remote = HybridRetriever(KNOWLEDGE_BASE, qdrant_url=QDRANT)
    for query, *_ in QUERIES.values():
        assert [c.id for c in remote.search(query)] == [c.id for c in retriever.search(query)]
    HybridRetriever(KNOWLEDGE_BASE, qdrant_url=QDRANT)  # a restart rebuilds the collection


def test_a_search_rebuilds_a_collection_the_server_has_lost():
    retriever = HybridRetriever(KNOWLEDGE_BASE)
    before = [c.id for c in retriever.search("pickup not staged")]
    retriever._store.delete_collection("runbooks")
    assert [c.id for c in retriever.search("pickup not staged")] == before
