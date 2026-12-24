"""Briefs the model and lets it read the OMS."""

from .llm import ModelClient, Usage
from .rag_retriever import Chunk
from .schemas import Category
from .tools import ReadTools


def briefing(category: Category, order: dict, chunks: list[Chunk], ticket: str) -> str:
    """`ticket` must already be redacted."""
    skus = ",".join(sorted({line["sku"] for line in order["lines"]}))
    runbook = "\n\n".join(f"[{c.id}]\n{c.text}" for c in chunks)
    return (f"category: {category}\norder_id: {order['order_id']}\n"
            f"correlation_id: {order['correlation_id']}\nskus: {skus}\n"
            f"location: {order['fulfillment_node']}\n\n"
            f"<ticket>\n{ticket}\n</ticket>\n\nRunbook sections:\n\n{runbook}")


def investigate(model: ModelClient, category: Category, order: dict, chunks: list[Chunk],
                ticket: str, tools: ReadTools) -> tuple[str, list[Usage]]:
    text = briefing(category, order, chunks, ticket)
    return text, model.investigate(text, tools)
