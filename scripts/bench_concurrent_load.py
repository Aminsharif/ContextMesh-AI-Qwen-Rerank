"""Concurrent end-to-end load benchmark.

Spawns N concurrent worker threads that each issue a mix of BM25 + dense
queries against the synthetic tenants loaded by load_synthetic_data.py.

Reports:
  - Per-path p50/p95/p99 latency
  - Throughput (qps)
  - Embed-cache hit rate (proves the wrapper is doing work under load)
  - Per-path error count

What this measures (and what it doesn't):
  - Measures: SQL+HNSW+GIN behavior at scale, partition-pruning win,
    embed-cache hit/miss distribution under contention.
  - Does NOT measure: rerank, generation, full LangGraph orchestration.
    Those are separately benchable; this script targets the retrieval layer.

Usage:
    PYTHONPATH=. venv/python.exe scripts/bench_concurrent_load.py
        [--workers 8] [--per-worker 100] [--top-k 8]
        [--repeat-rate 0.3]   # fraction of queries that should be EXACT repeats
                              # (drives embed-cache hit rate)
"""

from __future__ import annotations

import argparse
import os
import random
import statistics
import sys
import time
import warnings
from concurrent.futures import ThreadPoolExecutor, as_completed

from dotenv import load_dotenv

load_dotenv()
warnings.filterwarnings("ignore")
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from sqlalchemy import text  # noqa: E402

from app.agent.embeddings import get_embeddings_model  # noqa: E402
from app.agent.retrieval import PgFtsKeywordRetriever, QueryRuntimeContext  # noqa: E402
from app.core.config import get_settings  # noqa: E402
from app.core.database import SessionLocal  # noqa: E402
from app.core.embeddings_cache import CachingEmbeddings  # noqa: E402
from app.repositories.vector_repository import (  # noqa: E402
    PgVectorRepository,
    DenseQueryRequest,
)


TENANT_EMAIL_PREFIX = "loadtest-tenant-"

# Query pool — small so we get realistic repeat rates. The tokens overlap
# the loader's TOKEN_POOL so BM25 finds matches.
QUERY_POOL = [
    "alpha beta retrieval",
    "vector embedding model",
    "transformer attention context",
    "large language pipeline",
    "dense sparse hybrid",
    "tenant document version",
    "json metadata filter",
    "service worker queue",
    "latency throughput memory",
    "compute device gpu cpu",
    "primary secondary master",
    "shard partition replica",
    "batch async stream",
    "cache lookup search",
    "graph network attention",
    "engine database table",
    "score rank result",
    "background metric job",
    "storage backend tier",
    "node parent child",
]


def _load_tenants():
    db = SessionLocal()
    try:
        rows = db.execute(text("""
            SELECT u.id::text AS user_id, d.id::text AS doc_id, dv.id::text AS ver_id
            FROM users u
            JOIN documents d ON d.user_id = u.id
            JOIN document_versions dv ON dv.document_id = d.id
            WHERE u.email LIKE :prefix
        """), {"prefix": f"{TENANT_EMAIL_PREFIX}%"}).mappings().all()
        return [(r["user_id"], r["doc_id"], r["ver_id"]) for r in rows]
    finally:
        db.close()


def _bm25_runtime_context(tenant_id: str, doc_id: str, ver_id: str) -> QueryRuntimeContext:
    return QueryRuntimeContext(
        tenant_id=tenant_id,
        user_id=tenant_id,
        is_admin=True,
        allowed_acl_tags=set(),
        allowed_document_ids={doc_id},
        allowed_version_ids={ver_id},
        strict_acl=False,
        retrieval_mode="hybrid",
        selected_document_ids=[],
    )


def _percentile(samples: list[float], p: float) -> float:
    if not samples:
        return 0.0
    s = sorted(samples)
    k = max(0, min(len(s) - 1, int(round((p / 100.0) * (len(s) - 1)))))
    return s[k]


def _summary(label: str, samples: list[float], errors: int):
    if not samples:
        print(f"  {label:8s}  no successful samples (errors={errors})")
        return
    qps = len(samples) / max(1e-9, sum(samples) / 1000.0)
    print(
        f"  {label:8s}  n={len(samples):5d}  errors={errors:3d}  "
        f"p50={statistics.median(samples):6.1f}ms  "
        f"p95={_percentile(samples, 95):6.1f}ms  "
        f"p99={_percentile(samples, 99):6.1f}ms  "
        f"max={max(samples):6.1f}ms  "
        f"per-thread-qps={qps:5.1f}"
    )


def bench(
    workers: int,
    per_worker: int,
    top_k: int,
    repeat_rate: float,
    seed: int,
    dense_mode: str,
) -> None:
    settings = get_settings()
    tenants = _load_tenants()
    if not tenants:
        print(
            f"bench: no synthetic tenants found (looking for users with email LIKE "
            f"{TENANT_EMAIL_PREFIX!r}%). Run scripts/load_synthetic_data.py first."
        )
        return
    print(
        f"bench: workers={workers}  per_worker={per_worker}  top_k={top_k}  "
        f"repeat_rate={repeat_rate}  tenants={len(tenants)}  dense_mode={dense_mode}"
    )

    # Force B3 fast-path eligibility either ON, OFF, or AUTO (the production
    # default — the path picks itself when the filter shape matches).
    if dense_mode == "fast":
        PgVectorRepository._can_use_fast_dense_path = staticmethod(lambda f: True)
    elif dense_mode == "slow":
        PgVectorRepository._can_use_fast_dense_path = staticmethod(lambda f: False)

    # Shared embeddings model + repo. Connection pools live inside SQLAlchemy
    # engines; safe to share across threads.
    embeddings = get_embeddings_model()
    repo = PgVectorRepository(
        connection_string=settings.PGVECTOR_CONNECTION_STRING,
        collection_name=settings.PGVECTOR_COLLECTION_NAME,
        embedding=embeddings,
    )

    # Reset the embed cache so the hit-rate number reflects this run only.
    CachingEmbeddings.clear_cache()

    # Pre-build per-thread RNGs so each worker has a deterministic but
    # independent query sequence — same seed -> same workload across runs.
    def worker_rng(worker_id: int) -> random.Random:
        return random.Random(seed + worker_id)

    def pick_query(rng: random.Random, recent: list[str]) -> str:
        # With probability repeat_rate, repeat a recent query (drives cache).
        if recent and rng.random() < repeat_rate:
            return rng.choice(recent[-min(5, len(recent)):])
        return rng.choice(QUERY_POOL)

    def run_worker(worker_id: int) -> dict:
        rng = worker_rng(worker_id)
        bm25_samples: list[float] = []
        dense_samples: list[float] = []
        bm25_errors = 0
        dense_errors = 0
        recent_queries: list[str] = []

        for _ in range(per_worker):
            tenant_id, doc_id, ver_id = rng.choice(tenants)
            q = pick_query(rng, recent_queries)
            recent_queries.append(q)
            mode = rng.choice(("bm25", "dense"))

            if mode == "bm25":
                ctx = _bm25_runtime_context(tenant_id, doc_id, ver_id)
                retr = PgFtsKeywordRetriever(runtime_context=ctx, top_k=top_k)
                t0 = time.perf_counter()
                try:
                    retr._search(q)
                    bm25_samples.append((time.perf_counter() - t0) * 1000)
                except Exception:
                    bm25_errors += 1
            else:
                t0 = time.perf_counter()
                try:
                    repo.query_dense(DenseQueryRequest(
                        query_text=q, top_k=top_k,
                        filters={
                            "tenant_id": {"$in": [tenant_id]},
                            "user_id":   {"$in": [tenant_id]},
                        },
                    ))
                    dense_samples.append((time.perf_counter() - t0) * 1000)
                except Exception:
                    dense_errors += 1

        return {
            "bm25_samples": bm25_samples,
            "dense_samples": dense_samples,
            "bm25_errors": bm25_errors,
            "dense_errors": dense_errors,
        }

    # Warmup: 1 query per worker (not measured) to prime caches/pools.
    with ThreadPoolExecutor(max_workers=workers) as pool:
        list(pool.map(lambda _: run_worker(0), range(workers)))
    CachingEmbeddings.clear_cache()

    print()
    print("--- running benchmark ---")
    t_start = time.perf_counter()
    bm25_all: list[float] = []
    dense_all: list[float] = []
    bm25_errors_total = 0
    dense_errors_total = 0
    with ThreadPoolExecutor(max_workers=workers) as pool:
        futs = [pool.submit(run_worker, w) for w in range(workers)]
        for fut in as_completed(futs):
            r = fut.result()
            bm25_all.extend(r["bm25_samples"])
            dense_all.extend(r["dense_samples"])
            bm25_errors_total += r["bm25_errors"]
            dense_errors_total += r["dense_errors"]
    elapsed = time.perf_counter() - t_start

    total_ops = len(bm25_all) + len(dense_all) + bm25_errors_total + dense_errors_total
    print()
    print(f"--- results (wall_clock={elapsed:.1f}s, total_ops={total_ops}, agg_qps={total_ops/max(0.001, elapsed):.1f}) ---")
    _summary("BM25", bm25_all, bm25_errors_total)
    _summary("DENSE", dense_all, dense_errors_total)
    _summary("ALL", bm25_all + dense_all, bm25_errors_total + dense_errors_total)

    print()
    print("--- embed cache ---")
    cs = CachingEmbeddings.cache_stats()
    total = cs["hits"] + cs["misses"]
    rate = (cs["hits"] / total * 100.0) if total else 0.0
    print(f"  size={cs['size']}  hits={cs['hits']}  misses={cs['misses']}  hit_rate={rate:.1f}%")


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--workers", type=int, default=8)
    parser.add_argument("--per-worker", type=int, default=100)
    parser.add_argument("--top-k", type=int, default=8)
    parser.add_argument("--repeat-rate", type=float, default=0.3)
    parser.add_argument("--seed", type=int, default=42)
    parser.add_argument(
        "--dense-mode",
        choices=("auto", "fast", "slow"),
        default="auto",
        help="auto = production behavior; fast = force B3 partition-pruning path; slow = force LangChain Append fallback",
    )
    args = parser.parse_args()
    bench(
        args.workers, args.per_worker, args.top_k, args.repeat_rate, args.seed,
        args.dense_mode,
    )


if __name__ == "__main__":
    main()
