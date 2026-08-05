import os
import unittest
from types import SimpleNamespace
from unittest.mock import patch

from langchain_core.documents import Document

os.environ.setdefault("JWT_SECRET_KEY", "test-jwt-secret-key")
os.environ.setdefault("DATABASE_URL", "sqlite:///./test_rerank_context_packing.db")
os.environ.setdefault("API_KEY_ENCRYPTION_KEY", "wUZ2v38ibYWdx-NcMa-qcMS0kE4aSYXnQ9uKd2LxjM4=")

from app.agent.graph import graph


class RerankBenchmarkSuiteTests(unittest.TestCase):
    def test_run_rerank_quality_benchmark_outputs_release_gate(self) -> None:
        cases = [
            {
                "relevant_ids": ["a", "b"],
                "enabled_ranked_ids": ["a", "x", "b"],
                "disabled_ranked_ids": ["x", "y", "a"],
                "enabled_groundedness": 0.8,
                "disabled_groundedness": 0.6,
                "enabled_citation_accuracy": 1.0,
                "disabled_citation_accuracy": 0.5,
            },
            {
                "relevant_ids": ["k1"],
                "enabled_ranked_ids": ["k1", "z1"],
                "disabled_ranked_ids": ["z1", "k1"],
                "enabled_groundedness": 0.9,
                "disabled_groundedness": 0.85,
                "enabled_citation_accuracy": 1.0,
                "disabled_citation_accuracy": 1.0,
            },
        ]
        report = graph.run_rerank_quality_benchmark(cases=cases, k=2)
        self.assertEqual(report["total_cases"], 2)
        self.assertIn("deltas", report)
        self.assertIn("thresholds", report)
        self.assertTrue(report["release_gate_passed"])


class RerankServiceFallbackTests(unittest.IsolatedAsyncioTestCase):
    async def test_service_unavailable_has_explicit_fallback_metadata(self) -> None:
        state = {
            "user_query": "policy citation [7]",
            "retrieved_docs": [
                Document(page_content="alpha", metadata={"document_id": "d1"}),
                Document(page_content="beta", metadata={"document_id": "d2"}),
                Document(page_content="gamma", metadata={"document_id": "d3"}),
            ],
        }
        config = {"configurable": {"user_id": "", "search_kwargs": {}}}
        settings = SimpleNamespace(
            ENTERPRISE_RERANK_ENABLED=True,
            ENTERPRISE_TENANT_MAX_DAILY_RERANK_DOCS=0,
            ENTERPRISE_TENANT_MAX_DAILY_MODEL_TOKENS=0,
            ENTERPRISE_MAX_RERANK_DOCS=40,
        )
        policy = {
            "execution_mode": "service",
            "service_url": "http://localhost:9999/rerank",
            "service_timeout_ms": 250,
            "fail_open": True,
            "max_docs": 3,
            "result_docs": 2,
            "score_threshold": 0.2,
        }
        class _FakeBudgetResult:
            def scalar_one(self):
                return 0

        class _FakeBudgetDb:
            def execute(self, *_args, **_kwargs):
                return _FakeBudgetResult()

            def close(self):
                return None

        with patch("app.agent.graph.graph.get_settings", return_value=settings), patch(
            "app.agent.graph.graph._rerank_policy",
            return_value=policy,
        ), patch(
            "app.agent.graph.graph.get_stream_writer",
            return_value=(lambda _payload: None),
        ), patch(
            "app.agent.graph.graph.SessionLocal",
            return_value=_FakeBudgetDb(),
        ), patch(
            "app.agent.graph.graph._remote_rerank_documents",
            side_effect=RuntimeError("service down"),
        ), patch(
            "app.agent.graph.graph._cpu_rank_documents",
            return_value=(state["retrieved_docs"], [9, 7, 5]),
        ):
            result = await graph.rerank_documents(state, config)
        self.assertEqual(result["reranked_count"], 2)
        self.assertTrue(result["rerank_metadata"]["service_unavailable"])
        self.assertTrue(result["rerank_metadata"]["fallback_used"])


class ContextPackingPolicyTests(unittest.TestCase):
    def test_hybrid_family_policy_switches_for_tabular_docs(self) -> None:
        settings = SimpleNamespace(
            ENTERPRISE_CONTEXT_PACKING_STRATEGY="section_stitch",
            ENTERPRISE_CONTEXT_DOCS=6,
            ENTERPRISE_CONTEXT_MAX_DOC_CHARS=2000,
        )
        config = {"configurable": {"user_id": "u1", "search_kwargs": {"context_packing": {"strategy": "hybrid_family"}}}}
        docs = [Document(page_content="row one", metadata={"content_family": "csv"})]
        policy = graph._context_packing_policy(config, settings, docs)
        self.assertEqual(policy["strategy"], "flat_topk")


if __name__ == "__main__":
    unittest.main()
