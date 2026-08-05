import os
import unittest
from types import SimpleNamespace
from unittest.mock import patch

from langchain_core.documents import Document
from langchain_core.messages import HumanMessage

os.environ.setdefault("JWT_SECRET_KEY", "test-jwt-secret-key")
os.environ.setdefault("DATABASE_URL", "sqlite:///./test_retrieval_regressions.db")
os.environ.setdefault("API_KEY_ENCRYPTION_KEY", "wUZ2v38ibYWdx-NcMa-qcMS0kE4aSYXnQ9uKd2LxjM4=")

from app.agent.configuration import IndexConfiguration
from app.agent import retrieval
from app.agent.graph import graph


TEST_USER_ID = "12345678-1234-5678-1234-567812345678"
ACCURACY_BASELINE_VERSION = "retrieval-e3-v1"


class _FakeExecuteResult:
    def mappings(self):
        return self

    def all(self):
        return []


class _FakeDbForSqlRetriever:
    def __init__(self):
        self.sql_text = ""
        self.params = {}

    def execute(self, statement, params):
        self.sql_text = str(statement)
        self.params = dict(params or {})
        return _FakeExecuteResult()

    def close(self):
        return None


class _FakeSqlSessionFactory:
    def __init__(self):
        self.db = _FakeDbForSqlRetriever()

    def __call__(self):
        return self.db


class RetrievalFoundationTests(unittest.TestCase):
    def test_accuracy_baseline_version_is_defined(self) -> None:
        self.assertTrue(ACCURACY_BASELINE_VERSION.startswith("retrieval-e3-"))

    def test_eligible_version_rows_no_2000_limit(self) -> None:
        tracker = {"limit_called": False}
        fallback_rows = [
            SimpleNamespace(id=f"v{i}", document_id=f"d{i}", created_at=i)
            for i in range(2501)
        ]

        class FakeQuery:
            def __init__(self, rows):
                self.rows = rows

            def filter(self, *_args, **_kwargs):
                return self

            def order_by(self, *_args, **_kwargs):
                return self

            def limit(self, *_args, **_kwargs):
                tracker["limit_called"] = True
                return self

            def all(self):
                return list(self.rows)

        class FakeDb:
            def __init__(self):
                self.call_count = 0

            def query(self, _model):
                self.call_count += 1
                if self.call_count == 1:
                    return FakeQuery([])
                return FakeQuery(fallback_rows)

        rows = retrieval._eligible_version_rows(FakeDb(), TEST_USER_ID)
        self.assertEqual(len(rows), 2501)
        self.assertFalse(tracker["limit_called"])

    def test_sql_keyword_retriever_uses_backend_lifecycle_filters(self) -> None:
        runtime_context = retrieval.QueryRuntimeContext(
            tenant_id=TEST_USER_ID,
            user_id=TEST_USER_ID,
            is_admin=True,
            allowed_acl_tags=set(),
            allowed_document_ids={f"d{i}" for i in range(3005)},
            allowed_version_ids={f"v{i}" for i in range(3005)},
            strict_acl=True,
            retrieval_mode="hybrid",
            selected_document_ids=[],
            bm25_top_k=8,
            prefer_promoted_only=True,
        )
        retriever = retrieval.SqlKeywordRetriever(runtime_context=runtime_context, top_k=3)
        fake_factory = _FakeSqlSessionFactory()
        with patch("app.agent.retrieval.SessionLocal", fake_factory):
            docs = retriever._search("show citation [12]")
        self.assertEqual(docs, [])
        self.assertNotIn("IN :version_ids", fake_factory.db.sql_text)
        self.assertNotIn("version_ids", fake_factory.db.params)
        self.assertIn("dv.legal_hold = false", fake_factory.db.sql_text)
        self.assertIn("dv.schema_compatibility != 'requires_migration'", fake_factory.db.sql_text)
        self.assertIn("dv.dense_asset_ready = true", fake_factory.db.sql_text)
        self.assertIn("dv.sparse_asset_ready = true", fake_factory.db.sql_text)

    def test_tenant_search_kwargs_pushes_acl_lifecycle_and_selection(self) -> None:
        config = IndexConfiguration(user_id=TEST_USER_ID, search_kwargs={})
        runtime_context = retrieval.QueryRuntimeContext(
            tenant_id=TEST_USER_ID,
            user_id=TEST_USER_ID,
            is_admin=False,
            allowed_acl_tags={"team:a"},
            allowed_document_ids={"doc-2", "doc-3"},
            allowed_version_ids={"ver-1"},
            strict_acl=True,
            retrieval_mode="dense_only",
            selected_document_ids=["doc-1", "doc-2"],
            bm25_top_k=8,
            prefer_promoted_only=True,
        )
        kwargs = retrieval._tenant_search_kwargs(config, runtime_context)
        filt = kwargs["filter"]
        self.assertEqual(filt["tenant_id"], TEST_USER_ID)
        self.assertEqual(filt["user_id"], TEST_USER_ID)
        self.assertEqual(filt["document_id"], {"$in": ["doc-2"]})
        self.assertEqual(filt["acl_tags"], {"$in": ["team:a"]})
        self.assertEqual(filt["lifecycle_stage"], "promoted")
        self.assertEqual(filt["promotion_status"], "promoted")
        self.assertTrue(filt["validation_passed"])
        self.assertTrue(filt["dense_asset_ready"])
        self.assertNotIn("sparse_asset_ready", filt)

    def test_tenant_search_kwargs_selected_ids_not_truncated(self) -> None:
        selected_ids = [f"doc-{i}" for i in range(2505)]
        config = IndexConfiguration(user_id=TEST_USER_ID, search_kwargs={})
        runtime_context = retrieval.QueryRuntimeContext(
            tenant_id=TEST_USER_ID,
            user_id=TEST_USER_ID,
            is_admin=True,
            allowed_acl_tags=set(),
            allowed_document_ids=set(selected_ids),
            allowed_version_ids=set(),
            strict_acl=True,
            retrieval_mode="hybrid",
            selected_document_ids=selected_ids,
            bm25_top_k=8,
            prefer_promoted_only=False,
        )
        kwargs = retrieval._tenant_search_kwargs(config, runtime_context)
        self.assertEqual(len(kwargs["filter"]["document_id"]["$in"]), 2505)

    def test_filter_documents_by_index_policy_handles_large_sets(self) -> None:
        docs = [
            Document(
                page_content=f"doc content {i}",
                metadata={
                    "document_id": f"d{i}",
                    "document_version_id": f"v{i}",
                },
            )
            for i in range(3001)
        ]
        runtime_context = retrieval.QueryRuntimeContext(
            tenant_id=TEST_USER_ID,
            user_id=TEST_USER_ID,
            is_admin=True,
            allowed_acl_tags=set(),
            allowed_document_ids={f"d{i}" for i in range(3001)},
            allowed_version_ids={f"v{i}" for i in range(3001)},
            strict_acl=True,
            retrieval_mode="hybrid",
            selected_document_ids=[],
            bm25_top_k=8,
            prefer_promoted_only=True,
        )
        filtered = retrieval.filter_documents_by_index_policy(
            docs,
            {"configurable": {"user_id": TEST_USER_ID}},
            runtime_context,
        )
        self.assertEqual(len(filtered), 3001)

    def test_section_query_scoring_prefers_matching_section(self) -> None:
        query = "What is in the conclusion section?"
        conclusion_doc = Document(page_content="The final answer.", metadata={"section": "Conclusion"})
        intro_doc = Document(page_content="Opening context.", metadata={"section": "Introduction"})
        self.assertGreater(
            retrieval._section_overlap_score(query, conclusion_doc),
            retrieval._section_overlap_score(query, intro_doc),
        )

    def test_citation_query_scoring_prefers_exact_marker(self) -> None:
        query = "Explain [7]"
        cited_doc = Document(page_content="[7] Core reference entry", metadata={})
        uncited_doc = Document(page_content="Core reference entry", metadata={})
        self.assertGreater(
            retrieval._citation_overlap_score(query, cited_doc),
            retrieval._citation_overlap_score(query, uncited_doc),
        )

    def test_filename_query_detection(self) -> None:
        self.assertTrue(graph._is_document_name_query("Summarize Q4-plan.pdf"))
        self.assertFalse(graph._is_document_name_query("Summarize quarterly planning"))


class QueryPlanningPolicyTests(unittest.IsolatedAsyncioTestCase):
    async def test_generate_queries_can_be_disabled_by_policy(self) -> None:
        state = {"user_query": "explain architectural tradeoffs", "messages": []}
        config = {
            "configurable": {
                "user_id": TEST_USER_ID,
                "search_kwargs": {"query_planning": {"enabled": False}},
            }
        }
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
        self.assertEqual(len(result["queries"]), 1)
        self.assertEqual(result["queries"][0], "explain architectural tradeoffs")

    async def test_rewrite_question_can_be_disabled_by_policy(self) -> None:
        state = {"messages": [HumanMessage(content="Rewrite this question please")]}
        config = {
            "configurable": {
                "user_id": TEST_USER_ID,
                "search_kwargs": {"query_planning": {"enabled": True, "rewrite_enabled": False}},
            }
        }
        settings = SimpleNamespace(
            ENTERPRISE_ENABLE_QUERY_OPTIMIZER=True,
            ENTERPRISE_ENABLE_LLM_QUERY_EXPANSION=False,
        )
        with patch("app.agent.graph.graph.get_settings", return_value=settings), patch(
            "app.agent.graph.graph.get_stream_writer",
            return_value=(lambda _payload: None),
        ):
            result = await graph.rewrite_question(state, config)
        self.assertEqual(result["rewritten_question"], "Rewrite this question please")


if __name__ == "__main__":
    unittest.main()
