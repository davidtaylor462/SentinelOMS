"""Hybrid (dense + BM25) search over the knowledge base, one chunk per section.

Runbooks (`sop_*.md`) say what to do. Post-mortems and policy documents are context, ranked apart so
they never crowd a runbook out.
"""

import re
import time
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


def _connect(url: str, attempts: int, delay: float) -> QdrantClient:
    """Waits for the server a bounded time. Never falls back to in-memory search."""
    client = QdrantClient(url=url, timeout=10)
    for attempt in range(1, attempts + 1):
        try:
            client.get_collections()
            return client
        except Exception as error:
            if attempt == attempts:
                raise RuntimeError(f"Could not reach Qdrant after {attempts} attempts: "
                                   f"{type(error).__name__}.") from None
            time.sleep(delay)


class HybridRetriever:
    def __init__(self, kb_dir: Path, qdrant_url: str | None = None, *, attempts: int = 15,
                 delay: float = 2):
        from fastembed import TextEmbedding

        self.chunks = _load(kb_dir)
        # Runbooks and other documents each get their own keyword statistics, so adding a
        # post-mortem cannot reorder the runbooks.
        self._groups = {}
        for runbooks in (True, False):
            members = [i for i, c in enumerate(self.chunks) if c.source.startswith("sop_") == runbooks]
            if members:
                self._groups[runbooks] = (
                    members, BM25Okapi([_words(self.chunks[i].text) for i in members]))
        self._embedder = TextEmbedding(EMBEDDING_MODEL)
        self._vectors = list(self._embedder.embed([c.text for c in self.chunks]))
        self._store = _connect(qdrant_url, attempts, delay) if qdrant_url else QdrantClient(":memory:")
        self._index()

    def _index(self) -> None:
        if self._store.collection_exists("runbooks"):  # rebuilt, so it matches the files
            self._store.delete_collection("runbooks")
        self._store.create_collection("runbooks", vectors_config=models.VectorParams(
            size=len(self._vectors[0]), distance=models.Distance.COSINE))
        self._store.upsert("runbooks", [models.PointStruct(id=i, vector=v.tolist())
                                        for i, v in enumerate(self._vectors)])

    def search(self, query: str, k: int = 4, category: Category | None = None) -> list[Chunk]:
        """Runbook sections, limited to the category's runbook when it has one."""
        ranked = self._rank(query, runbooks=True)
        matching = [c for c in ranked if category and c.category == category]
        return (matching or ranked)[:k]

    def _rank(self, query: str, *, runbooks: bool) -> list[Chunk]:
        if runbooks not in self._groups:
            return []
        members, bm25 = self._groups[runbooks]
        query_vector = next(iter(self._embedder.query_embed(query))).tolist()
        dense = self._nearest(query_vector)
        dense = [i for i in dense if i in set(members)]
        scores = dict(zip(members, bm25.get_scores(_words(query)), strict=True))
        sparse = sorted(members, key=lambda i: -scores[i])

        fused: dict[int, float] = {}
        for ranking in (dense, sparse):
            for rank, index in enumerate(ranking):
                fused[index] = fused.get(index, 0.0) + 1 / (_RRF_K + rank + 1)
        return [self.chunks[i] for i in sorted(fused, key=lambda i: -fused[i])]

    def _nearest(self, vector: list[float]) -> list[int]:
        def query():
            return [p.id for p in self._store.query_points(
                "runbooks", query=vector, limit=len(self.chunks)).points]

        try:
            return query()
        except Exception:
            if self._store.collection_exists("runbooks"):
                raise
            self._index()  # the server restarted without its data
            return query()

    def supporting(self, query: str, category: Category) -> list[Chunk]:
        """The best post-mortem and policy section for a category that has a runbook."""
        if not any(c.category == category for c in self.chunks):
            return []
        ranked = self._rank(query, runbooks=False)
        picks = (next((c for c in ranked if c.category == wanted), None) for wanted in (category, "ANY"))
        return [c for c in picks if c]
