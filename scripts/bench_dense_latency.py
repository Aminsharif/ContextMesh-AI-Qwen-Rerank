"""
Benchmark the dense (HNSW) retrieval path against representative queries.

Compares two paths against the same partitioned table:
  - FAST: PgVectorRepository._query_dense_partitioned (Phase B3 SQL with
          top-level tenant_id WHERE — planner prunes to ONE partition).
  - SLOW: LangChain PGVector.similarity_search (cmetadata->>'tenant_id'
          filter — planner cannot prune, Append-walks ALL 16 partitions).

Both run end-to-end through PgVectorRepository.query_dense(); we toggle the
fast-path eligibility check to force each. Same query embeddings, same
filter set, same top_k — the only thing that changes is whether the SQL
gets to use partition pruning.

Usage:
    PYTHONPATH=. venv/python.exe scripts/bench_dense_latency.py
"""
import os
import time
import statistics

from dotenv import load_dotenv

load_dotenv()

from app.core.config import get_settings
from app.core.database import SessionLocal
from app.ingest.embeddings import get_embeddings_model
from app.repositories.vector_repository import PgVectorRepository, DenseQueryRequest


TENANT_ID = os.getenv("BENCH_TENANT_ID", "d4f8a53d-41e8-45d6-8223-b9015b11940c")
TOP_K = int(os.getenv("BENCH_TOP_K", "8"))
ITERATIONS = int(os.getenv("BENCH_ITERATIONS", "5"))

QUERIES = [
    "what is amin sharif phone number",
    "What is Amin Sharif's mother tongue",
    "what is the conclusion of the large language models paper",
    "how do transformers handle long context",
    "summarize the survey on retrieval augmented generation",
]


def _bench_one(repo, query, filters, iterations):
    samples_ms = []
    last_count = 0
    for _ in range(iterations):
        t0 = time.perf_counter()
        results = repo.query_dense(DenseQueryRequest(
            query_text=query, top_k=TOP_K, filters=filters,
        ))
        samples_ms.append((time.perf_counter() - t0) * 1000)
        last_count = len(results)
    return samples_ms, last_count


def bench():
    settings = get_settings()
    db = SessionLocal()
    try:
        em = get_embeddings_model(db)
    finally:
        db.close()

    repo = PgVectorRepository(
        connection_string=settings.PGVECTOR_CONNECTION_STRING,
        collection_name=settings.PGVECTOR_COLLECTION_NAME,
        embedding=em,
    )

    flat_filter = {
        "tenant_id": {"$in": [TENANT_ID]},
        "user_id":   {"$in": [TENANT_ID]},
    }

    # warmup (one query, both paths) — primes the connection pool, the
    # PGVector lazy table reflection, and the HNSW page cache so the timed
    # samples reflect steady-state cost.
    repo.query_dense(DenseQueryRequest(query_text=QUERIES[0], top_k=TOP_K, filters=flat_filter))

    # Toggle the fast-path eligibility check so we can force the slow
    # LangChain fallback through the SAME repository. We restore it after.
    original_check = PgVectorRepository._can_use_fast_dense_path

    print(f"tenant={TENANT_ID}  collection={settings.PGVECTOR_COLLECTION_NAME}  top_k={TOP_K}  iterations={ITERATIONS}")
    print()
    header = f"{'query':60s}  {'mode':5s}  {'p50':>7s}  {'p95':>7s}  {'min':>6s}  {'max':>6s}  {'hits':>5s}"
    print(header)
    print("-" * len(header))

    for q in QUERIES:
        # FAST: B3 partition-pruning path
        PgVectorRepository._can_use_fast_dense_path = staticmethod(lambda f: True)
        fast_samples, fast_hits = _bench_one(repo, q, flat_filter, ITERATIONS)

        # SLOW: LangChain similarity_search path (Append over 16 partitions)
        PgVectorRepository._can_use_fast_dense_path = staticmethod(lambda f: False)
        slow_samples, slow_hits = _bench_one(repo, q, flat_filter, ITERATIONS)

        q_repr = repr(q)[:60]
        for label, samples, hits in (("FAST", fast_samples, fast_hits), ("SLOW", slow_samples, slow_hits)):
            p50 = statistics.median(samples)
            p95 = sorted(samples)[max(0, int(0.95 * len(samples)) - 1)]
            print(f"{q_repr:60s}  {label:5s}  {p50:7.1f}  {p95:7.1f}  {min(samples):6.1f}  {max(samples):6.1f}  {hits:5d}")
        print()

    PgVectorRepository._can_use_fast_dense_path = original_check


if __name__ == "__main__":
    bench()
