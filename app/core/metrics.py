"""Prometheus metrics surface (M3).

Histograms + counters for the SLO-relevant pipelines: retrieval,
rerank, embeddings, ingestion stages, LLM token consumption. Mounted
at `/metrics` from `app/main.py` so any Prometheus scraper or k8s
ServiceMonitor can pull them.

Design choices:
  * Single registry (the default `prometheus_client` registry) so
    multiprocess workers don't fight over collisions; we expose them
    over HTTP which is fine for gunicorn-uvicorn-worker setups too
    — each worker has its own registry, the load balancer scrapes a
    healthy one. If we ever need multi-process aggregation we'd swap
    to `MultiProcessCollector`.
  * Histograms use buckets sized for OUR p95s (100ms-30s for retrieval,
    1s-5min for ingestion). Default buckets miss both ends.
  * Labels stay coarse — `tenant_id` would explode cardinality on a
    multi-tenant deployment. Use `provider` / `stage` / `outcome` only.

Usage:
    from app.core.metrics import (
        retrieval_latency,
        rerank_latency,
        embedding_latency,
        worker_stage_duration,
        worker_stage_outcome,
        llm_tokens_total,
    )

    with retrieval_latency.labels(provider="pgvector", outcome="ok").time():
        docs = retriever.search(...)
"""

from __future__ import annotations

import logging
import time
from contextlib import contextmanager
from typing import Iterator


logger = logging.getLogger(__name__)

# Soft-import prometheus_client so that a fresh checkout (where the new
# dependency isn't yet installed) still imports `app.core.metrics`. The
# real symbols win when the package is available; otherwise we expose
# no-op stand-ins so the rest of the codebase can call into metrics
# without try/except guards on every site.
try:
    from prometheus_client import (
        CONTENT_TYPE_LATEST,
        Counter,
        Histogram,
        generate_latest,
    )
    _METRICS_ENABLED = True
except ImportError:  # pragma: no cover
    _METRICS_ENABLED = False
    CONTENT_TYPE_LATEST = "text/plain; version=0.0.4; charset=utf-8"

    class _Noop:
        def __init__(self, *_args: object, **_kwargs: object) -> None:
            pass

        def labels(self, *_args: object, **_kwargs: object) -> "_Noop":
            return self

        def inc(self, *_args: object, **_kwargs: object) -> None:
            return None

        def observe(self, *_args: object, **_kwargs: object) -> None:
            return None

        def time(self):  # noqa: ANN201
            class _Ctx:
                def __enter__(self_inner) -> "_Ctx":  # noqa: N805
                    return self_inner

                def __exit__(self_inner, *_a: object) -> bool:  # noqa: N805
                    return False

            return _Ctx()

    def Counter(*_args: object, **_kwargs: object) -> _Noop:  # type: ignore[no-redef]
        return _Noop()

    def Histogram(*_args: object, **_kwargs: object) -> _Noop:  # type: ignore[no-redef]
        return _Noop()

    def generate_latest() -> bytes:  # type: ignore[no-redef]
        return b"# prometheus_client not installed\n"


# --- Retrieval -------------------------------------------------------------
# Buckets: 50ms .. 15s. p50 ~= 200ms, p95 ~= 2s on our test corpus; tails
# beyond 15s bucket as +Inf so we still see "very slow" without padding.
_RETRIEVAL_BUCKETS = (0.05, 0.1, 0.25, 0.5, 1.0, 2.0, 4.0, 8.0, 15.0)
retrieval_latency = Histogram(
    "retrieval_latency_seconds",
    "End-to-end retrieval latency (dense + sparse + merge).",
    labelnames=("provider", "outcome"),
    buckets=_RETRIEVAL_BUCKETS,
)
rerank_latency = Histogram(
    "rerank_latency_seconds",
    "Reranker scoring latency over the candidate set.",
    labelnames=("execution_mode", "outcome"),
    buckets=_RETRIEVAL_BUCKETS,
)
embedding_latency = Histogram(
    "embedding_latency_seconds",
    "Embedding model latency for query OR ingest batch.",
    labelnames=("path", "outcome"),  # path: query | ingest
    buckets=_RETRIEVAL_BUCKETS,
)

# --- Ingestion worker ------------------------------------------------------
# Buckets: 250ms .. 600s. Stages range from sub-second (raw) to multi-minute
# (dense_assets on a large PDF).
_WORKER_BUCKETS = (0.25, 1.0, 5.0, 15.0, 30.0, 60.0, 120.0, 300.0, 600.0)
worker_stage_duration = Histogram(
    "worker_stage_duration_seconds",
    "Time spent in each ingestion-pipeline stage.",
    labelnames=("stage", "outcome"),
    buckets=_WORKER_BUCKETS,
)
worker_stage_outcome = Counter(
    "worker_stage_outcome_total",
    "Count of ingestion stage outcomes (ok / failure / cancelled).",
    labelnames=("stage", "outcome"),
)

# --- LLM cost --------------------------------------------------------------
llm_tokens_total = Counter(
    "llm_tokens_total",
    "LLM token consumption split by provider/model and direction.",
    labelnames=("provider", "model", "direction"),  # direction: prompt | completion
)
llm_calls_total = Counter(
    "llm_calls_total",
    "LLM call count by provider/model and outcome.",
    labelnames=("provider", "model", "outcome"),
)

# --- Vector backend --------------------------------------------------------
vector_breaker_state = Counter(
    "vector_breaker_transition_total",
    "Circuit-breaker state transitions for vector backends.",
    labelnames=("provider", "from_state", "to_state"),
)


@contextmanager
def time_histogram(histogram: Histogram, **labels: str) -> Iterator[dict]:
    """Convenience timer that ALWAYS records, with success/failure label flip.

    Yields a dict the caller can mutate (e.g. set `["outcome"] = "error"`)
    so a single context covers both happy + sad path. The `outcome` label
    is required on the histogram.
    """
    state = {"outcome": labels.pop("outcome", "ok")}
    start = time.perf_counter()
    try:
        yield state
    except Exception:
        state["outcome"] = "error"
        raise
    finally:
        elapsed = time.perf_counter() - start
        try:
            histogram.labels(**{**labels, "outcome": state["outcome"]}).observe(elapsed)
        except Exception:
            # Telemetry errors are never fatal.
            logger.debug("metrics.observe_failed", exc_info=True)


def render_metrics() -> tuple[bytes, str]:
    """Render current registry as Prometheus text exposition format."""
    return generate_latest(), CONTENT_TYPE_LATEST
