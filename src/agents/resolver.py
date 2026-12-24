"""Combines the model's proposal with the evidence checks."""

from .evidence import Assessment
from .rag_retriever import Chunk
from .schemas import Proposal


def confidence(assessment: Assessment, proposal: Proposal) -> float:
    if not assessment.required_passed:
        return 0.0
    return min(assessment.evidence_score, proposal.confidence)


def valid_citations(proposal: Proposal, chunks: list[Chunk]) -> list[str]:
    retrieved = {c.id for c in chunks}
    return [c for c in proposal.citations if c in retrieved]
