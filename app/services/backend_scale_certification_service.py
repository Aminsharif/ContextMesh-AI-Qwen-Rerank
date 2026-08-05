from __future__ import annotations

import json
from pathlib import Path
from typing import Any, Callable


def _recall_at_k(ranked_doc_ids: list[str], relevant_ids: set[str], k: int) -> float:
    if k <= 0 or not relevant_ids:
        return 0.0
    top = ranked_doc_ids[:k]
    if not top:
        return 0.0
    hits = sum(1 for item in top if item in relevant_ids)
    return max(0.0, min(1.0, float(hits) / float(len(relevant_ids))))


def load_scale_suite(path: str | Path) -> dict[str, Any]:
    data = json.loads(Path(path).read_text(encoding="utf-8"))
    return data if isinstance(data, dict) else {}


def evaluate_scenario(
    scenario_id: str,
    ranked_doc_ids: list[str],
    relevant_doc_ids: list[str],
    latency_ms: int,
    top_k: int,
    min_recall_at_k: float,
    max_p95_latency_ms: int,
) -> dict[str, Any]:
    relevant = {str(item) for item in list(relevant_doc_ids or []) if str(item)}
    recall = _recall_at_k([str(item) for item in ranked_doc_ids], relevant, max(1, int(top_k)))
    latency_passed = int(latency_ms or 0) <= int(max_p95_latency_ms)
    recall_passed = float(recall) >= float(min_recall_at_k)
    return {
        "scenario_id": str(scenario_id),
        "latency_ms": int(latency_ms or 0),
        "max_p95_latency_ms": int(max_p95_latency_ms),
        "recall_at_k": round(float(recall), 4),
        "min_recall_at_k": float(min_recall_at_k),
        "latency_gate_passed": bool(latency_passed),
        "recall_gate_passed": bool(recall_passed),
        "passed": bool(latency_passed and recall_passed),
    }


def evaluate_backend(provider: str, scenario_reports: list[dict[str, Any]]) -> dict[str, Any]:
    total = len(scenario_reports)
    passed = sum(1 for item in scenario_reports if bool(item.get("passed")))
    return {
        "provider": str(provider),
        "total_scenarios": int(total),
        "passed_scenarios": int(passed),
        "failed_scenarios": int(max(0, total - passed)),
        "passed": bool(total > 0 and passed == total),
        "scenarios": scenario_reports,
    }


def run_scale_certification(
    provider: str,
    suite: dict[str, Any],
    execute_query: Callable[[dict[str, Any]], tuple[list[str], list[str], int]],
) -> dict[str, Any]:
    scenarios = list(suite.get("scenarios") or [])
    reports: list[dict[str, Any]] = []
    for scenario in scenarios:
        if not isinstance(scenario, dict):
            continue
        ranked_doc_ids, relevant_doc_ids, latency_ms = execute_query(scenario)
        sla = scenario.get("sla") if isinstance(scenario.get("sla"), dict) else {}
        reports.append(
            evaluate_scenario(
                scenario_id=str(scenario.get("scenario_id") or "unknown"),
                ranked_doc_ids=ranked_doc_ids,
                relevant_doc_ids=relevant_doc_ids,
                latency_ms=int(latency_ms or 0),
                top_k=int(scenario.get("top_k") or 10),
                min_recall_at_k=float(sla.get("min_recall_at_k") or 0.0),
                max_p95_latency_ms=int(sla.get("p95_latency_ms") or 2000),
            )
        )
    return evaluate_backend(provider=provider, scenario_reports=reports)
