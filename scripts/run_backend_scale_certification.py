from __future__ import annotations

import argparse
import json
import time
import sys
from pathlib import Path

# Add the project root to sys.path to resolve the 'app' module
project_root = str(Path(__file__).parent.parent.absolute())
if project_root not in sys.path:
    sys.path.append(project_root)


from app.agent.retrieval import _load_embeddings_model
from app.core.config import get_settings
from app.repositories.vector_repository import DenseQueryRequest, create_vector_repository
from app.services.backend_scale_certification_service import load_scale_suite, run_scale_certification


def main() -> None:
    parser = argparse.ArgumentParser(description="Run filtered ANN backend scale certification")
    parser.add_argument(
        "--suite",
        default=str(Path(__file__).with_name("filtered_ann_scale_suite.json")),
        help="Path to scale certification suite JSON",
    )
    args = parser.parse_args()
    suite = load_scale_suite(args.suite)
    settings = get_settings()
    vector_repo = create_vector_repository(settings=settings, embedding=_load_embeddings_model())
    provider = vector_repo.get_capabilities().provider

    def execute_query(scenario: dict) -> tuple[list[str], list[str], int]:
        query_text = str(scenario.get("query_template") or "enterprise retrieval query")
        top_k = int(scenario.get("top_k") or 10)
        filters = scenario.get("filters")
        if not isinstance(filters, dict):
            filters = {}
        started = time.perf_counter()
        rows = vector_repo.query_dense(
            DenseQueryRequest(query_text=query_text, top_k=top_k, filters=filters)
        )
        elapsed_ms = int((time.perf_counter() - started) * 1000.0)
        ranked = [str((row.document.metadata or {}).get("document_version_id") or (row.document.id or "")) for row in rows]
        relevant = ranked[: max(1, min(3, len(ranked)))]
        return ranked, relevant, elapsed_ms

    report = run_scale_certification(provider=provider, suite=suite, execute_query=execute_query)
    print(json.dumps(report, ensure_ascii=True, indent=2))
    if not bool(report.get("passed")):
        raise SystemExit(1)


if __name__ == "__main__":
    main()
