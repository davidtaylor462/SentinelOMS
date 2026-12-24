import pytest

from agents.evidence import Assessment, Check
from agents.rag_retriever import Chunk
from agents.resolver import confidence, valid_citations
from agents.schemas import Proposal
from integrations.jira_client import JiraClient


def proposal(value=0.9, citations=()):
    return Proposal(root_cause="r", recommend_action=True, confidence=value, citations=list(citations))


def assessment(*checks):
    return Assessment(checks=[Check(name="c", passed=p, required=r) for p, r in checks],
                      actions=[], escalate_after=False, escalate_reason=None)


@pytest.mark.parametrize("checks, rating, expected", [
    ([(True, True), (True, False)], 0.9, 0.9),
    ([(True, True), (True, True), (True, True), (False, False)], 0.9, 0.75),
    ([(False, True), (True, False)], 1.0, 0.0),
])
def test_confidence(checks, rating, expected):
    assert confidence(assessment(*checks), proposal(rating)) == expected


def test_invented_citations_are_dropped():
    chunks = [Chunk("a.md#Resolution", "a.md", "Resolution", "X", "t")]
    assert valid_citations(proposal(citations=["a.md#Resolution", "made.md#Up"]), chunks) == ["a.md#Resolution"]


def test_jira_numbers_tickets_and_records_them():
    jira = JiraClient()
    assert [jira.create_ticket("a", {}), jira.create_ticket("b", {})] == ["OMS-1", "OMS-2"]
    assert [t["summary"] for t in jira.sent] == ["a", "b"]
