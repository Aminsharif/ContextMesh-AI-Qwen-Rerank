from datetime import datetime, timedelta, timezone

from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.schemas.evaluation import RetrievalEvaluationRequest
from app.schemas.release import ReleaseReadinessReport, ReleaseReadinessRequest
from app.services.retrieval_audit_service import RetrievalAuditService
from app.services.retrieval_evaluation_service import RetrievalEvaluationService


class ReleaseReadinessService:
    def __init__(self, db: Session):
        self.db = db
        self.audit_service = RetrievalAuditService(db)
        self.eval_service = RetrievalEvaluationService(db)

    def build_report(self, tenant_id: str, request: ReleaseReadinessRequest) -> ReleaseReadinessReport:
        settings = get_settings()
        now = datetime.now(timezone.utc)
        window_minutes = int(request.window_minutes)
        window_start = now - timedelta(minutes=window_minutes)
        eval_request = RetrievalEvaluationRequest(
            tenant_id=tenant_id,
            benchmark_suite_id=request.benchmark_suite_id,
            benchmark_suite_version=request.benchmark_suite_version,
            retrieval_revision=request.retrieval_revision,
            index_revision=request.index_revision,
            date_from=window_start,
            date_to=now,
            limit=int(request.evaluation_limit),
            min_recall_at_k=(
                request.min_recall_at_k
                if request.min_recall_at_k is not None
                else float(getattr(settings, "ENTERPRISE_EVAL_MIN_RECALL_AT_K", 0.5))
            ),
            min_mrr=(
                request.min_mrr
                if request.min_mrr is not None
                else float(getattr(settings, "ENTERPRISE_EVAL_MIN_MRR", 0.3))
            ),
            min_ndcg=(
                request.min_ndcg
                if request.min_ndcg is not None
                else float(getattr(settings, "ENTERPRISE_EVAL_MIN_NDCG", 0.45))
            ),
            min_groundedness_score=(
                request.min_groundedness_score
                if request.min_groundedness_score is not None
                else float(getattr(settings, "ENTERPRISE_EVAL_MIN_GROUNDEDNESS", 0.35))
            ),
            min_semantic_groundedness_score=(
                request.min_semantic_groundedness_score
                if request.min_semantic_groundedness_score is not None
                else float(getattr(settings, "ENTERPRISE_EVAL_MIN_SEMANTIC_GROUNDEDNESS", 0.45))
            ),
            min_citation_precision=(
                request.min_citation_precision
                if request.min_citation_precision is not None
                else float(getattr(settings, "ENTERPRISE_EVAL_MIN_CITATION_PRECISION", 0.6))
            ),
            min_citation_support_score=(
                request.min_citation_support_score
                if request.min_citation_support_score is not None
                else float(getattr(settings, "ENTERPRISE_EVAL_MIN_CITATION_SUPPORT", 0.6))
            ),
            min_pass_rate=(
                request.min_pass_rate
                if request.min_pass_rate is not None
                else float(getattr(settings, "ENTERPRISE_EVAL_MIN_PASS_RATE", 0.85))
            ),
            require_nonzero_retrieval=True,
        )
        evaluation = self.eval_service.run_evaluation(tenant_id=tenant_id, request=eval_request)
        capacity = self.audit_service.get_capacity_metrics(tenant_id=tenant_id, window_minutes=window_minutes)
        reliability = self.audit_service.get_reliability_posture(tenant_id=tenant_id, window_minutes=window_minutes)
        blockers: list[str] = []

        min_eval_cases = int(getattr(settings, "ENTERPRISE_RELEASE_MIN_EVAL_CASES", 50) or 50)
        require_security_headers = bool(
            getattr(settings, "ENTERPRISE_RELEASE_REQUIRE_SECURITY_HEADERS", True)
        )
        effective_p95_threshold = int(
            getattr(settings, "ENTERPRISE_RELEASE_MAX_P95_LATENCY_MS", 0)
            or capacity.get("retrieval", {}).get("p95_budget_ms", 15000)
            or 15000
        )
        eval_cases = int(evaluation.summary.total_cases)
        eval_pass_rate = float(evaluation.summary.pass_rate)
        eval_passed = bool(evaluation.summary.passed_gate)
        benchmark_coverage_rate = float(getattr(evaluation.summary, "benchmark_coverage_rate", 0.0) or 0.0)
        semantic_groundedness = float(
            getattr(evaluation.summary, "avg_semantic_groundedness_score", 0.0) or 0.0
        )
        citation_support = float(getattr(evaluation.summary, "avg_citation_support_score", 0.0) or 0.0)
        min_benchmark_coverage_rate = float(request.min_benchmark_coverage_rate)
        p95_latency = int(capacity.get("retrieval", {}).get("latency_ms", {}).get("p95", 0) or 0)
        p95_regression_pct = float(
            capacity.get("retrieval", {}).get("latency_ms", {}).get("p95_regression_pct", 0.0) or 0.0
        )
        degraded_rate = float(capacity.get("retrieval", {}).get("degraded_rate", 0.0) or 0.0)
        max_degraded_rate = float(getattr(settings, "ENTERPRISE_SLO_MAX_DEGRADED_RATE", 0.2) or 0.2)
        deferred_jobs_today = int(capacity.get("ingestion", {}).get("deferred_jobs_today", 0) or 0)
        max_deferred_jobs = int(getattr(settings, "ENTERPRISE_SLO_MAX_DEFERRED_JOBS_PER_DAY", 200) or 200)
        pending_jobs = int(capacity.get("ingestion", {}).get("pending_jobs", 0) or 0)
        failed_promotions_window = int(capacity.get("ingestion", {}).get("failed_promotions_window", 0) or 0)
        max_queue_backlog = int(getattr(settings, "ENTERPRISE_SLO_MAX_QUEUE_BACKLOG", 20) or 20)
        max_failed_promotions = int(getattr(settings, "ENTERPRISE_SLO_MAX_FAILED_PROMOTIONS_PER_WINDOW", 5) or 5)
        max_p95_regression_pct = float(getattr(settings, "ENTERPRISE_SLO_P95_REGRESSION_PCT", 20.0) or 20.0)
        reliability_status = str(reliability.get("status") or "degraded").lower()
        tenant_mismatch = int(reliability.get("integrity", {}).get("tenant_mismatch_count", 0) or 0)
        orphan_hits = int(reliability.get("integrity", {}).get("orphan_hit_count", 0) or 0)
        security_headers_enabled = bool(getattr(settings, "ENTERPRISE_SECURITY_HEADERS_ENABLED", True))

        if eval_cases < min_eval_cases:
            blockers.append("insufficient_evaluation_cases")
        if benchmark_coverage_rate < min_benchmark_coverage_rate:
            blockers.append("insufficient_benchmark_coverage")
        if not eval_passed:
            blockers.append("evaluation_gate_failed")
        if semantic_groundedness < float(eval_request.min_semantic_groundedness_score):
            blockers.append("semantic_groundedness_below_threshold")
        if citation_support < float(eval_request.min_citation_support_score):
            blockers.append("citation_support_below_threshold")
        if p95_latency > effective_p95_threshold:
            blockers.append("p95_latency_above_threshold")
        if degraded_rate > max_degraded_rate:
            blockers.append("degraded_rate_above_slo")
        if deferred_jobs_today > max_deferred_jobs:
            blockers.append("backpressure_deferrals_above_slo")
        if pending_jobs > max_queue_backlog:
            blockers.append("queue_backlog_above_slo")
        if failed_promotions_window > max_failed_promotions:
            blockers.append("failed_promotions_above_slo")
        if p95_regression_pct > max_p95_regression_pct:
            blockers.append("p95_regression_above_slo")
        if reliability_status == "critical":
            blockers.append("critical_reliability_status")
        if tenant_mismatch > 0:
            blockers.append("tenant_integrity_violation")
        if orphan_hits > 0:
            blockers.append("orphan_retrieval_hits_detected")
        if require_security_headers and not security_headers_enabled:
            blockers.append("security_headers_disabled")

        checklist = {
            "quality_gate_passed": eval_passed,
            "quality_min_cases_met": eval_cases >= min_eval_cases,
            "benchmark_coverage_gate_passed": benchmark_coverage_rate >= min_benchmark_coverage_rate,
            "semantic_groundedness_gate_passed": semantic_groundedness >= float(eval_request.min_semantic_groundedness_score),
            "citation_support_gate_passed": citation_support >= float(eval_request.min_citation_support_score),
            "latency_gate_passed": p95_latency <= effective_p95_threshold,
            "degraded_rate_gate_passed": degraded_rate <= max_degraded_rate,
            "backpressure_gate_passed": deferred_jobs_today <= max_deferred_jobs,
            "queue_backlog_gate_passed": pending_jobs <= max_queue_backlog,
            "failed_promotions_gate_passed": failed_promotions_window <= max_failed_promotions,
            "p95_regression_gate_passed": p95_regression_pct <= max_p95_regression_pct,
            "reliability_not_critical": reliability_status != "critical",
            "tenant_integrity_clean": tenant_mismatch == 0 and orphan_hits == 0,
            "security_headers_enabled": (not require_security_headers) or security_headers_enabled,
        }
        release_ready = len(blockers) == 0
        status = "ready" if release_ready else "blocked"
        evidence = {
            "evaluation": evaluation.model_dump(mode="json"),
            "capacity": capacity,
            "reliability": reliability,
            "thresholds": {
                "min_eval_cases": min_eval_cases,
                "min_benchmark_coverage_rate": min_benchmark_coverage_rate,
                "min_pass_rate": eval_request.min_pass_rate,
                "min_semantic_groundedness_score": eval_request.min_semantic_groundedness_score,
                "min_citation_support_score": eval_request.min_citation_support_score,
                "max_p95_latency_ms": effective_p95_threshold,
                "max_degraded_rate": max_degraded_rate,
                "max_deferred_jobs_per_day": max_deferred_jobs,
                "max_queue_backlog": max_queue_backlog,
                "max_failed_promotions_per_window": max_failed_promotions,
                "max_p95_regression_pct": max_p95_regression_pct,
                "require_security_headers": require_security_headers,
            },
            "snapshot": {
                "eval_cases": eval_cases,
                "eval_pass_rate": round(eval_pass_rate, 4),
                "benchmark_coverage_rate": round(benchmark_coverage_rate, 4),
                "semantic_groundedness": round(semantic_groundedness, 4),
                "citation_support": round(citation_support, 4),
                "p95_latency_ms": p95_latency,
                "degraded_rate": round(degraded_rate, 4),
                "deferred_jobs_today": deferred_jobs_today,
                "pending_jobs": pending_jobs,
                "failed_promotions_window": failed_promotions_window,
                "p95_regression_pct": round(p95_regression_pct, 2),
                "tenant_mismatch_count": tenant_mismatch,
                "orphan_hit_count": orphan_hits,
                "reliability_status": reliability_status,
            },
            "ops_dashboard": {
                "query_health": {
                    "p95_latency_ms": p95_latency,
                    "p95_regression_pct": round(p95_regression_pct, 2),
                    "degraded_rate": round(degraded_rate, 4),
                    "alerts": capacity.get("alerts", []),
                },
                "ingest_health": {
                    "running_jobs": int(capacity.get("ingestion", {}).get("running_jobs", 0) or 0),
                    "pending_jobs": pending_jobs,
                    "deferred_jobs_today": deferred_jobs_today,
                    "failed_promotions_window": failed_promotions_window,
                },
            },
            "revision_under_test": {
                "retrieval_revision": request.retrieval_revision,
                "index_revision": request.index_revision,
                "benchmark_suite_id": request.benchmark_suite_id,
                "benchmark_suite_version": request.benchmark_suite_version,
                "benchmark_run_id": getattr(evaluation, "benchmark_run_id", None),
            },
        }
        return ReleaseReadinessReport(
            tenant_id=tenant_id,
            generated_at=now,
            status=status,
            release_ready=release_ready,
            blockers=blockers,
            checklist=checklist,
            evidence=evidence,
        )
