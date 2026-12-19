import json
import logging
import threading
from collections.abc import Callable
from pathlib import Path
from typing import Literal, NamedTuple

import faiss
import numpy as np
from langchain_core.documents import Document
from langchain_core.embeddings import Embeddings
from rank_bm25 import BM25Okapi

from app.rag.documents import fingerprint, to_document
from app.rag.hybrid import rrf, tokenize

logger = logging.getLogger(__name__)

Allowed = Callable[[dict], bool] | None


class IndexNotReady(RuntimeError):
    pass


class SearchResult(NamedTuple):
    hits: list[tuple[int, float]]
    mode: Literal["hybrid", "bm25-only", "dense-only"]


class _Snapshot(NamedTuple):
    vectors: faiss.Index
    docs: list[Document]
    bm25: BM25Okapi


def _unit_matrix(vectors: list[list[float]]) -> np.ndarray:
    matrix = np.asarray(vectors, dtype="float32")
    faiss.normalize_L2(matrix)
    return matrix


class MenuIndex:
    """Hybrid menu index: FAISS inner-product search over unit vectors plus BM25, fused with Reciprocal Rank Fusion."""

    def __init__(
        self,
        embeddings: Embeddings,
        index_dir: str,
        embedding_id: str = "",
        k_rrf: int = 60,
        weights: tuple[float, float] = (1.0, 1.0),
    ):
        self._embeddings = embeddings
        self._dir = Path(index_dir)
        self._embedding_id = embedding_id
        self._k_rrf = k_rrf
        self._weights = list(weights)
        self._snap: _Snapshot | None = None
        self._fingerprint: str | None = None
        self._lock = threading.Lock()

    @property
    def ready(self) -> bool:
        return self._snap is not None

    @property
    def size(self) -> int:
        return self._snap.vectors.ntotal if self._snap else 0

    @property
    def current_fingerprint(self) -> str | None:
        return self._fingerprint if self._snap else None

    def fingerprint(self, foods: list[dict]) -> str:
        return fingerprint(foods, self._embedding_id)

    def _install(self, vectors: faiss.Index | None, docs: list[Document], fp: str | None) -> None:
        snap = _Snapshot(vectors, docs, BM25Okapi([tokenize(d.page_content) for d in docs])) if vectors else None
        with self._lock:
            self._snap, self._fingerprint = snap, fp

    def build(self, foods: list[dict]) -> None:
        docs = [to_document(food) for food in foods]
        vectors = None
        if docs:
            matrix = _unit_matrix(self._embeddings.embed_documents([d.page_content for d in docs]))
            vectors = faiss.IndexFlatIP(matrix.shape[1])
            vectors.add(matrix)
        self._install(vectors, docs, self.fingerprint(foods))
        if vectors:
            self._dir.mkdir(parents=True, exist_ok=True)
            faiss.write_index(vectors, str(self._dir / "menu.faiss"))
            payload = [{"page_content": d.page_content, "metadata": d.metadata} for d in docs]
            (self._dir / "docs.json").write_text(json.dumps(payload), encoding="utf-8")
            (self._dir / "fingerprint").write_text(self.fingerprint(foods))

    def load(self, expected_fingerprint: str) -> bool:
        marker = self._dir / "fingerprint"
        if not marker.exists() or marker.read_text() != expected_fingerprint:
            return False
        try:
            vectors = faiss.read_index(str(self._dir / "menu.faiss"))
            docs = [Document(**item) for item in json.loads((self._dir / "docs.json").read_text(encoding="utf-8"))]
        except (OSError, RuntimeError, ValueError) as exc:
            logger.warning("Saved index unreadable, rebuilding: %s", exc)
            return False
        self._install(vectors, docs, expected_fingerprint)
        return True

    def _current(self) -> _Snapshot:
        snap = self._snap
        if snap is None:
            raise IndexNotReady("Menu index is not ready")
        return snap

    def _keyword_ranking(self, query: str, limit: int, allowed: Allowed) -> list[int]:
        snap = self._current()
        tokens = tokenize(query)
        if not tokens:
            return []
        scored = zip(snap.bm25.get_scores(tokens), snap.docs, strict=True)
        hits = [(s, d) for s, d in scored if s > 0 and (allowed is None or allowed(d.metadata))]
        hits.sort(key=lambda hit: -hit[0])
        return [d.metadata["food_id"] for _, d in hits[:limit]]

    def _dense_ranking(self, query: str, limit: int, allowed: Allowed) -> list[int]:
        snap = self._current()
        query_vector = _unit_matrix([self._embeddings.embed_query(query)])
        # Exact search over the whole menu, then filter: the menu is small enough that this stays sub-millisecond
        _, positions = snap.vectors.search(query_vector, snap.vectors.ntotal)
        ranked = (snap.docs[i] for i in positions[0] if i >= 0)
        return [d.metadata["food_id"] for d in ranked if allowed is None or allowed(d.metadata)][:limit]

    def search(self, query: str, k: int, allowed: Allowed = None) -> SearchResult:
        fetch = max(k * 5, 50)
        keyword = self._keyword_ranking(query, fetch, allowed)
        if not tokenize(query):
            return SearchResult(rrf([self._dense_ranking(query, fetch, allowed)], self._k_rrf)[:k], "dense-only")
        try:
            dense = self._dense_ranking(query, fetch, allowed)
        except Exception as exc:
            logger.warning("Query embedding failed, using BM25 only: %s", exc)
            return SearchResult(rrf([keyword], self._k_rrf)[:k], "bm25-only")
        return SearchResult(rrf([keyword, dense], self._k_rrf, self._weights)[:k], "hybrid")
