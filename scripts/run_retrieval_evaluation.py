import argparse
import json
import sys
from pathlib import Path
from datetime import datetime

# Add the project root to sys.path to resolve the 'app' module
project_root = str(Path(__file__).parent.parent.absolute())
if project_root not in sys.path:
    sys.path.append(project_root)


from app.core.database import SessionLocal
from app.schemas.evaluation import RetrievalEvaluationRequest
from app.services.retrieval_evaluation_service import RetrievalEvaluationService


def _parse_datetime(value: str | None) -> datetime | None:
    if value is None or not value.strip():
        return None
    return datetime.fromisoformat(value.replace("Z", "+00:00"))


def main() -> None:
    parser = argparse.ArgumentParser(description="Run retrieval quality evaluation for a tenant.")
    parser.add_argument("--tenant-id", required=True, help="Tenant/User ID scope for retrieval logs.")
    parser.add_argument("--limit", type=int, default=200, help="Max number of logs to evaluate.")
    parser.add_argument("--date-from", default=None, help="ISO datetime lower bound.")
    parser.add_argument("--date-to", default=None, help="ISO datetime upper bound.")
    parser.add_argument("--benchmark-suite-id", default=None)
    parser.add_argument("--benchmark-suite-version", default=None)
    parser.add_argument("--retrieval-revision", default=None)
    parser.add_argument("--index-revision", default=None)
    parser.add_argument("--rank-k", type=int, default=5)
    parser.add_argument("--min-recall-at-k", type=float, default=0.5)
    parser.add_argument("--min-mrr", type=float, default=0.3)
    parser.add_argument("--min-ndcg", type=float, default=0.45)
    parser.add_argument("--min-groundedness", type=float, default=0.35)
    parser.add_argument("--min-citation-precision", type=float, default=0.6)
    parser.add_argument("--min-pass-rate", type=float, default=0.85)
    args = parser.parse_args()

    request = RetrievalEvaluationRequest(
        tenant_id=args.tenant_id,
        benchmark_suite_id=args.benchmark_suite_id,
        benchmark_suite_version=args.benchmark_suite_version,
        retrieval_revision=args.retrieval_revision,
        index_revision=args.index_revision,
        date_from=_parse_datetime(args.date_from),
        date_to=_parse_datetime(args.date_to),
        limit=args.limit,
        rank_k=args.rank_k,
        min_recall_at_k=args.min_recall_at_k,
        min_mrr=args.min_mrr,
        min_ndcg=args.min_ndcg,
        min_groundedness_score=args.min_groundedness,
        min_citation_precision=args.min_citation_precision,
        min_pass_rate=args.min_pass_rate,
    )
    db = SessionLocal()
    try:
        service = RetrievalEvaluationService(db)
        report = service.run_evaluation(tenant_id=args.tenant_id, request=request)
    finally:
        db.close()
    print(json.dumps(report.model_dump(mode="json"), indent=2, ensure_ascii=False))


if __name__ == "__main__":
    main()
