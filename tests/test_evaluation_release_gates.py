import json
import os
import unittest
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace
from uuid import uuid4
from unittest.mock import patch

from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

os.environ.setdefault("JWT_SECRET_KEY", "test-jwt-secret-key")
os.environ.setdefault("DATABASE_URL", "sqlite:///./test_evaluation_release_gates.db")
os.environ.setdefault("API_KEY_ENCRYPTION_KEY", "wUZ2v38ibYWdx-NcMa-qcMS0kE4aSYXnQ9uKd2LxjM4=")

from app.core.database import Base
from app.models.benchmark_case import BenchmarkCase
from app.models.benchmark_run import BenchmarkRun
from app.models.benchmark_run_case_result import BenchmarkRunCaseResult
from app.models.benchmark_suite import BenchmarkSuite
from app.models.retrieval_log import RetrievalLog
from app.models.retrieval_log_hit import RetrievalLogHit
from app.models.thread import Thread
from app.models.thread_state_manifest import ThreadStateManifest
from app.schemas.evaluation import BenchmarkCaseInput, BenchmarkSuiteCreateRequest, RetrievalEvaluationRequest
from app.schemas.release import ReleaseReadinessRequest
from app.services.release_readiness_service import ReleaseReadinessService
from app.services.retrieval_evaluation_service import RetrievalEvaluationService


class BenchmarkStorageAndMetricsTests(unittest.TestCase):
    def setUp(self) -> None:
        self.engine = create_engine(
            "sqlite://",
            connect_args={"check_same_thread": False},
            poolclass=StaticPool,
        )
        Base.metadata.create_all(
            self.engine,
            tables=[
                BenchmarkSuite.__table__,
                BenchmarkCase.__table__,
                BenchmarkRun.__table__,
                BenchmarkRunCaseResult.__table__,
                RetrievalLog.__table__,
                RetrievalLogHit.__table__,
                Thread.__table__,
                ThreadStateManifest.__table__,
            ],
        )
        self.Session = sessionmaker(bind=self.engine)
        self.tenant_id = "12345678-1234-5678-1234-567812345678"

    def tearDown(self) -> None:
        self.engine.dispose()

    def test_benchmark_storage_and_judged_metrics(self) -> None:
        session = self.Session()
        try:
            service = RetrievalEvaluationService(session)
            suite = service.create_benchmark_suite(
                tenant_id=self.tenant_id,
                payload=BenchmarkSuiteCreateRequest(
                    suite_name="enterprise-foundation",
                    suite_version="2026.04",
                    description="Core retrieval benchmark",
                    revision_under_test="retrieval-rev-a",
                ),
            )
            self.assertEqual(suite.suite_name, "enterprise-foundation")
            saved_cases = service.upsert_benchmark_cases(
                tenant_id=self.tenant_id,
                suite_id=suite.id,
                cases=[
                    BenchmarkCaseInput(
                        case_key="citation-case-1",
                        scenario_type="citation",
                        query_text="What does citation case 1 say?",
                        expected_document_ids=["doc-1"],
                        expected_citations=["doc1"],
                        content_family="pdf",
                        retrieval_revision="retrieval-rev-a",
                        index_revision="index-rev-a",
                    )
                ],
            )
            self.assertEqual(len(saved_cases), 1)

            thread_id = str(uuid4())
            run_id = str(uuid4())
            manifest_uri = f"db://thread-manifests/{thread_id}"
            payload = {
                "latest_values": {
                    "messages": [
                        {"role": "assistant", "content": "The answer is in [doc1]."}
                    ],
                    "retrieved_docs": [{"page_content": "The answer is in document one."}],
                }
            }
            session.add(
                Thread(
                    thread_id=thread_id,
                    owner_id=self.tenant_id,
                    state_manifest_uri=manifest_uri,
                )
            )
            session.add(
                ThreadStateManifest(
                    thread_id=thread_id,
                    manifest_uri=manifest_uri,
                    payload_json=payload,
                )
            )
            session.add(
                RetrievalLog(
                    tenant_id=self.tenant_id,
                    user_id=self.tenant_id,
                    thread_id=thread_id,
                    run_id=run_id,
                    query_text="What does citation case 1 say?",
                    selected_document_ids=[],
                    request_flags={"retrieval_revision": "retrieval-rev-a"},
                    vector_hit_count=1,
                    bm25_hit_count=0,
                    parent_hit_count=0,
                    retrieved_count=1,
                    retrieval_latency_ms=120,
                    created_at=datetime.now(timezone.utc) - timedelta(minutes=1),
                )
            )
            session.flush()
            log_row = session.query(RetrievalLog).filter_by(run_id=run_id).first()
            session.add(
                RetrievalLogHit(
                    retrieval_log_id=log_row.id,
                    tenant_id=self.tenant_id,
                    hit_stage="final_context",
                    rank_position=1,
                    document_id="doc-1",
                    content_uri="doc://doc-1#section=main",
                )
            )
            session.commit()

            report = service.run_evaluation(
                tenant_id=self.tenant_id,
                request=RetrievalEvaluationRequest(
                    benchmark_suite_id=suite.id,
                    benchmark_suite_version="2026.04",
                    retrieval_revision="retrieval-rev-a",
                    index_revision="index-rev-a",
                    rank_k=5,
                    min_recall_at_k=0.5,
                    min_mrr=0.3,
                    min_ndcg=0.4,
                    min_groundedness_score=0.1,
                    min_semantic_groundedness_score=0.1,
                    min_citation_precision=0.5,
                    min_citation_support_score=0.5,
                    min_pass_rate=0.8,
                    limit=50,
                ),
            )
            self.assertEqual(report.summary.total_cases, 1)
            self.assertGreaterEqual(report.summary.avg_recall_at_k, 1.0)
            self.assertGreaterEqual(report.summary.avg_mrr, 1.0)
            self.assertGreaterEqual(report.summary.avg_ndcg, 1.0)
            self.assertGreaterEqual(report.summary.avg_semantic_groundedness_score, 0.1)
            self.assertGreaterEqual(report.summary.avg_citation_support_score, 0.5)
            self.assertTrue(report.summary.passed_gate)
            self.assertTrue(bool(report.benchmark_run_id))
        finally:
            session.close()


class ReleaseGateBenchmarkCoverageTests(unittest.TestCase):
    def test_release_readiness_blocks_on_low_benchmark_coverage(self) -> None:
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
                benchmark_run_id="run-1",
                summary=SimpleNamespace(
                    total_cases=100,
                    pass_rate=0.95,
                    passed_gate=True,
                    benchmark_coverage_rate=0.4,
                    avg_semantic_groundedness_score=0.9,
                    avg_citation_support_score=0.9,
                ),
                model_dump=lambda mode="json": {
                    "summary": {
                        "total_cases": 100,
                        "pass_rate": 0.95,
                        "passed_gate": True,
                        "benchmark_coverage_rate": 0.4,
                        "avg_semantic_groundedness_score": 0.9,
                        "avg_citation_support_score": 0.9,
                    }
                },
            )
            fake_capacity = {
                "retrieval": {"latency_ms": {"p95": 700, "p95_regression_pct": 1.0}, "degraded_rate": 0.0, "p95_budget_ms": 1200},
                "ingestion": {"deferred_jobs_today": 0, "pending_jobs": 0, "failed_promotions_window": 0},
                "alerts": [],
            }
            fake_reliability = {"status": "healthy", "integrity": {"tenant_mismatch_count": 0, "orphan_hit_count": 0}}
            settings = SimpleNamespace(
                ENTERPRISE_EVAL_MIN_GROUNDEDNESS=0.35,
                ENTERPRISE_EVAL_MIN_CITATION_PRECISION=0.6,
                ENTERPRISE_EVAL_MIN_CITATION_SUPPORT=0.6,
                ENTERPRISE_EVAL_MIN_RECALL_AT_K=0.5,
                ENTERPRISE_EVAL_MIN_MRR=0.3,
                ENTERPRISE_EVAL_MIN_NDCG=0.45,
                ENTERPRISE_EVAL_MIN_SEMANTIC_GROUNDEDNESS=0.45,
                ENTERPRISE_EVAL_MIN_PASS_RATE=0.85,
                ENTERPRISE_RELEASE_MIN_EVAL_CASES=50,
                ENTERPRISE_RELEASE_REQUIRE_SECURITY_HEADERS=True,
                ENTERPRISE_RELEASE_MAX_P95_LATENCY_MS=1200,
                ENTERPRISE_SLO_MAX_DEGRADED_RATE=0.2,
                ENTERPRISE_SLO_MAX_DEFERRED_JOBS_PER_DAY=200,
                ENTERPRISE_SLO_MAX_QUEUE_BACKLOG=20,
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
                    request=ReleaseReadinessRequest(
                        benchmark_suite_id="suite-1",
                        benchmark_suite_version="2026.04",
                        min_benchmark_coverage_rate=0.9,
                        window_minutes=60,
                        evaluation_limit=200,
                    ),
                )
            self.assertFalse(report.release_ready)
            self.assertIn("insufficient_benchmark_coverage", report.blockers)
            self.assertIn("revision_under_test", report.evidence)
        finally:
            session.close()
            engine.dispose()

    def test_release_readiness_blocks_on_low_semantic_quality(self) -> None:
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
                benchmark_run_id="run-2",
                summary=SimpleNamespace(
                    total_cases=200,
                    pass_rate=0.95,
                    passed_gate=True,
                    benchmark_coverage_rate=1.0,
                    avg_semantic_groundedness_score=0.2,
                    avg_citation_support_score=0.9,
                ),
                model_dump=lambda mode="json": {
                    "summary": {
                        "total_cases": 200,
                        "pass_rate": 0.95,
                        "passed_gate": True,
                        "benchmark_coverage_rate": 1.0,
                        "avg_semantic_groundedness_score": 0.2,
                        "avg_citation_support_score": 0.9,
                    }
                },
            )
            fake_capacity = {
                "retrieval": {"latency_ms": {"p95": 400, "p95_regression_pct": 0.0}, "degraded_rate": 0.0, "p95_budget_ms": 1200},
                "ingestion": {"deferred_jobs_today": 0, "pending_jobs": 0, "failed_promotions_window": 0},
                "alerts": [],
            }
            fake_reliability = {"status": "healthy", "integrity": {"tenant_mismatch_count": 0, "orphan_hit_count": 0}}
            settings = SimpleNamespace(
                ENTERPRISE_EVAL_MIN_GROUNDEDNESS=0.35,
                ENTERPRISE_EVAL_MIN_SEMANTIC_GROUNDEDNESS=0.45,
                ENTERPRISE_EVAL_MIN_CITATION_PRECISION=0.6,
                ENTERPRISE_EVAL_MIN_CITATION_SUPPORT=0.6,
                ENTERPRISE_EVAL_MIN_RECALL_AT_K=0.5,
                ENTERPRISE_EVAL_MIN_MRR=0.3,
                ENTERPRISE_EVAL_MIN_NDCG=0.45,
                ENTERPRISE_EVAL_MIN_PASS_RATE=0.85,
                ENTERPRISE_RELEASE_MIN_EVAL_CASES=50,
                ENTERPRISE_RELEASE_REQUIRE_SECURITY_HEADERS=True,
                ENTERPRISE_RELEASE_MAX_P95_LATENCY_MS=1200,
                ENTERPRISE_SLO_MAX_DEGRADED_RATE=0.2,
                ENTERPRISE_SLO_MAX_DEFERRED_JOBS_PER_DAY=200,
                ENTERPRISE_SLO_MAX_QUEUE_BACKLOG=20,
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
                    request=ReleaseReadinessRequest(window_minutes=60, evaluation_limit=200),
                )
            self.assertFalse(report.release_ready)
            self.assertIn("semantic_groundedness_below_threshold", report.blockers)
        finally:
            session.close()
            engine.dispose()


if __name__ == "__main__":
    unittest.main()
