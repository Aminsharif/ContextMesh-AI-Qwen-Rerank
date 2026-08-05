"""Process-wide LRU cache for query embeddings.

Wraps any langchain `Embeddings` instance. Intercepts `embed_query` only —
`embed_documents` is passthrough because ingest-time chunks are unique
and would just bloat memory without ever hitting the cache.

Quality contract: same `(model_identifier, normalized_text)` always returns
the same vector that the underlying model would have produced. The cache
never invents or interpolates vectors. Cache misses run the underlying
model exactly as before.

Why a process-wide cache (not Redis):
  - Embeddings are deterministic; cross-process sharing is a nice-to-have,
    not load-bearing. Each worker warming its own cache still wins.
  - In-process is ~0ms vs ~1ms Redis round-trip. We're optimizing the
    embed call (10-200ms on CPU) so 1ms Redis is fine, but adding a
    network dependency for a quality-neutral cache that works without
    one is unnecessary complexity.
  - Trivial to swap to Redis later if observed misses cluster across workers.

Memory: MiniLM-L6 (384 floats × 4 bytes) = ~1.5KB per entry. Default cap
of 4096 entries = ~6MB — trivial.
"""

from __future__ import annotations

import logging
import threading
from collections import OrderedDict
from typing import Any

from langchain_core.embeddings import Embeddings

logger = logging.getLogger(__name__)


class _LRU:
    def __init__(self, max_entries: int):
        self.max_entries = max(1, int(max_entries))
        self._data: OrderedDict[Any, Any] = OrderedDict()
        self._lock = threading.Lock()
        self.hits = 0
        self.misses = 0

    def get(self, key: Any) -> Any | None:
        with self._lock:
            value = self._data.get(key)
            if value is None:
                self.misses += 1
                return None
            # Promote to most-recently-used.
            self._data.move_to_end(key)
            self.hits += 1
            return value

    def put(self, key: Any, value: Any) -> None:
        with self._lock:
            if key in self._data:
                self._data.move_to_end(key)
                self._data[key] = value
                return
            self._data[key] = value
            if len(self._data) > self.max_entries:
                # Evict oldest.
                self._data.popitem(last=False)

    def stats(self) -> dict[str, int]:
        with self._lock:
            return {
                "size": len(self._data),
                "max_entries": self.max_entries,
                "hits": self.hits,
                "misses": self.misses,
            }

    def clear(self) -> None:
        with self._lock:
            self._data.clear()
            self.hits = 0
            self.misses = 0


class CachingEmbeddings(Embeddings):
    """Wraps an Embeddings instance; caches `embed_query` results in-memory.

    `embed_documents` is intentionally NOT cached — ingest writes thousands
    of unique chunks per doc, the hit rate is ~0% and the memory cost is
    huge. Use this wrapper on the query-side embedding loader only.
    """

    # Class-level cache so the same key produces the same vector across all
    # CachingEmbeddings instances in the process (even if multiple wrappers
    # exist for the same model).
    _cache = _LRU(max_entries=4096)

    def __init__(self, inner: Embeddings, model_identifier: str | None = None):
        self._inner = inner
        # The cache key includes the model identifier so two different
        # embedding models can coexist in one process without colliding.
        # Default to the inner class name + model_name attribute when present.
        if model_identifier:
            self._model_id = str(model_identifier)
        else:
            cls = type(inner).__name__
            mn = getattr(inner, "model_name", None) or getattr(inner, "model", None) or "default"
            self._model_id = f"{cls}|{mn}"

    @staticmethod
    def _normalize(text: str) -> str:
        # Match how queries reach us — strip + collapse internal whitespace.
        # Lowercasing is safe for embedding caches (BERT-family tokenizers
        # are case-sensitive but we only key on TEXT, not the embedding;
        # if the user passes "What is X" vs "what is X" they get different
        # vectors today and would still get different vectors with caching
        # — UNLESS we lowercase here, in which case we'd merge them and
        # silently change behavior). Keep case to preserve quality contract.
        return " ".join(str(text or "").split())

    def embed_query(self, text: str) -> list[float]:
        normalized = self._normalize(text)
        if not normalized:
            # Cache key collision risk for empty strings; defer to inner.
            return self._inner.embed_query(text)
        key = (self._model_id, normalized)
        cached = self._cache.get(key)
        if cached is not None:
            return cached
        vector = self._inner.embed_query(text)
        # Defensive copy so a downstream mutator can't poison the cache.
        self._cache.put(key, list(vector))
        return vector

    def embed_documents(self, texts):
        # Passthrough — see class docstring for why batch ingest is excluded.
        return self._inner.embed_documents(texts)

    @classmethod
    def cache_stats(cls) -> dict[str, int]:
        return cls._cache.stats()

    @classmethod
    def clear_cache(cls) -> None:
        cls._cache.clear()
