import argparse
import json
import sys
from pathlib import Path

# Add the project root to sys.path to resolve the 'app' module
project_root = str(Path(__file__).parent.parent.absolute())
if project_root not in sys.path:
    sys.path.append(project_root)


from app.core.database import SessionLocal
from app.schemas.release import ReleaseReadinessRequest
from app.services.release_readiness_service import ReleaseReadinessService


def main() -> None:
    parser = argparse.ArgumentParser(description="Generate release readiness report.")
    parser.add_argument("--tenant-id", required=True, help="Tenant scope for readiness checks.")
    parser.add_argument("--window-minutes", type=int, default=1440, help="Evidence window in minutes.")
    parser.add_argument("--evaluation-limit", type=int, default=300, help="Max retrieval logs for evaluation.")
    parser.add_argument("--benchmark-suite-id", default=None)
    parser.add_argument("--benchmark-suite-version", default=None)
    parser.add_argument("--retrieval-revision", default=None)
    parser.add_argument("--index-revision", default=None)
    parser.add_argument("--min-benchmark-coverage-rate", type=float, default=0.9)
    parser.add_argument("--min-recall-at-k", type=float, default=None)
    parser.add_argument("--min-mrr", type=float, default=None)
    parser.add_argument("--min-ndcg", type=float, default=None)
    parser.add_argument("--min-groundedness", type=float, default=None)
    parser.add_argument("--min-citation-precision", type=float, default=None)
    parser.add_argument("--min-pass-rate", type=float, default=None)
    args = parser.parse_args()

    request = ReleaseReadinessRequest(
        tenant_id=args.tenant_id,
        benchmark_suite_id=args.benchmark_suite_id,
        benchmark_suite_version=args.benchmark_suite_version,
        retrieval_revision=args.retrieval_revision,
        index_revision=args.index_revision,
        min_benchmark_coverage_rate=args.min_benchmark_coverage_rate,
        window_minutes=args.window_minutes,
        evaluation_limit=args.evaluation_limit,
        min_recall_at_k=args.min_recall_at_k,
        min_mrr=args.min_mrr,
        min_ndcg=args.min_ndcg,
        min_groundedness_score=args.min_groundedness,
        min_citation_precision=args.min_citation_precision,
        min_pass_rate=args.min_pass_rate,
    )
    db = SessionLocal()
    try:
        service = ReleaseReadinessService(db)
        report = service.build_report(tenant_id=args.tenant_id, request=request)
    finally:
        db.close()
    print(json.dumps(report.model_dump(mode="json"), indent=2, ensure_ascii=False))


if __name__ == "__main__":
    main()
