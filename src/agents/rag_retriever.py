"""Hybrid (dense + BM25) search over the runbooks, one chunk per section."""

import re
from dataclasses import dataclass
from pathlib import Path

from qdrant_client import QdrantClient, models
from rank_bm25 import BM25Okapi

from .schemas import Category

EMBEDDING_MODEL = "BAAI/bge-small-en-v1.5"
_RRF_K = 60


@dataclass(frozen=True)
class Chunk:
    id: str
    source: str
    section: str
    category: str
    text: str


def _words(text: str) -> list[str]:
    return re.findall(r"[a-z0-9]+", text.lower())


def _load(kb_dir: Path) -> list[Chunk]:
    chunks = []
    for path in sorted(kb_dir.glob("*.md")):
        head, *sections = re.split(r"^## ", path.read_text(), flags=re.M)
        title = head.splitlines()[0].lstrip("# ")
        category = re.search(r"^Category: (\S+)$", head, re.M).group(1)
        for body in sections:
            section, _, text = body.partition("\n")
            # The title gives each section the context of its runbook.
            chunks.append(Chunk(f"{path.name}#{section}", path.name, section, category,
                                f"{title}\n{section}\n{text.strip()}"))
    return chunks


class HybridRetriever:
    def __init__(self, kb_dir: Path):
        from fastembed import TextEmbedding

        self.chunks = _load(kb_dir)
        self._bm25 = BM25Okapi([_words(c.text) for c in self.chunks])
        self._embedder = TextEmbedding(EMBEDDING_MODEL)
        vectors = list(self._embedder.embed([c.text for c in self.chunks]))
        self._store = QdrantClient(":memory:")
        self._store.create_collection("runbooks", vectors_config=models.VectorParams(
            size=len(vectors[0]), distance=models.Distance.COSINE))
        self._store.upsert("runbooks", [models.PointStruct(id=i, vector=v.tolist())
                                        for i, v in enumerate(vectors)])

    def search(self, query: str, k: int = 4, category: Category | None = None) -> list[Chunk]:
        query_vector = next(iter(self._embedder.query_embed(query))).tolist()
        dense = [p.id for p in self._store.query_points(
            "runbooks", query=query_vector, limit=len(self.chunks)).points]
        scores = self._bm25.get_scores(_words(query))
        sparse = sorted(range(len(self.chunks)), key=lambda i: -scores[i])

        fused: dict[int, float] = {}
        for ranking in (dense, sparse):
            for rank, index in enumerate(ranking):
                fused[index] = fused.get(index, 0.0) + 1 / (_RRF_K + rank + 1)
        ranked = [self.chunks[i] for i in sorted(fused, key=lambda i: -fused[i])]
        matching = [c for c in ranked if category and c.category == category]
        return (matching or ranked)[:k]
