"""End-to-end LangGraph latency bench with per-stage breakdown.

Runs K queries through the full graph against a chosen tenant, then
reports p50/p95 for the TOTAL invocation and for each `stage_metrics`
sub-stage (query_generation, retrieval, rerank, generation, ...).

Why: until now we've only measured retrieval-layer SQL. End-to-end p95
includes rerank (BGE cross-encoder on CPU) and generation (LLM round-trip)
which we suspect dominate. This script tells us where the budget actually
goes so we can prioritize the next optimization correctly.

Defaults to the real production tenant (d4f8a53d-...) which has real
content — random synthetic data would generate noise reranker scores
and gibberish answers that don't reflect real-world cost shape.

Usage:
    PYTHONPATH=. venv/python.exe scripts/bench_full_graph.py
        [--tenant-id <uuid>] [--iterations 5] [--question "..."]
"""

from __future__ import annotations

import argparse
import asyncio
import os
import statistics
import sys
import time
import uuid
import warnings
from collections import defaultdict
from pathlib import Path

from dotenv import load_dotenv

load_dotenv()
warnings.filterwarnings("ignore")

project_root = str(Path(__file__).parent.parent.absolute())
if project_root not in sys.path:
    sys.path.insert(0, project_root)

from langchain_core.messages import HumanMessage  # noqa: E402

from app.agent.graph.graph import graph  # noqa: E402


DEFAULT_TENANT = os.getenv("BENCH_TENANT_ID", "d4f8a53d-41e8-45d6-8223-b9015b11940c")

DEFAULT_QUESTIONS = [
    "what is the conclusion of the large language models paper",
    "how do transformers handle long context",
    "summarize the survey on retrieval augmented generation",
    "what is amin sharif education",
    "explain the attention mechanism",
]


async def _run_one(question: str, tenant_id: str) -> tuple[float, dict]:
    cfg = {
        "configurable": {
            "thread_id": str(uuid.uuid4()),
            "user_id": tenant_id,
            "retriever_provider": "pgvector",
        }
    }
    t0 = time.perf_counter()
    output = await graph.ainvoke({"messages": [HumanMessage(content=question)]}, config=cfg)
    total_ms = (time.perf_counter() - t0) * 1000
    metrics = output.get("stage_metrics") if isinstance(output, dict) else {}
    return total_ms, dict(metrics or {})


def _percentile(samples: list[float], p: float) -> float:
    if not samples:
        return 0.0
    s = sorted(samples)
    k = max(0, min(len(s) - 1, int(round((p / 100.0) * (len(s) - 1)))))
    return s[k]


async def bench(tenant_id: str, questions: list[str], iterations: int) -> None:
    print(f"bench: tenant_id={tenant_id}  questions={len(questions)}  iterations={iterations}")
    print()

    # Warm: one untimed run so model loaders, embed cache, FTS plan caches
    # are primed before timed iterations.
    print("bench: warmup...")
    try:
        await _run_one(questions[0], tenant_id)
    except Exception as e:
        print(f"bench: warmup failed (continuing): {e}")
    print("bench: warmup done")
    print()

    total_samples: list[float] = []
    per_stage_samples: dict[str, list[float]] = defaultdict(list)
    per_stage_outcomes: dict[str, list[str]] = defaultdict(list)
    failures = 0

    print(f"{'iter':>5}  {'q':>3}  {'total_ms':>9}  stages")
    print("-" * 100)
    for it in range(iterations):
        for qi, q in enumerate(questions):
            try:
                total_ms, metrics = await _run_one(q, tenant_id)
            except Exception as e:
                print(f"{it+1:>5}  {qi:>3}  FAILED   error={type(e).__name__}: {str(e)[:80]}")
                failures += 1
                continue

            total_samples.append(total_ms)
            stage_summary = []
            for stage, payload in metrics.items():
                lat = payload.get("latency_ms") if isinstance(payload, dict) else None
                outcome = payload.get("outcome") if isinstance(payload, dict) else "?"
                if isinstance(lat, (int, float)):
                    per_stage_samples[stage].append(float(lat))
                    per_stage_outcomes[stage].append(str(outcome))
                    stage_summary.append(f"{stage}={int(lat)}ms")
            print(f"{it+1:>5}  {qi:>3}  {total_ms:>9.1f}  {' '.join(stage_summary)}")

    print()
    print("--- per-stage aggregate ---")
    print(f"{'stage':25s}  {'n':>4}  {'p50':>8s}  {'p95':>8s}  {'min':>8s}  {'max':>8s}  outcomes")
    print("-" * 90)
    for stage in sorted(per_stage_samples.keys()):
        samples = per_stage_samples[stage]
        outcomes = per_stage_outcomes[stage]
        outcome_counts = defaultdict(int)
        for o in outcomes:
            outcome_counts[o] += 1
        outcomes_str = ",".join(f"{k}={v}" for k, v in sorted(outcome_counts.items()))
        print(
            f"{stage:25s}  {len(samples):>4d}  "
            f"{statistics.median(samples):>6.0f}ms  "
            f"{_percentile(samples, 95):>6.0f}ms  "
            f"{min(samples):>6.0f}ms  "
            f"{max(samples):>6.0f}ms  "
            f"{outcomes_str}"
        )

    print()
    print("--- TOTAL end-to-end ---")
    if total_samples:
        print(f"  n={len(total_samples)}  p50={statistics.median(total_samples):.0f}ms  "
              f"p95={_percentile(total_samples, 95):.0f}ms  "
              f"min={min(total_samples):.0f}ms  max={max(total_samples):.0f}ms")
    print(f"  failures: {failures}")


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--tenant-id", default=DEFAULT_TENANT)
    parser.add_argument("--iterations", type=int, default=3)
    parser.add_argument("--question", action="append", help="repeatable; overrides default question set")
    args = parser.parse_args()
    questions = args.question if args.question else DEFAULT_QUESTIONS
    asyncio.run(bench(args.tenant_id, questions, args.iterations))


if __name__ == "__main__":
    main()
