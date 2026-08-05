import os
import unittest
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace
from unittest.mock import patch

from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

os.environ.setdefault("JWT_SECRET_KEY", "test-jwt-secret-key")
os.environ.setdefault("DATABASE_URL", "sqlite:///./test_observability_slo_audit.db")
os.environ.setdefault("API_KEY_ENCRYPTION_KEY", "wUZ2v38ibYWdx-NcMa-qcMS0kE4aSYXnQ9uKd2LxjM4=")

from app.agent.graph import graph
from app.core.database import Base
from app.models.index_promotion import IndexPromotion
from app.models.indexing_job import IndexingJob
from app.models.retrieval_log import RetrievalLog
from app.models.retrieval_stage_metric import RetrievalStageMetric
from app.schemas.release import ReleaseReadinessRequest
from app.services.release_readiness_service import ReleaseReadinessService
from app.services.retrieval_audit_service import RetrievalAuditService


class ObservabilityAuditFactsTests(unittest.TestCase):
    def setUp(self) -> None:
        self.engine = create_engine(
            "sqlite://",
            connect_args={"check_same_thread": False},
            poolclass=StaticPool,
        )
        Base.metadata.create_all(
            self.engine,
            tables=[
                RetrievalLog.__table__,
                RetrievalStageMetric.__table__,
                IndexingJob.__table__,
                IndexPromotion.__table__,
            ],
        )
        self.Session = sessionmaker(bind=self.engine)
        self.tenant_id = "12345678-1234-5678-1234-567812345678"
        self.user_id = self.tenant_id

    def tearDown(self) -> None:
        self.engine.dispose()

    def test_retrieval_facts_and_capacity_include_stage_latency_and_alerts(self) -> None:
        session = self.Session()
        try:
            now = datetime.now(timezone.utc)
            session.add_all(
                [
                    RetrievalLog(
                        tenant_id=self.tenant_id,
                        user_id=self.user_id,
                        query_text="q1",
                        selected_document_ids=[],
                        request_flags={
                            "degraded_mode": True,
                            "stage_metrics": {
                                "rewrite": {"latency_ms": 12, "outcome": "success"},
                                "query_generation": {"latency_ms": 21, "outcome": "deterministic"},
                                "retrieval": {"latency_ms": 450, "outcome": "degraded"},
                            },
                        },
                        vector_hit_count=2,
                        bm25_hit_count=1,
                        parent_hit_count=1,
                        retrieved_count=1,
                        retrieval_latency_ms=500,
                        degraded_mode=True,
                        created_at=now - timedelta(minutes=5),
                    ),
                    RetrievalLog(
                        tenant_id=self.tenant_id,
                        user_id=self.user_id,
                        query_text="q2",
                        selected_document_ids=[],
                        request_flags={
                            "degraded_mode": False,
                            "stage_metrics": {
                                "rewrite": {"latency_ms": 15, "outcome": "success"},
                                "query_generation": {"latency_ms": 25, "outcome": "success"},
                                "retrieval": {"latency_ms": 1400, "outcome": "success"},
                            },
                        },
                        vector_hit_count=4,
                        bm25_hit_count=2,
                        parent_hit_count=2,
                        retrieved_count=2,
                        retrieval_latency_ms=1600,
                        degraded_mode=False,
                        created_at=now - timedelta(minutes=2),
                    ),
                    IndexingJob(
                        document_id="11111111-1111-1111-1111-111111111111",
                        tenant_id=self.tenant_id,
                        job_type="batch_index",
                        priority=3,
                        status="pending",
                        attempts=0,
                        current_stage="embed",
                        idempotency_key="ik-1",
                        created_at=now - timedelta(minutes=1),
                    ),
                    IndexPromotion(
                        tenant_id=self.tenant_id,
                        document_version_id="22222222-2222-2222-2222-222222222222",
                        document_id="33333333-3333-3333-3333-333333333333",
                        to_vector_namespace="ns",
                        promotion_status="failed",
                        created_at=now - timedelta(minutes=1),
                    ),
                ]
            )
            session.flush()
            rows = session.query(RetrievalLog).filter(RetrievalLog.tenant_id == self.tenant_id).all()
            by_query = {row.query_text: row for row in rows}
            session.add_all(
                [
                    RetrievalStageMetric(
                        retrieval_log_id=by_query["q1"].id,
                        tenant_id=self.tenant_id,
                        stage_name="rewrite",
                        latency_ms=12,
                        outcome="success",
                    ),
                    RetrievalStageMetric(
                        retrieval_log_id=by_query["q1"].id,
                        tenant_id=self.tenant_id,
                        stage_name="retrieval",
                        latency_ms=450,
                        outcome="degraded",
                    ),
                    RetrievalStageMetric(
                        retrieval_log_id=by_query["q2"].id,
                        tenant_id=self.tenant_id,
                        stage_name="rewrite",
                        latency_ms=15,
                        outcome="success",
                    ),
                    RetrievalStageMetric(
                        retrieval_log_id=by_query["q2"].id,
                        tenant_id=self.tenant_id,
                        stage_name="retrieval",
                        latency_ms=1400,
                        outcome="success",
                    ),
                ]
            )
            session.commit()
            service = RetrievalAuditService(session)
            settings = SimpleNamespace(
                ENTERPRISE_RETRIEVAL_LATENCY_BUDGET_MS=900,
                ENTERPRISE_SLO_MAX_QUEUE_BACKLOG=0,
                ENTERPRISE_SLO_MAX_FAILED_PROMOTIONS_PER_WINDOW=0,
                ENTERPRISE_SLO_P95_REGRESSION_PCT=1.0,
                ENTERPRISE_LOAD_HIGH_PENDING_JOBS=0,
            )
            with patch("app.services.retrieval_audit_service.get_settings", return_value=settings):
                facts = service.get_retrieval_facts(self.tenant_id, window_minutes=60)
                capacity = service.get_capacity_metrics(self.tenant_id, window_minutes=60)
            self.assertEqual(facts["query_count"], 2)
            self.assertIn("rewrite", facts["stage_latency"])
            self.assertIn("retrieval", facts["stage_latency"])
            self.assertIn("p95_latency_over_budget", capacity["alerts"])
        finally:
            session.close()

    def test_retention_policy_is_ordered(self) -> None:
        session = self.Session()
        try:
            service = RetrievalAuditService(session)
            settings = SimpleNamespace(
                RETRIEVAL_AUDIT_HOT_RETENTION_DAYS=7,
                RETRIEVAL_AUDIT_WARM_RETENTION_DAYS=30,
                RETRIEVAL_AUDIT_COLD_RETENTION_DAYS=365,
            )
            with patch("app.services.retrieval_audit_service.get_settings", return_value=settings):
                policy = service.get_audit_retention_policy()
            self.assertEqual(policy["policy_version"], "retrieval-audit-retention-v1")
            self.assertGreaterEqual(policy["warm_retention_days"], policy["hot_retention_days"])
            self.assertGreaterEqual(policy["cold_retention_days"], policy["warm_retention_days"])
        finally:
            session.close()


class ReleaseReadinessOpsHealthTests(unittest.TestCase):
    def test_release_readiness_contains_query_and_ingest_health(self) -> None:
        engine = create_engine(
            "sqlite://",
            connect_args={"check_same_thread": False},
            poolclass=StaticPool,
        )
        Session = sessionmaker(bind=engine)
        session = Session()
        try:
            service = ReleaseReadinessService(session)
            fake_eval = SimpleNamespace(
                summary=SimpleNamespace(
                    total_cases=100,
                    pass_rate=0.95,
                    passed_gate=True,
                    benchmark_coverage_rate=1.0,
                    avg_semantic_groundedness_score=0.9,
                    avg_citation_support_score=0.9,
                ),
                model_dump=lambda mode="json": {
                    "summary": {
                        "total_cases": 100,
                        "pass_rate": 0.95,
                        "passed_gate": True,
                        "benchmark_coverage_rate": 1.0,
                        "avg_semantic_groundedness_score": 0.9,
                        "avg_citation_support_score": 0.9,
                    }
                },
            )
            fake_capacity = {
                "retrieval": {
                    "latency_ms": {"p95": 800, "p95_regression_pct": 1.0},
                    "degraded_rate": 0.01,
                    "p95_budget_ms": 1000,
                },
                "ingestion": {
                    "running_jobs": 1,
                    "pending_jobs": 1,
                    "deferred_jobs_today": 0,
                    "failed_promotions_window": 0,
                },
                "alerts": [],
            }
            fake_reliability = {"status": "healthy", "integrity": {"tenant_mismatch_count": 0, "orphan_hit_count": 0}}
            settings = SimpleNamespace(
                ENTERPRISE_EVAL_MIN_GROUNDEDNESS=0.35,
                ENTERPRISE_EVAL_MIN_SEMANTIC_GROUNDEDNESS=0.45,
                ENTERPRISE_EVAL_MIN_CITATION_COVERAGE=1.0,
                ENTERPRISE_EVAL_MIN_PASS_RATE=0.85,
                ENTERPRISE_EVAL_MIN_CITATION_SUPPORT=0.6,
                ENTERPRISE_RELEASE_MIN_EVAL_CASES=10,
                ENTERPRISE_RELEASE_REQUIRE_SECURITY_HEADERS=True,
                ENTERPRISE_RELEASE_MAX_P95_LATENCY_MS=0,
                ENTERPRISE_SLO_MAX_DEGRADED_RATE=0.2,
                ENTERPRISE_SLO_MAX_DEFERRED_JOBS_PER_DAY=200,
                ENTERPRISE_SLO_MAX_QUEUE_BACKLOG=10,
                ENTERPRISE_SLO_MAX_FAILED_PROMOTIONS_PER_WINDOW=5,
                ENTERPRISE_SLO_P95_REGRESSION_PCT=20.0,
                ENTERPRISE_SECURITY_HEADERS_ENABLED=True,
            )
            with patch("app.services.release_readiness_service.get_settings", return_value=settings), patch.object(
                service.eval_service,
                "run_evaluation",
                return_value=fake_eval,
            ), patch.object(
                service.audit_service,
                "get_capacity_metrics",
                return_value=fake_capacity,
            ), patch.object(
                service.audit_service,
                "get_reliability_posture",
                return_value=fake_reliability,
            ):
                report = service.build_report(
                    tenant_id="tenant-1",
                    request=ReleaseReadinessRequest(window_minutes=60, evaluation_limit=50),
                )
            self.assertTrue(report.release_ready)
            self.assertIn("ops_dashboard", report.evidence)
            self.assertIn("query_health", report.evidence["ops_dashboard"])
            self.assertIn("ingest_health", report.evidence["ops_dashboard"])
        finally:
            session.close()
            engine.dispose()


class GraphStageMetricsTests(unittest.IsolatedAsyncioTestCase):
    async def test_generate_queries_emits_stage_metrics(self) -> None:
        state = {"user_query": "find section summary", "messages": []}
        config = {"configurable": {"user_id": "tenant-a", "search_kwargs": {"query_planning": {"enabled": False}}}}
        settings = SimpleNamespace(
            ENTERPRISE_ENABLE_QUERY_OPTIMIZER=True,
            ENTERPRISE_MAX_QUERIES_FAST_PATH=2,
            ENTERPRISE_ENABLE_LLM_QUERY_EXPANSION=False,
            ENTERPRISE_AUX_LLM_TIMEOUT_SECONDS=8,
        )
        with patch("app.agent.graph.graph.get_settings", return_value=settings), patch(
            "app.agent.graph.graph.get_stream_writer",
            return_value=(lambda _payload: None),
        ):
            result = await graph.generate_queries(state, config)
        self.assertIn("stage_metrics", result)
        self.assertIn("query_generation", result["stage_metrics"])


if __name__ == "__main__":
    unittest.main()
