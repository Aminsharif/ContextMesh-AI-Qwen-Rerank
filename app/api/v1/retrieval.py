import logging
from datetime import datetime

from fastapi import APIRouter, Depends, Query
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.core.database import get_db
from app.core.dependencies import get_current_user, require_admin
from app.core.exceptions import AppException
from app.schemas.common import ResponseModel
from app.schemas.evaluation import (
    BenchmarkCaseInput,
    BenchmarkSuiteCreateRequest,
    RetrievalEvaluationRequest,
)
from app.schemas.release import ReleaseReadinessRequest
from app.schemas.retrieval import RetrievalLogHitItem, RetrievalLogItem
from app.services.release_readiness_service import ReleaseReadinessService
from app.services.retrieval_audit_service import RetrievalAuditService
from app.services.retrieval_evaluation_service import RetrievalEvaluationService
from app.utils.responses import success_response


router = APIRouter(dependencies=[Depends(get_current_user)])
logger = logging.getLogger(__name__)


def _parse_datetime(value: str | None, field_name: str) -> datetime | None:
    if value is None:
        return None
    text = value.strip()
    if not text:
        return None
    normalized = text.replace("Z", "+00:00")
    try:
        return datetime.fromisoformat(normalized)
    except ValueError as exc:
        raise AppException(f"Invalid {field_name} datetime format", 400, "invalid_datetime") from exc


@router.get("/logs", response_model=ResponseModel)
def list_retrieval_logs(
    user_id: str | None = Query(None),
    request_id: str | None = Query(None),
    thread_id: str | None = Query(None),
    date_from: str | None = Query(None),
    date_to: str | None = Query(None),
    limit: int = Query(50, ge=1, le=200),
    offset: int = Query(0, ge=0),
    db: Session = Depends(get_db),
    current_user=Depends(get_current_user),
):
    try:
        from_dt = _parse_datetime(date_from, "date_from")
        to_dt = _parse_datetime(date_to, "date_to")
        if current_user.role != "admin":
            effective_user_id = current_user.id
            tenant_scope = current_user.id
        else:
            # Admins audit every tenant. An explicit user filter narrows the results.
            effective_user_id = user_id
            tenant_scope = None
        service = RetrievalAuditService(db)
        rows, total = service.list_logs(
            tenant_id=tenant_scope,
            user_id=effective_user_id,
            request_id=request_id,
            thread_id=thread_id,
            date_from=from_dt,
            date_to=to_dt,
            limit=limit,
            offset=offset,
        )
        payload = [
            RetrievalLogItem(
                id=row.id,
                tenant_id=row.tenant_id,
                user_id=row.user_id,
                thread_id=row.thread_id,
                run_id=row.run_id,
                request_id=row.run_id,
                query_text=row.query_text,
                rewritten_query_text=row.rewritten_query_text,
                vector_hit_count=row.vector_hit_count,
                bm25_hit_count=row.bm25_hit_count,
                parent_hit_count=row.parent_hit_count,
                retrieved_count=row.retrieved_count,
                retrieval_latency_ms=row.retrieval_latency_ms,
                created_at=row.created_at,
            )
            for row in rows
        ]
        logger.info(
            "retrieval.logs.list user_id=%s actor=%s total=%s",
            effective_user_id or "",
            current_user.id,
            total,
        )
        return success_response(payload, "Retrieval logs loaded", {"total": total, "limit": limit, "offset": offset})
    except AppException:
        raise
    except Exception as exc:
        logger.exception("retrieval.logs.list_failed actor=%s", current_user.id)
        raise AppException("Failed to load retrieval logs", 500, "retrieval_logs_load_failed") from exc


@router.get("/logs/{retrieval_log_id}/hits", response_model=ResponseModel)
def list_retrieval_log_hits(
    retrieval_log_id: str,
    db: Session = Depends(get_db),
    current_user=Depends(require_admin),
):
    try:
        service = RetrievalAuditService(db)
        rows = service.list_hits(retrieval_log_id=retrieval_log_id)
        payload = [
            RetrievalLogHitItem(
                id=row.id,
                retrieval_log_id=row.retrieval_log_id,
                hit_stage=row.hit_stage,
                rank_position=row.rank_position,
                document_id=row.document_id,
                document_version_id=row.document_version_id,
                parent_id=row.parent_id,
                child_id=row.child_id,
                score=row.score,
                content_uri=row.content_uri,
                metadata_digest=row.metadata_digest,
                metadata_json={},
                created_at=row.created_at,
            )
            for row in rows
        ]
        logger.info("retrieval.logs.hits admin_id=%s retrieval_log_id=%s count=%s", current_user.id, retrieval_log_id, len(payload))
        return success_response(payload, "Retrieval log hits loaded")
    except AppException:
        raise
    except Exception as exc:
        logger.exception("retrieval.logs.hits_failed admin_id=%s retrieval_log_id=%s", current_user.id, retrieval_log_id)
        raise AppException("Failed to load retrieval hits", 500, "retrieval_hits_load_failed") from exc


@router.get("/dashboard", response_model=ResponseModel)
def retrieval_dashboard(
    db: Session = Depends(get_db),
    current_user=Depends(require_admin),
):
    try:
        service = RetrievalAuditService(db)
        metrics = service.get_dashboard_metrics(tenant_id=current_user.id)
        logger.info("retrieval.dashboard user_id=%s", current_user.id)
        return success_response(metrics, "Retrieval dashboard loaded")
    except AppException:
        raise
    except Exception as exc:
        logger.exception("retrieval.dashboard_failed user_id=%s", current_user.id)
        raise AppException("Failed to load retrieval dashboard", 500, "retrieval_dashboard_load_failed") from exc


@router.get("/capacity", response_model=ResponseModel)
def retrieval_capacity(
    tenant_id: str | None = Query(None),
    window_minutes: int = Query(60, ge=1, le=1440),
    db: Session = Depends(get_db),
    current_user=Depends(require_admin),
):
    try:
        tenant_scope = str(tenant_id or current_user.id)
        service = RetrievalAuditService(db)
        payload = service.get_capacity_metrics(tenant_id=tenant_scope, window_minutes=window_minutes)
        logger.info(
            "retrieval.capacity user_id=%s tenant_id=%s window_minutes=%s",
            current_user.id,
            tenant_scope,
            window_minutes,
        )
        return success_response(payload, "Retrieval capacity metrics loaded")
    except AppException:
        raise
    except Exception as exc:
        logger.exception("retrieval.capacity_failed user_id=%s", current_user.id)
        raise AppException("Failed to load retrieval capacity metrics", 500, "retrieval_capacity_load_failed") from exc


@router.get("/quality-metrics", response_model=ResponseModel)
def retrieval_quality_metrics(
    tenant_id: str | None = Query(None),
    window_minutes: int = Query(60, ge=1, le=1440),
    db: Session = Depends(get_db),
    current_user=Depends(require_admin),
):
    try:
        tenant_scope = str(tenant_id or current_user.id)
        service = RetrievalAuditService(db)
        payload = service.get_quality_metrics(tenant_id=tenant_scope, window_minutes=window_minutes)
        logger.info(
            "retrieval.quality_metrics user_id=%s tenant_id=%s window_minutes=%s total=%s",
            current_user.id,
            tenant_scope,
            window_minutes,
            payload.get("total_requests"),
        )
        return success_response(payload, "Retrieval quality metrics loaded")
    except AppException:
        raise
    except Exception as exc:
        logger.exception("retrieval.quality_metrics_failed user_id=%s", current_user.id)
        raise AppException("Failed to load retrieval quality metrics", 500, "retrieval_quality_metrics_load_failed") from exc


@router.get("/facts", response_model=ResponseModel)
def retrieval_facts(
    tenant_id: str | None = Query(None),
    window_minutes: int = Query(60, ge=1, le=1440),
    db: Session = Depends(get_db),
    current_user=Depends(require_admin),
):
    try:
        tenant_scope = str(tenant_id or current_user.id)
        service = RetrievalAuditService(db)
        payload = service.get_retrieval_facts(tenant_id=tenant_scope, window_minutes=window_minutes)
        logger.info(
            "retrieval.facts user_id=%s tenant_id=%s window_minutes=%s",
            current_user.id,
            tenant_scope,
            window_minutes,
        )
        return success_response(payload, "Retrieval facts loaded")
    except AppException:
        raise
    except Exception as exc:
        logger.exception("retrieval.facts_failed user_id=%s", current_user.id)
        raise AppException("Failed to load retrieval facts", 500, "retrieval_facts_load_failed") from exc


@router.get("/audit/retention", response_model=ResponseModel)
def retrieval_audit_retention(
    db: Session = Depends(get_db),
    current_user=Depends(require_admin),
):
    try:
        service = RetrievalAuditService(db)
        payload = service.get_audit_retention_policy()
        logger.info("retrieval.audit_retention user_id=%s", current_user.id)
        return success_response(payload, "Retrieval audit retention policy loaded")
    except AppException:
        raise
    except Exception as exc:
        logger.exception("retrieval.audit_retention_failed user_id=%s", current_user.id)
        raise AppException("Failed to load retrieval audit retention policy", 500, "retrieval_retention_load_failed") from exc


@router.get("/reliability/posture", response_model=ResponseModel)
def retrieval_reliability_posture(
    tenant_id: str | None = Query(None),
    window_minutes: int = Query(60, ge=1, le=1440),
    db: Session = Depends(get_db),
    current_user=Depends(require_admin),
):
    try:
        tenant_scope = str(tenant_id or current_user.id)
        service = RetrievalAuditService(db)
        payload = service.get_reliability_posture(tenant_id=tenant_scope, window_minutes=window_minutes)
        logger.info(
            "retrieval.reliability user_id=%s tenant_id=%s status=%s",
            current_user.id,
            tenant_scope,
            payload.get("status"),
        )
        return success_response(payload, "Retrieval reliability posture loaded")
    except AppException:
        raise
    except Exception as exc:
        logger.exception("retrieval.reliability_failed user_id=%s", current_user.id)
        raise AppException("Failed to load retrieval reliability posture", 500, "retrieval_reliability_load_failed") from exc


@router.get("/lineage/{document_id}", response_model=ResponseModel)
def retrieval_lineage(
    document_id: str,
    limit: int = Query(500, ge=1, le=5000),
    db: Session = Depends(get_db),
    current_user=Depends(require_admin),
):
    try:
        service = RetrievalAuditService(db)
        payload = service.get_document_lineage(
            tenant_id=current_user.id,
            document_id=document_id,
            limit=limit,
        )
        logger.info("retrieval.lineage user_id=%s document_id=%s", current_user.id, document_id)
        return success_response(payload, "Retrieval lineage loaded")
    except AppException:
        raise
    except Exception as exc:
        logger.exception("retrieval.lineage_failed user_id=%s document_id=%s", current_user.id, document_id)
        raise AppException("Failed to load retrieval lineage", 500, "retrieval_lineage_load_failed") from exc


@router.get("/lineage/{document_id}/trace", response_model=ResponseModel)
def retrieval_unified_trace(
    document_id: str,
    limit: int = Query(200, ge=1, le=2000),
    db: Session = Depends(get_db),
    current_user=Depends(require_admin),
):
    try:
        service = RetrievalAuditService(db)
        payload = service.get_unified_lineage_trace(
            tenant_id=current_user.id,
            document_id=document_id,
            limit=limit,
        )
        logger.info("retrieval.trace user_id=%s document_id=%s", current_user.id, document_id)
        return success_response(payload, "Unified lineage trace loaded")
    except AppException:
        raise
    except Exception as exc:
        logger.exception("retrieval.trace_failed user_id=%s document_id=%s", current_user.id, document_id)
        raise AppException("Failed to load unified lineage trace", 500, "retrieval_trace_load_failed") from exc


@router.post("/evaluation/run", response_model=ResponseModel)
def run_retrieval_evaluation(
    payload: RetrievalEvaluationRequest,
    db: Session = Depends(get_db),
    current_user=Depends(require_admin),
):
    try:
        settings = get_settings()
        max_logs = int(getattr(settings, "ENTERPRISE_EVAL_MAX_LOGS", 500) or 500)
        effective_limit = min(int(payload.limit), max_logs)
        effective_payload = payload.model_copy(
            update={
                "limit": effective_limit,
                "min_groundedness_score": float(
                    payload.min_groundedness_score
                    if payload.min_groundedness_score is not None
                    else getattr(settings, "ENTERPRISE_EVAL_MIN_GROUNDEDNESS", 0.35)
                ),
                "min_citation_precision": float(
                    payload.min_citation_precision
                    if payload.min_citation_precision is not None
                    else getattr(settings, "ENTERPRISE_EVAL_MIN_CITATION_PRECISION", 0.6)
                ),
                "min_recall_at_k": float(
                    payload.min_recall_at_k
                    if payload.min_recall_at_k is not None
                    else getattr(settings, "ENTERPRISE_EVAL_MIN_RECALL_AT_K", 0.5)
                ),
                "min_mrr": float(
                    payload.min_mrr
                    if payload.min_mrr is not None
                    else getattr(settings, "ENTERPRISE_EVAL_MIN_MRR", 0.3)
                ),
                "min_ndcg": float(
                    payload.min_ndcg
                    if payload.min_ndcg is not None
                    else getattr(settings, "ENTERPRISE_EVAL_MIN_NDCG", 0.45)
                ),
                "min_pass_rate": float(
                    payload.min_pass_rate
                    if payload.min_pass_rate is not None
                    else getattr(settings, "ENTERPRISE_EVAL_MIN_PASS_RATE", 0.85)
                ),
            }
        )
        tenant_scope = str(payload.tenant_id or current_user.id)
        service = RetrievalEvaluationService(db)
        report = service.run_evaluation(tenant_id=tenant_scope, request=effective_payload)
        logger.info(
            "retrieval.evaluation.run admin_id=%s tenant_id=%s total=%s pass_rate=%.4f gate=%s",
            current_user.id,
            tenant_scope,
            report.summary.total_cases,
            report.summary.pass_rate,
            report.summary.passed_gate,
        )
        return success_response(
            report.model_dump(mode="json"),
            "Retrieval evaluation completed",
            {
                "tenant_id": tenant_scope,
                "total_cases": report.summary.total_cases,
                "passed_gate": report.summary.passed_gate,
            },
        )
    except AppException:
        raise
    except Exception as exc:
        logger.exception("retrieval.evaluation.run_failed admin_id=%s", current_user.id)
        raise AppException("Failed to run retrieval evaluation", 500, "retrieval_evaluation_failed") from exc


@router.post("/benchmark/suites", response_model=ResponseModel)
def create_benchmark_suite(
    payload: BenchmarkSuiteCreateRequest,
    db: Session = Depends(get_db),
    current_user=Depends(require_admin),
):
    try:
        service = RetrievalEvaluationService(db)
        suite = service.create_benchmark_suite(tenant_id=current_user.id, payload=payload)
        return success_response(suite.model_dump(mode="json"), "Benchmark suite created")
    except AppException:
        raise
    except Exception as exc:
        logger.exception("retrieval.benchmark_suite.create_failed admin_id=%s", current_user.id)
        raise AppException("Failed to create benchmark suite", 500, "benchmark_suite_create_failed") from exc


@router.get("/benchmark/suites", response_model=ResponseModel)
def list_benchmark_suites(
    db: Session = Depends(get_db),
    current_user=Depends(require_admin),
):
    try:
        service = RetrievalEvaluationService(db)
        suites = service.list_benchmark_suites(tenant_id=current_user.id)
        return success_response([item.model_dump(mode="json") for item in suites], "Benchmark suites loaded")
    except AppException:
        raise
    except Exception as exc:
        logger.exception("retrieval.benchmark_suite.list_failed admin_id=%s", current_user.id)
        raise AppException("Failed to list benchmark suites", 500, "benchmark_suite_list_failed") from exc


@router.post("/benchmark/suites/{suite_id}/cases", response_model=ResponseModel)
def upsert_benchmark_cases(
    suite_id: str,
    payload: list[BenchmarkCaseInput],
    db: Session = Depends(get_db),
    current_user=Depends(require_admin),
):
    try:
        service = RetrievalEvaluationService(db)
        cases = service.upsert_benchmark_cases(
            tenant_id=current_user.id,
            suite_id=suite_id,
            cases=payload,
        )
        return success_response([item.model_dump(mode="json") for item in cases], "Benchmark cases upserted")
    except AppException:
        raise
    except Exception as exc:
        logger.exception("retrieval.benchmark_case.upsert_failed admin_id=%s suite_id=%s", current_user.id, suite_id)
        raise AppException("Failed to upsert benchmark cases", 500, "benchmark_case_upsert_failed") from exc


@router.post("/release/readiness", response_model=ResponseModel)
def retrieval_release_readiness(
    payload: ReleaseReadinessRequest,
    db: Session = Depends(get_db),
    current_user=Depends(require_admin),
):
    try:
        tenant_scope = str(payload.tenant_id or current_user.id)
        service = ReleaseReadinessService(db)
        report = service.build_report(tenant_id=tenant_scope, request=payload)
        logger.info(
            "retrieval.release_readiness admin_id=%s tenant_id=%s status=%s blockers=%s",
            current_user.id,
            tenant_scope,
            report.status,
            len(report.blockers),
        )
        return success_response(
            report.model_dump(mode="json"),
            "Release readiness report generated",
            {
                "tenant_id": tenant_scope,
                "status": report.status,
                "release_ready": report.release_ready,
                "blocker_count": len(report.blockers),
            },
        )
    except AppException:
        raise
    except Exception as exc:
        logger.exception("retrieval.release_readiness_failed admin_id=%s", current_user.id)
        raise AppException("Failed to generate release readiness report", 500, "release_readiness_failed") from exc
