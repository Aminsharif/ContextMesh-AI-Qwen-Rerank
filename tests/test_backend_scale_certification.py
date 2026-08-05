import os
import unittest
from pathlib import Path

os.environ.setdefault("JWT_SECRET_KEY", "test-jwt-secret-key")
os.environ.setdefault("DATABASE_URL", "sqlite:///./test_backend_scale_certification.db")
os.environ.setdefault("API_KEY_ENCRYPTION_KEY", "wUZ2v38ibYWdx-NcMa-qcMS0kE4aSYXnQ9uKd2LxjM4=")

from app.services.backend_scale_certification_service import (
    evaluate_backend,
    evaluate_scenario,
    load_scale_suite,
    run_scale_certification,
)


class BackendScaleCertificationTests(unittest.TestCase):
    def test_load_scale_suite_and_execute_with_thresholds(self) -> None:
        suite = load_scale_suite(
            Path("d:/chatbot_project/ContextMesh-AI/app/scripts/filtered_ann_scale_suite.json")
        )
        self.assertEqual(str(suite.get("suite_name")), "filtered-ann-scale-certification")

        def execute_query(scenario: dict):
            scenario_id = str(scenario.get("scenario_id"))
            if scenario_id == "tenant-and-version-filtered-retrieval":
                return (["doc-1", "doc-2", "doc-3"], ["doc-1", "doc-2"], 900)
            return (["doc-5", "doc-6"], ["doc-6", "doc-5"], 1000)

        report = run_scale_certification(
            provider="pgvector",
            suite=suite,
            execute_query=execute_query,
        )
        self.assertTrue(report["passed"])
        self.assertEqual(report["provider"], "pgvector")
        self.assertEqual(report["failed_scenarios"], 0)

    def test_fail_when_latency_or_recall_below_threshold(self) -> None:
        scenario_report = evaluate_scenario(
            scenario_id="s1",
            ranked_doc_ids=["d1", "d2"],
            relevant_doc_ids=["d3"],
            latency_ms=1800,
            top_k=2,
            min_recall_at_k=0.5,
            max_p95_latency_ms=1200,
        )
        self.assertFalse(scenario_report["passed"])
        backend_report = evaluate_backend("qdrant", [scenario_report])
        self.assertFalse(backend_report["passed"])
        self.assertEqual(backend_report["failed_scenarios"], 1)

    def test_backend_specific_coverage_matrix(self) -> None:
        providers = ["pgvector", "qdrant", "weaviate", "pinecone"]
        for provider in providers:
            backend = evaluate_backend(
                provider=provider,
                scenario_reports=[
                    {
                        "scenario_id": "tenant-and-version-filtered-retrieval",
                        "passed": True,
                    },
                    {
                        "scenario_id": "strict-acl-filtered-retrieval",
                        "passed": True,
                    },
                ],
            )
            self.assertTrue(backend["passed"])
            self.assertEqual(backend["provider"], provider)


if __name__ == "__main__":
    unittest.main()
