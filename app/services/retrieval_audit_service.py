import logging
import hashlib
import json
from datetime import datetime, timedelta
from typing import Iterable

from langchain_core.documents import Document
from sqlalchemy import and_, desc, func, select
from sqlalchemy.orm import Session

from app.core.exceptions import AppException
from app.core.config import get_settings
from app.models.retrieval_log import RetrievalLog
from app.models.retrieval_log_hit import RetrievalLogHit
from app.models.retrieval_stage_metric import RetrievalStageMetric
from app.models.document_version import DocumentVersion
from app.models.indexing_job import IndexingJob
from app.models.index_promotion import IndexPromotion
from app.models.ingestion_artifact import IngestionArtifact
from app.repositories.document_acl_repository import DocumentAclRepository
from app.repositories.retrieval_log_repository import RetrievalLogRepository
from app.utils.metadata_hierarchy import apply_metadata_hierarchy


class RetrievalAuditService:
    def __init__(self, db: Session):
        self.db = db
        self.acl_repo = DocumentAclRepository(db)
        self.log_repo = RetrievalLogRepository(db)
        self.logger = logging.getLogger(__name__)

    def resolve_acl_tags(self, tenant_id: str, user_id: str) -> set[str]:
        tags = {f"user:{user_id}", f"tenant:{tenant_id}"}
        try:
            rules = self.acl_repo.list_effective_for_user(tenant_id=tenant_id, user_id=user_id)
            for rule in rules:
                tags.add(f"{rule.principal_type}:{rule.principal_id}")
            return tags
        except Exception:
            self.logger.warning(
                "retrieval_acl.resolve_failed tenant_id=%s user_id=%s",
                tenant_id,
                user_id,
                exc_info=True,
            )
            return tags

    def log_retrieval(
        self,
        tenant_id: str,
        user_id: str,
        thread_id: str | None,
        run_id: str | None,
        query_text: str,
        rewritten_query_text: str | None,
        selected_document_ids: list[str],
        request_metadata: dict,
        vector_docs: list[Document],
        bm25_docs: list[Document],
        parent_docs: list[Document],
        retrieved_docs: list[Document],
        retrieval_latency_ms: int,
        retrieval_mode: str | None = None,
    ) -> str | None:
        try:
            request_flags = self._compact_request_flags(request_metadata)
            resolved_mode = (
                retrieval_mode
                or str(request_metadata.get("retrieval_mode") or "hybrid")
            )
            entry = RetrievalLog(
                tenant_id=tenant_id,
                user_id=user_id,
                thread_id=thread_id,
                run_id=run_id,
                query_text=query_text,
                rewritten_query_text=rewritten_query_text,
                selected_document_ids=selected_document_ids,
                request_flags=request_flags,
                vector_hit_count=len(vector_docs),
                bm25_hit_count=len(bm25_docs),
                parent_hit_count=len(parent_docs),
                retrieved_count=len(retrieved_docs),
                retrieval_latency_ms=max(0, int(retrieval_latency_ms)),
                degraded_mode=bool(request_flags.get("degraded_mode")),
                retrieval_mode=resolved_mode,
            )
            self.log_repo.create_log(entry)
            stage_metrics_rows = self._to_stage_metrics(
                retrieval_log_id=entry.id,
                tenant_id=tenant_id,
                request_flags=request_flags,
            )
            if stage_metrics_rows:
                self.db.add_all(stage_metrics_rows)
            hits: list[RetrievalLogHit] = []
            hits.extend(
                self._to_hits(entry.id, tenant_id, "vector_child", vector_docs)
            )
            hits.extend(
                self._to_hits(entry.id, tenant_id, "bm25_child", bm25_docs)
            )
            hits.extend(
                self._to_hits(entry.id, tenant_id, "parent_aggregated", parent_docs)
            )
            hits.extend(
                self._to_hits(entry.id, tenant_id, "final_context", retrieved_docs)
            )
            self.log_repo.create_hits(hits)
            self.db.commit()
            return entry.id
        except Exception as exc:
            self.db.rollback()
            self.logger.warning("retrieval_log.create_failed user_id=%s", user_id, exc_info=True)
            raise AppException("Failed to create retrieval logs", 500, "retrieval_log_create_failed") from exc

    def list_logs(
        self,
        tenant_id: str | None,
        user_id: str | None,
        request_id: str | None,
        thread_id: str | None,
        date_from: datetime | None,
        date_to: datetime | None,
        limit: int,
        offset: int,
    ) -> tuple[list[RetrievalLog], int]:
        return self.log_repo.list_logs(
            tenant_id=tenant_id,
            user_id=user_id,
            request_id=request_id,
            thread_id=thread_id,
            date_from=date_from,
            date_to=date_to,
            limit=limit,
            offset=offset,
        )

    def list_hits(self, retrieval_log_id: str) -> list[RetrievalLogHit]:
        return self.log_repo.list_hits(retrieval_log_id=retrieval_log_id)

    def patch_rerank_outcome(
        self,
        run_id: str,
        rerank_latency_ms: int,
        reranked_count: int,
        chunks_above_threshold: int,
    ) -> None:
        """Update the most recent RetrievalLog for this run_id with rerank metrics.

        Called from graph.rerank_documents() after scoring completes so the
        quality metrics dashboard can report rerank latency and hit rates without
        parsing stage_metrics JSON.
        """
        try:
            from sqlalchemy import desc, update
            log_row = (
                self.db.execute(
                    select(RetrievalLog)
                    .where(RetrievalLog.run_id == run_id)
                    .order_by(desc(RetrievalLog.created_at))
                    .limit(1)
                )
                .scalars()
                .first()
            )
            if log_row is None:
                return
            log_row.rerank_latency_ms = max(0, int(rerank_latency_ms))
            log_row.reranked_count = max(0, int(reranked_count))
            log_row.chunks_above_threshold = max(0, int(chunks_above_threshold))
            self.db.add(log_row)
            self.db.commit()
        except Exception:
            self.logger.warning("retrieval_log.patch_rerank failed run_id=%s", run_id, exc_info=True)
            self.db.rollback()

    def get_quality_metrics(self, tenant_id: str, window_minutes: int = 60) -> dict:
        """Return actionable retrieval quality metrics for the given time window.

        Metrics surfaced:
          - retrieval_latency_ms: p50 / p95
          - rerank_latency_ms: p50 / p95
          - retrieval_failure_rate: fraction of requests where reranked_count == 0
          - avg_reranked_count
          - mode_breakdown: counts by retrieval_mode
        """
        from datetime import timedelta
        now = datetime.utcnow()
        since = now - timedelta(minutes=max(1, int(window_minutes)))
        try:
            rows = (
                self.db.execute(
                    select(RetrievalLog).where(
                        RetrievalLog.tenant_id == tenant_id,
                        RetrievalLog.created_at >= since,
                    )
                )
                .scalars()
                .all()
            )
        except Exception:
            self.logger.warning("quality_metrics.query_failed", exc_info=True)
            return {}

        if not rows:
            return {"window_minutes": window_minutes, "total_requests": 0}

        def _pct(values: list[float], p: float) -> float:
            if not values:
                return 0.0
            sorted_v = sorted(values)
            idx = min(int(len(sorted_v) * p / 100), len(sorted_v) - 1)
            return round(sorted_v[idx], 1)

        retrieval_lats = [float(r.retrieval_latency_ms or 0) for r in rows]
        rerank_lats = [float(r.rerank_latency_ms) for r in rows if r.rerank_latency_ms is not None]
        reranked_counts = [int(r.reranked_count) for r in rows if r.reranked_count is not None]
        failure_count = sum(1 for c in reranked_counts if c == 0)

        mode_breakdown: dict[str, int] = {}
        for r in rows:
            mode = str(r.retrieval_mode or "unknown")
            mode_breakdown[mode] = mode_breakdown.get(mode, 0) + 1

        return {
            "window_minutes": window_minutes,
            "total_requests": len(rows),
            "retrieval_latency_ms": {
                "p50": _pct(retrieval_lats, 50),
                "p95": _pct(retrieval_lats, 95),
            },
            "rerank_latency_ms": {
                "p50": _pct(rerank_lats, 50),
                "p95": _pct(rerank_lats, 95),
            } if rerank_lats else None,
            "retrieval_failure_rate": round(failure_count / max(len(reranked_counts), 1), 4),
            "avg_reranked_count": round(sum(reranked_counts) / max(len(reranked_counts), 1), 2),
            "mode_breakdown": mode_breakdown,
        }

    def get_capacity_metrics(self, tenant_id: str, window_minutes: int = 60) -> dict:
        settings = get_settings()
        now = datetime.utcnow()
        window_start = now - timedelta(minutes=max(1, int(window_minutes)))
        previous_window_start = window_start - timedelta(minutes=max(1, int(window_minutes)))
        rows = (
            self.db.execute(
                select(RetrievalLog)
                .where(
                    RetrievalLog.tenant_id == tenant_id,
                    RetrievalLog.created_at >= window_start,
                )
                .order_by(desc(RetrievalLog.created_at))
                .limit(5000)
            )
            .scalars()
            .all()
        )
        latencies = sorted([int(item.retrieval_latency_ms or 0) for item in rows])
        total = len(latencies)
        previous_rows = (
            self.db.execute(
                select(RetrievalLog.retrieval_latency_ms)
                .where(
                    RetrievalLog.tenant_id == tenant_id,
                    RetrievalLog.created_at >= previous_window_start,
                    RetrievalLog.created_at < window_start,
                )
                .order_by(desc(RetrievalLog.created_at))
                .limit(5000)
            )
            .all()
        )
        previous_latencies = sorted([int((item[0] or 0)) for item in previous_rows])

        degraded_count = (
            self.db.execute(
                select(func.count(RetrievalLog.id)).where(
                    RetrievalLog.tenant_id == tenant_id,
                    RetrievalLog.created_at >= window_start,
                    RetrievalLog.degraded_mode.is_(True),
                )
            ).scalar_one()
            or 0
        )
        running_jobs = (
            self.db.execute(
                select(func.count(IndexingJob.id)).where(
                    IndexingJob.tenant_id == tenant_id,
                    IndexingJob.status == "running",
                )
            ).scalar_one()
            or 0
        )
        pending_jobs = (
            self.db.execute(
                select(func.count(IndexingJob.id)).where(
                    IndexingJob.tenant_id == tenant_id,
                    IndexingJob.status == "pending",
                )
            ).scalar_one()
            or 0
        )
        deferred_jobs = (
            self.db.execute(
                select(func.count(IndexingJob.id)).where(
                    IndexingJob.tenant_id == tenant_id,
                    IndexingJob.last_error_code == "backpressure_deferred",
                    IndexingJob.created_at >= now.replace(hour=0, minute=0, second=0, microsecond=0),
                )
            ).scalar_one()
            or 0
        )
        failed_promotions = (
            self.db.execute(
                select(func.count(IndexPromotion.id)).where(
                    IndexPromotion.tenant_id == tenant_id,
                    IndexPromotion.promotion_status.in_(["failed", "error"]),
                    IndexPromotion.created_at >= window_start,
                )
            ).scalar_one()
            or 0
        )
        p95_budget = int(getattr(settings, "ENTERPRISE_RETRIEVAL_LATENCY_BUDGET_MS", 15000) or 15000)
        p95_value = self._percentile(latencies, 0.95)
        previous_p95_value = self._percentile(previous_latencies, 0.95)
        p95_regression_pct = 0.0
        if previous_p95_value > 0:
            p95_regression_pct = ((float(p95_value) - float(previous_p95_value)) / float(previous_p95_value)) * 100.0
        max_queue_backlog = int(getattr(settings, "ENTERPRISE_SLO_MAX_QUEUE_BACKLOG", 20) or 20)
        max_failed_promotions = int(getattr(settings, "ENTERPRISE_SLO_MAX_FAILED_PROMOTIONS_PER_WINDOW", 5) or 5)
        max_p95_regression_pct = float(getattr(settings, "ENTERPRISE_SLO_P95_REGRESSION_PCT", 20.0) or 20.0)
        alerts: list[str] = []
        if p95_value > p95_budget:
            alerts.append("p95_latency_over_budget")
        if total > 0 and (float(degraded_count) / float(total)) > 0.2:
            alerts.append("high_degraded_mode_rate")
        if int(pending_jobs) > max_queue_backlog:
            alerts.append("high_queue_depth")
        if float(p95_regression_pct) > max_p95_regression_pct:
            alerts.append("p95_latency_regression")
        if int(failed_promotions) > max_failed_promotions:
            alerts.append("failed_promotions_over_threshold")
        return {
            "window_minutes": int(window_minutes),
            "retrieval": {
                "queries": total,
                "latency_ms": {
                    "p50": self._percentile(latencies, 0.50),
                    "p95": p95_value,
                    "p99": self._percentile(latencies, 0.99),
                    "previous_p95": previous_p95_value,
                    "p95_regression_pct": round(float(p95_regression_pct), 2),
                },
                "degraded_count": int(degraded_count),
                "degraded_rate": round((float(degraded_count) / float(total)) if total > 0 else 0.0, 4),
                "p95_budget_ms": p95_budget,
            },
            "ingestion": {
                "running_jobs": int(running_jobs),
                "pending_jobs": int(pending_jobs),
                "deferred_jobs_today": int(deferred_jobs),
                "failed_promotions_window": int(failed_promotions),
                "max_concurrent_jobs_per_tenant": int(
                    getattr(settings, "ENTERPRISE_INGEST_MAX_CONCURRENT_JOBS_PER_TENANT", 4) or 4
                ),
            },
            "slo_thresholds": {
                "p95_budget_ms": int(p95_budget),
                "max_queue_backlog": int(max_queue_backlog),
                "max_failed_promotions_per_window": int(max_failed_promotions),
                "max_p95_regression_pct": float(max_p95_regression_pct),
            },
            "alerts": alerts,
            "generated_at": now,
        }

    def get_reliability_posture(self, tenant_id: str, window_minutes: int = 60) -> dict:
        settings = get_settings()
        capacity = self.get_capacity_metrics(tenant_id=tenant_id, window_minutes=window_minutes)
        now = datetime.utcnow()
        today_start = now.replace(hour=0, minute=0, second=0, microsecond=0)
        tenant_mismatch_count = (
            self.db.execute(
                select(func.count(RetrievalLogHit.id))
                .select_from(RetrievalLogHit)
                .join(RetrievalLog, RetrievalLog.id == RetrievalLogHit.retrieval_log_id)
                .where(
                    and_(
                        RetrievalLog.tenant_id == tenant_id,
                        RetrievalLogHit.tenant_id != RetrievalLog.tenant_id,
                    )
                )
            ).scalar_one()
            or 0
        )
        orphan_hit_count = (
            self.db.execute(
                select(func.count(RetrievalLogHit.id))
                .select_from(RetrievalLogHit)
                .join(
                    RetrievalLog,
                    RetrievalLog.id == RetrievalLogHit.retrieval_log_id,
                    isouter=True,
                )
                .where(
                    and_(
                        RetrievalLogHit.tenant_id == tenant_id,
                        RetrievalLog.id.is_(None),
                    )
                )
            ).scalar_one()
            or 0
        )
        deferred_jobs_today = (
            self.db.execute(
                select(func.count(IndexingJob.id)).where(
                    IndexingJob.tenant_id == tenant_id,
                    IndexingJob.last_error_code == "backpressure_deferred",
                    IndexingJob.created_at >= today_start,
                )
            ).scalar_one()
            or 0
        )
        degraded_rate = float(capacity.get("retrieval", {}).get("degraded_rate", 0.0) or 0.0)
        max_degraded_rate = float(getattr(settings, "ENTERPRISE_SLO_MAX_DEGRADED_RATE", 0.2) or 0.2)
        max_deferred_jobs = int(getattr(settings, "ENTERPRISE_SLO_MAX_DEFERRED_JOBS_PER_DAY", 200) or 200)
        alerts = list(capacity.get("alerts", []))
        if degraded_rate > max_degraded_rate:
            alerts.append("slo_degraded_rate_exceeded")
        if int(deferred_jobs_today) > max_deferred_jobs:
            alerts.append("slo_backpressure_deferrals_exceeded")
        if int(tenant_mismatch_count) > 0:
            alerts.append("tenant_integrity_violation_detected")
        if int(orphan_hit_count) > 0:
            alerts.append("retrieval_hit_orphan_records_detected")
        alerts = list(dict.fromkeys(alerts))
        if int(tenant_mismatch_count) > 0:
            status = "critical"
        elif alerts:
            status = "degraded"
        else:
            status = "healthy"
        return {
            "tenant_id": tenant_id,
            "window_minutes": int(window_minutes),
            "status": status,
            "slo": {
                "max_degraded_rate": max_degraded_rate,
                "max_deferred_jobs_per_day": max_deferred_jobs,
            },
            "integrity": {
                "tenant_mismatch_count": int(tenant_mismatch_count),
                "orphan_hit_count": int(orphan_hit_count),
            },
            "capacity": capacity,
            "alerts": alerts,
            "generated_at": now,
        }

    def get_dashboard_metrics(self, tenant_id: str) -> dict:
        version_rows = (
            self.db.execute(
                select(DocumentVersion.lifecycle_stage, func.count(DocumentVersion.id))
                .where(DocumentVersion.tenant_id == tenant_id, DocumentVersion.soft_deleted.is_(False))
                .group_by(DocumentVersion.lifecycle_stage)
            )
            .all()
        )
        lifecycle_counts = {str(stage or "unknown"): int(count or 0) for stage, count in version_rows}
        job_rows = (
            self.db.execute(
                select(IndexingJob.status, func.count(IndexingJob.id))
                .where(IndexingJob.tenant_id == tenant_id)
                .group_by(IndexingJob.status)
            )
            .all()
        )
        job_counts = {str(stage or "unknown"): int(count or 0) for stage, count in job_rows}
        promotion_rows = (
            self.db.execute(
                select(IndexPromotion.promotion_status, func.count(IndexPromotion.id))
                .where(IndexPromotion.tenant_id == tenant_id)
                .group_by(IndexPromotion.promotion_status)
            )
            .all()
        )
        promotion_counts = {str(stage or "unknown"): int(count or 0) for stage, count in promotion_rows}
        retrieval_summary = (
            self.db.execute(
                select(
                    func.count(RetrievalLog.id),
                    func.coalesce(func.avg(RetrievalLog.retrieval_latency_ms), 0),
                    func.coalesce(func.avg(RetrievalLog.retrieved_count), 0),
                ).where(RetrievalLog.tenant_id == tenant_id)
            )
            .one()
        )
        now = datetime.utcnow()
        current_start = now - timedelta(days=7)
        previous_start = now - timedelta(days=14)
        current_window_avg = (
            self.db.execute(
                select(func.coalesce(func.avg(RetrievalLog.retrieval_latency_ms), 0)).where(
                    RetrievalLog.tenant_id == tenant_id,
                    RetrievalLog.created_at >= current_start,
                )
            ).scalar_one()
            or 0
        )
        previous_window_avg = (
            self.db.execute(
                select(func.coalesce(func.avg(RetrievalLog.retrieval_latency_ms), 0)).where(
                    RetrievalLog.tenant_id == tenant_id,
                    RetrievalLog.created_at >= previous_start,
                    RetrievalLog.created_at < current_start,
                )
            ).scalar_one()
            or 0
        )
        degraded_count = (
            self.db.execute(
                select(func.count(RetrievalLog.id)).where(
                    RetrievalLog.tenant_id == tenant_id,
                    RetrievalLog.degraded_mode.is_(True),
                )
            ).scalar_one()
            or 0
        )
        total_queries = int(retrieval_summary[0] or 0)
        quality_ratio = 0.0
        if total_queries > 0:
            positive_count = (
                self.db.execute(
                    select(func.count(RetrievalLog.id)).where(
                        RetrievalLog.tenant_id == tenant_id,
                        RetrievalLog.retrieved_count > 0,
                    )
                ).scalar_one()
                or 0
            )
            quality_ratio = float(positive_count) / float(total_queries)
        drift_pct = 0.0
        if float(previous_window_avg or 0) > 0:
            drift_pct = ((float(current_window_avg) - float(previous_window_avg)) / float(previous_window_avg)) * 100.0
        alerts: list[str] = []
        if quality_ratio and quality_ratio < 0.6:
            alerts.append("low_retrieval_quality_ratio")
        if abs(float(drift_pct)) >= 20.0:
            alerts.append("retrieval_latency_drift_detected")
        if int(degraded_count) > 0 and total_queries > 0 and (int(degraded_count) / total_queries) > 0.2:
            alerts.append("high_degraded_mode_rate")
        facts = self.get_retrieval_facts(tenant_id=tenant_id, window_minutes=60)
        return {
            "versions": lifecycle_counts,
            "jobs": job_counts,
            "promotions": promotion_counts,
            "retrieval": {
                "query_count": total_queries,
                "avg_latency_ms": int(float(retrieval_summary[1] or 0)),
                "avg_retrieved_docs": float(retrieval_summary[2] or 0),
                "degraded_count": int(degraded_count),
                "quality_ratio": quality_ratio,
                "latency_drift_pct": drift_pct,
                "alerts": alerts,
            },
            "facts": facts,
        }

    def get_retrieval_facts(self, tenant_id: str, window_minutes: int = 60) -> dict:
        now = datetime.utcnow()
        window_start = now - timedelta(minutes=max(1, int(window_minutes)))
        rows = (
            self.db.execute(
                select(
                    RetrievalLog.retrieval_latency_ms,
                    RetrievalLog.retrieved_count,
                    RetrievalLog.degraded_mode,
                    RetrievalLog.id,
                ).where(
                    RetrievalLog.tenant_id == tenant_id,
                    RetrievalLog.created_at >= window_start,
                )
            )
            .all()
        )
        latencies = sorted([int(item[0] or 0) for item in rows])
        total = len(rows)
        degraded_count = sum(1 for _lat, _ret, degraded, _log_id in rows if bool(degraded))
        log_ids = [str(item[3]) for item in rows if item[3]]
        stage_rows = []
        if log_ids:
            stage_rows = (
                self.db.execute(
                    select(
                        RetrievalStageMetric.stage_name,
                        RetrievalStageMetric.latency_ms,
                        RetrievalStageMetric.outcome,
                    ).where(
                        RetrievalStageMetric.tenant_id == tenant_id,
                        RetrievalStageMetric.retrieval_log_id.in_(log_ids),
                    )
                )
                .all()
            )
        stage_latency: dict[str, list[int]] = {}
        stage_outcome: dict[str, dict[str, int]] = {}
        for stage_name, latency_ms, outcome in stage_rows:
            stage_key = str(stage_name or "unknown")
            try:
                parsed_latency = max(0, int(latency_ms or 0))
            except (TypeError, ValueError):
                parsed_latency = 0
            stage_latency.setdefault(stage_key, []).append(parsed_latency)
            outcome_bucket = stage_outcome.setdefault(stage_key, {})
            outcome_key = str(outcome or "unknown")
            outcome_bucket[outcome_key] = int(outcome_bucket.get(outcome_key, 0)) + 1
        stage_summary = {}
        for stage_name, values in stage_latency.items():
            ordered = sorted(values)
            stage_summary[stage_name] = {
                "p50_ms": self._percentile(ordered, 0.50),
                "p95_ms": self._percentile(ordered, 0.95),
                "p99_ms": self._percentile(ordered, 0.99),
                "count": len(ordered),
                "outcomes": stage_outcome.get(stage_name, {}),
            }
        return {
            "tenant_id": tenant_id,
            "window_minutes": int(window_minutes),
            "query_count": int(total),
            "latency_ms": {
                "p50": self._percentile(latencies, 0.50),
                "p95": self._percentile(latencies, 0.95),
                "p99": self._percentile(latencies, 0.99),
            },
            "degraded_rate": round((float(degraded_count) / float(total)) if total > 0 else 0.0, 4),
            "stage_latency": stage_summary,
            "generated_at": now,
        }

    def get_audit_retention_policy(self) -> dict:
        settings = get_settings()
        hot = int(getattr(settings, "RETRIEVAL_AUDIT_HOT_RETENTION_DAYS", 30) or 30)
        warm = int(getattr(settings, "RETRIEVAL_AUDIT_WARM_RETENTION_DAYS", 90) or 90)
        cold = int(getattr(settings, "RETRIEVAL_AUDIT_COLD_RETENTION_DAYS", 365) or 365)
        return {
            "policy_version": "retrieval-audit-retention-v1",
            "hot_retention_days": max(1, hot),
            "warm_retention_days": max(max(1, hot), warm),
            "cold_retention_days": max(max(max(1, hot), warm), cold),
            "enforcement": "scheduled_cleanup_and_compaction",
        }

    def get_document_lineage(self, tenant_id: str, document_id: str, limit: int = 500) -> dict:
        versions = (
            self.db.execute(
                select(DocumentVersion)
                .where(
                    DocumentVersion.tenant_id == tenant_id,
                    DocumentVersion.document_id == document_id,
                )
                .order_by(desc(DocumentVersion.version_no))
            )
            .scalars()
            .all()
        )
        artifacts = (
            self.db.execute(
                select(IngestionArtifact)
                .where(
                    IngestionArtifact.tenant_id == tenant_id,
                    IngestionArtifact.document_id == document_id,
                )
                .order_by(desc(IngestionArtifact.created_at))
                .limit(max(1, int(limit)))
            )
            .scalars()
            .all()
        )
        promotions = (
            self.db.execute(
                select(IndexPromotion)
                .where(
                    IndexPromotion.tenant_id == tenant_id,
                    IndexPromotion.document_id == document_id,
                )
                .order_by(desc(IndexPromotion.created_at))
                .limit(max(1, int(limit)))
            )
            .scalars()
            .all()
        )
        return {
            "versions": [
                {
                    "id": row.id,
                    "version_no": row.version_no,
                    "lifecycle_stage": row.lifecycle_stage,
                    "promotion_status": row.promotion_status,
                    "parser_version": row.parser_version,
                    "embedding_version": row.embedding_version,
                    "metadata_schema_version": row.metadata_schema_version,
                    "sparse_schema_version": row.sparse_schema_version,
                    "retrieval_policy_version": row.retrieval_policy_version,
                    "dense_asset_ready": row.dense_asset_ready,
                    "sparse_asset_ready": row.sparse_asset_ready,
                    "validation_passed": row.validation_passed,
                    "created_at": row.created_at,
                    "promoted_at": row.promoted_at,
                }
                for row in versions
            ],
            "artifacts": [
                {
                    "id": row.id,
                    "document_version_id": row.document_version_id,
                    "indexing_job_id": row.indexing_job_id,
                    "artifact_stage": row.artifact_stage,
                    "artifact_type": row.artifact_type,
                    "object_uri": row.object_uri,
                    "checksum_sha256": row.checksum_sha256,
                    "metadata_json": row.metadata_json if isinstance(row.metadata_json, dict) else {},
                    "created_at": row.created_at,
                }
                for row in artifacts
            ],
            "promotions": [
                {
                    "id": row.id,
                    "document_version_id": row.document_version_id,
                    "promotion_status": row.promotion_status,
                    "promotion_notes": row.promotion_notes,
                    "created_at": row.created_at,
                    "completed_at": row.completed_at,
                }
                for row in promotions
            ],
        }

    def get_unified_lineage_trace(self, tenant_id: str, document_id: str, limit: int = 200) -> dict:
        lineage = self.get_document_lineage(tenant_id=tenant_id, document_id=document_id, limit=limit)
        retrieval_logs = (
            self.db.execute(
                select(RetrievalLog)
                .where(RetrievalLog.tenant_id == tenant_id)
                .order_by(desc(RetrievalLog.created_at))
                .limit(max(1, int(limit)))
            )
            .scalars()
            .all()
        )
        retrieval_log_ids = [row.id for row in retrieval_logs]
        retrieval_hits = []
        if retrieval_log_ids:
            retrieval_hits = (
                self.db.execute(
                    select(RetrievalLogHit)
                    .where(RetrievalLogHit.retrieval_log_id.in_(retrieval_log_ids))
                    .where(RetrievalLogHit.document_id == document_id)
                    .order_by(desc(RetrievalLogHit.created_at))
                    .limit(max(1, int(limit)))
                )
                .scalars()
                .all()
            )
        return {
            "document_lineage": lineage,
            "retrieval_events": [
                {
                    "retrieval_log_id": row.id,
                    "query_text": row.query_text,
                    "retrieved_count": row.retrieved_count,
                    "retrieval_latency_ms": row.retrieval_latency_ms,
                    "created_at": row.created_at,
                }
                for row in retrieval_logs
            ],
            "retrieval_hits": [
                {
                    "retrieval_log_id": row.retrieval_log_id,
                    "hit_stage": row.hit_stage,
                    "rank_position": row.rank_position,
                    "document_version_id": row.document_version_id,
                    "parent_id": row.parent_id,
                    "child_id": row.child_id,
                    "content_uri": row.content_uri,
                    "metadata_digest": row.metadata_digest,
                    "metadata_json": {},
                    "created_at": row.created_at,
                }
                for row in retrieval_hits
            ],
        }

    def _to_hits(
        self,
        retrieval_log_id: str,
        tenant_id: str,
        stage: str,
        docs: Iterable[Document],
    ) -> list[RetrievalLogHit]:
        payload: list[RetrievalLogHit] = []
        for index, doc in enumerate(docs, start=1):
            metadata = apply_metadata_hierarchy(doc.metadata if isinstance(doc.metadata, dict) else {})
            content_uri = self._build_content_uri(metadata)
            payload.append(
                RetrievalLogHit(
                    retrieval_log_id=retrieval_log_id,
                    tenant_id=tenant_id,
                    hit_stage=stage,
                    rank_position=index,
                    document_id=str(metadata.get("document_id") or metadata.get("file_id") or "") or None,
                    document_version_id=str(metadata.get("document_version_id") or "") or None,
                    parent_id=str(metadata.get("parent_id") or "") or None,
                    child_id=str(metadata.get("child_id") or metadata.get("chunk_id") or "") or None,
                    score=metadata.get("lexical_score") if stage == "bm25_child" else metadata.get("vector_score"),
                    lexical_score=metadata.get("lexical_score"),
                    vector_score=metadata.get("vector_score"),
                    score_explanation=metadata.get("score_explanation"),
                    content_uri=content_uri,
                    metadata_digest=self._metadata_digest(metadata),
                )
            )
        return payload

    def _to_stage_metrics(self, retrieval_log_id: str, tenant_id: str, request_flags: dict) -> list[RetrievalStageMetric]:
        stage_metrics = request_flags.get("stage_metrics") if isinstance(request_flags, dict) else None
        if not isinstance(stage_metrics, dict):
            return []
        rows: list[RetrievalStageMetric] = []
        for stage_name, payload in stage_metrics.items():
            if not isinstance(payload, dict):
                continue
            try:
                latency_ms = max(0, int(payload.get("latency_ms") or 0))
            except (TypeError, ValueError):
                latency_ms = 0
            rows.append(
                RetrievalStageMetric(
                    retrieval_log_id=retrieval_log_id,
                    tenant_id=tenant_id,
                    stage_name=str(stage_name or "unknown"),
                    latency_ms=latency_ms,
                    outcome=str(payload.get("outcome") or "unknown"),
                )
            )
        return rows

    def _compact_request_flags(self, request_metadata: dict) -> dict:
        metadata = request_metadata if isinstance(request_metadata, dict) else {}
        allowed = {
            "degraded_mode",
            "query_count",
            "fanout_used",
            "rerank_used",
            "citations_required",
            "retriever_provider",
            "tenant_id",
            "dense_retrieval_latency_ms",
            "sparse_retrieval_latency_ms",
            "retrieval_mode",
            "query_intent",
            "effective_latency_budget_ms",
            "merge_latency_ms",
            "stage_metrics",
            "query_planning_enabled",
            "query_planning_deterministic_only",
            "query_planning_rewrite_enabled",
            "query_planning_section_expansion_enabled",
            "query_planning_max_queries",
        }
        compact = {k: metadata.get(k) for k in allowed if k in metadata}
        compact["metadata_digest"] = self._metadata_digest(metadata)
        return compact

    def _percentile(self, values: list[int], pct: float) -> int:
        if not values:
            return 0
        if len(values) == 1:
            return int(values[0])
        rank = max(0.0, min(1.0, pct))
        idx = int(round((len(values) - 1) * rank))
        return int(values[idx])

    def _metadata_digest(self, metadata: dict) -> str:
        payload = metadata if isinstance(metadata, dict) else {}
        normalized = json.dumps(payload, sort_keys=True, ensure_ascii=True, default=str)
        return hashlib.sha256(normalized.encode("utf-8")).hexdigest()

    def _build_content_uri(self, metadata: dict) -> str | None:
        document_id = str(metadata.get("document_id") or metadata.get("file_id") or "").strip()
        chunk_id = str(metadata.get("child_id") or metadata.get("chunk_id") or "").strip()
        section = str(metadata.get("section_path") or metadata.get("section") or "").strip()
        if document_id and chunk_id:
            return f"doc://{document_id}#chunk={chunk_id}"
        if document_id and section:
            return f"doc://{document_id}#section={section}"
        return None
