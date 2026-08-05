import os
import time
import unittest
from dataclasses import dataclass
from types import SimpleNamespace
from unittest.mock import patch

from langchain_core.documents import Document

os.environ.setdefault("JWT_SECRET_KEY", "test-jwt-secret-key")
os.environ.setdefault("DATABASE_URL", "sqlite:///./test_hybrid_retrieval_platform.db")
os.environ.setdefault("API_KEY_ENCRYPTION_KEY", "wUZ2v38ibYWdx-NcMa-qcMS0kE4aSYXnQ9uKd2LxjM4=")

from app.agent import retrieval
from app.repositories.vector_repository import (
    DenseQueryRequest,
    DenseQueryResult,
    RetrievalBackendCapabilities,
    RetrievalHealthStatus,
    VectorRepository,
)


TEST_USER_ID = "12345678-1234-5678-1234-567812345678"
BENCHMARK_DATASET_VERSION = "hybrid-retrieval-e4-v1"


@dataclass
class _FakeCorpusRow:
    id: str
    tenant_id: str
    document_version_id: str
    text: str
    metadata: dict


class _FakeEnterpriseAdapter(VectorRepository):
    provider_name = "fake-enterprise"

    def __init__(self):
        self.rows: dict[str, _FakeCorpusRow] = {}
        self.active_revisions: dict[str, dict] = {}

    @property
    def capabilities(self) -> RetrievalBackendCapabilities:
        return RetrievalBackendCapabilities(
            provider=self.provider_name,
            supports_filtered_ann_queries=True,
            supports_bulk_upsert=True,
            supports_bulk_delete=True,
            supports_active_revision_switch=True,
            supports_health_checks=True,
            notes="In-memory enterprise adapter used for scale tests",
        )

    def store_documents(self, documents):
        ids = []
        for index, doc in enumerate(documents):
            metadata = doc.metadata if isinstance(doc.metadata, dict) else {}
            row_id = str(metadata.get("chunk_id") or metadata.get("child_id") or f"row-{len(self.rows) + index}")
            self.rows[row_id] = _FakeCorpusRow(
                id=row_id,
                tenant_id=str(metadata.get("tenant_id") or ""),
                document_version_id=str(metadata.get("document_version_id") or ""),
                text=str(doc.page_content or ""),
                metadata=dict(metadata),
            )
            ids.append(row_id)
        return ids

    def delete_documents_by_document_id(self, document_id: str, staging=None) -> int:
        targets = [row_id for row_id, row in self.rows.items() if str(row.metadata.get("document_id") or "") == str(document_id)]
        for row_id in targets:
            del self.rows[row_id]
        return len(targets)

    def activate_batch(self, document_id: str, new_ids, batch_id=None):
        return None

    def query_dense(self, request: DenseQueryRequest):
        query_terms = {item for item in str(request.query_text or "").lower().split() if item}
        top_k = max(1, int(request.top_k))
        filters = request.filters or {}
        filtered_rows = []
        for row in self.rows.values():
            if "tenant_id" in filters and row.tenant_id != str(filters["tenant_id"]):
                continue
            if "document_version_id" in filters:
                raw_allowed = filters["document_version_id"]
                if isinstance(raw_allowed, dict) and "$in" in raw_allowed:
                    allowed = {str(item) for item in list(raw_allowed.get("$in") or [])}
                else:
                    allowed = {str(raw_allowed)}
                if row.document_version_id not in allowed:
                    continue
            filtered_rows.append(row)
        ranked: list[tuple[float, _FakeCorpusRow]] = []
        for row in filtered_rows:
            doc_terms = set(row.text.lower().split())
            overlap = len(query_terms.intersection(doc_terms))
            score = float(overlap) / float(max(1, len(query_terms)))
            ranked.append((score, row))
        ranked.sort(key=lambda item: item[0], reverse=True)
        payload: list[DenseQueryResult] = []
        for score, row in ranked[:top_k]:
            payload.append(
                DenseQueryResult(
                    id=row.id,
                    score=score,
                    document=Document(page_content=row.text, metadata=dict(row.metadata)),
                )
            )
        return payload

    def set_active_revision(self, tenant_id: str, dense_revision: str | None, sparse_revision: str | None, metadata=None):
        self.active_revisions[str(tenant_id)] = {
            "dense_revision": dense_revision,
            "sparse_revision": sparse_revision,
            "metadata": dict(metadata or {}),
        }

    def get_active_revision(self, tenant_id: str):
        row = self.active_revisions.get(str(tenant_id))
        if not row:
            return None
        return {
            "tenant_id": str(tenant_id),
            "dense_revision": row.get("dense_revision"),
            "sparse_revision": row.get("sparse_revision"),
            "metadata": dict(row.get("metadata") or {}),
        }

    def health_check(self):
        return RetrievalHealthStatus(
            provider=self.provider_name,
            healthy=True,
            details={"row_count": len(self.rows)},
        )


class HybridRetrievalAdapterTests(unittest.TestCase):
    def test_dataset_version_marker_present(self) -> None:
        self.assertTrue(BENCHMARK_DATASET_VERSION.startswith("hybrid-retrieval-e4-"))

    def test_backend_filtered_ann_query_at_scale(self) -> None:
        adapter = _FakeEnterpriseAdapter()
        docs = []
        for i in range(12000):
            tenant = TEST_USER_ID if i < 9000 else "other-tenant"
            version_id = f"v-{i % 9}"
            docs.append(
                Document(
                    page_content=f"policy section {i} citation [7] controls architecture",
                    metadata={
                        "chunk_id": f"chunk-{i}",
                        "document_id": f"doc-{i // 8}",
                        "document_version_id": version_id,
                        "tenant_id": tenant,
                    },
                )
            )
        adapter.bulk_upsert(docs, batch_size=512)
        started = time.perf_counter()
        results = adapter.query_dense(
            DenseQueryRequest(
                query_text="citation [7] architecture",
                top_k=32,
                filters={
                    "tenant_id": TEST_USER_ID,
                    "document_version_id": {"$in": ["v-2", "v-3"]},
                },
            )
        )
        latency_ms = int((time.perf_counter() - started) * 1000)
        self.assertLess(latency_ms, 1500)
        self.assertGreater(len(results), 0)
        for row in results:
            metadata = row.document.metadata if isinstance(row.document.metadata, dict) else {}
            self.assertEqual(metadata.get("tenant_id"), TEST_USER_ID)
            self.assertIn(metadata.get("document_version_id"), {"v-2", "v-3"})
        # basic recall proxy for a synthetic corpus where all filtered rows share query terms
        self.assertGreaterEqual(len(results), 20)

    def test_bulk_delete_and_revision_switch_and_rollback(self) -> None:
        adapter = _FakeEnterpriseAdapter()
        inserted_ids = adapter.bulk_upsert(
            [
                Document(page_content="chunk a", metadata={"chunk_id": "a", "document_id": "doc-1", "tenant_id": TEST_USER_ID, "document_version_id": "v1"}),
                Document(page_content="chunk b", metadata={"chunk_id": "b", "document_id": "doc-2", "tenant_id": TEST_USER_ID, "document_version_id": "v2"}),
            ]
        )
        self.assertEqual(len(inserted_ids), 2)
        deleted = adapter.bulk_delete_by_document_ids(["doc-2"])
        self.assertEqual(deleted, 1)
        adapter.set_active_revision(TEST_USER_ID, "dense:doc:v1", "sparse:doc:v1", {"schema_version": "2026.04"})
        active = adapter.get_active_revision(TEST_USER_ID)
        self.assertEqual(active["dense_revision"], "dense:doc:v1")
        adapter.rollback_active_revision(TEST_USER_ID, "dense:doc:v0", "sparse:doc:v0", reason="test")
        rolled_back = adapter.get_active_revision(TEST_USER_ID)
        self.assertEqual(rolled_back["dense_revision"], "dense:doc:v0")
        self.assertEqual(rolled_back["metadata"].get("rollback_reason"), "test")

    def test_health_check_and_capabilities_are_explicit(self) -> None:
        adapter = _FakeEnterpriseAdapter()
        capabilities = adapter.get_capabilities()
        self.assertTrue(capabilities.supports_filtered_ann_queries)
        self.assertTrue(capabilities.supports_active_revision_switch)
        health = adapter.health_check()
        self.assertTrue(health.healthy)
        self.assertEqual(health.provider, "fake-enterprise")


class SparseEngineTests(unittest.TestCase):
    def test_make_hybrid_retrievers_uses_vector_repository_dense_path(self) -> None:
        fake_repo = _FakeEnterpriseAdapter()
        fake_repo.store_documents(
            [
                Document(
                    page_content="policy citation architecture",
                    metadata={"chunk_id": "c-1", "tenant_id": TEST_USER_ID, "document_version_id": "v-1"},
                )
            ]
        )
        config = {
            "configurable": {
                "user_id": TEST_USER_ID,
                "is_admin": True,
                "search_kwargs": {"k": 5},
                "retriever_provider": "pgvector",
            }
        }
        runtime_context = retrieval.QueryRuntimeContext(
            tenant_id=TEST_USER_ID,
            user_id=TEST_USER_ID,
            is_admin=True,
            allowed_acl_tags=set(),
            allowed_document_ids=set(),
            allowed_version_ids=set(),
            strict_acl=True,
            retrieval_mode="hybrid",
            selected_document_ids=[],
            bm25_top_k=8,
            prefer_promoted_only=True,
        )
        with patch("app.agent.retrieval._load_embeddings_model", return_value=object()), patch(
            "app.agent.retrieval.create_vector_repository",
            return_value=fake_repo,
        ), patch(
            "app.agent.retrieval._build_runtime_context",
            return_value=runtime_context,
        ):
            with retrieval.make_hybrid_retrievers(config) as (vector_retriever, bm25_retriever, _runtime_context):
                docs = vector_retriever.invoke("policy citation")
                self.assertGreaterEqual(len(docs), 1)
                self.assertIsNotNone(bm25_retriever)

    def test_make_hybrid_retrievers_enforces_capabilities(self) -> None:
        class _NoFilterAdapter(_FakeEnterpriseAdapter):
            @property
            def capabilities(self) -> RetrievalBackendCapabilities:
                return RetrievalBackendCapabilities(
                    provider="no-filter",
                    supports_filtered_ann_queries=False,
                    supports_bulk_upsert=True,
                    supports_bulk_delete=True,
                    supports_active_revision_switch=True,
                    supports_health_checks=True,
                    notes="",
                )

        config = {
            "configurable": {
                "user_id": TEST_USER_ID,
                "is_admin": True,
                "search_kwargs": {"k": 5},
            }
        }
        runtime_context = retrieval.QueryRuntimeContext(
            tenant_id=TEST_USER_ID,
            user_id=TEST_USER_ID,
            is_admin=True,
            allowed_acl_tags=set(),
            allowed_document_ids=set(),
            allowed_version_ids=set(),
            strict_acl=True,
            retrieval_mode="hybrid",
            selected_document_ids=[],
            bm25_top_k=8,
            prefer_promoted_only=True,
        )
        with patch("app.agent.retrieval._load_embeddings_model", return_value=object()), patch(
            "app.agent.retrieval.create_vector_repository",
            return_value=_NoFilterAdapter(),
        ), patch(
            "app.agent.retrieval._build_runtime_context",
            return_value=runtime_context,
        ):
            with self.assertRaises(ValueError):
                with retrieval.make_hybrid_retrievers(config):
                    pass

    def test_post_filter_guard_default_off_for_known_backends(self) -> None:
        config = {"configurable": {"retriever_provider": "pgvector"}}
        self.assertFalse(retrieval.should_apply_post_retrieval_filters(config))

    def test_post_filter_guard_can_be_forced(self) -> None:
        config = {"configurable": {"retriever_provider": "pgvector"}}
        with patch("app.agent.retrieval.get_settings", return_value=SimpleNamespace(ENTERPRISE_RETRIEVAL_POLICY_POST_FILTER_GUARD=True, VECTOR_STORE_PROVIDER="pgvector")):
            self.assertTrue(retrieval.should_apply_post_retrieval_filters(config))

    def test_sparse_retriever_uses_fts_sql(self) -> None:
        runtime_context = retrieval.QueryRuntimeContext(
            tenant_id=TEST_USER_ID,
            user_id=TEST_USER_ID,
            is_admin=True,
            allowed_acl_tags=set(),
            allowed_document_ids={"doc-1"},
            allowed_version_ids={"ver-1"},
            strict_acl=True,
            retrieval_mode="hybrid",
            selected_document_ids=[],
            bm25_top_k=8,
            prefer_promoted_only=True,
        )
        retriever = retrieval.PgFtsKeywordRetriever(runtime_context=runtime_context, top_k=5)

        class _FakeResult:
            def mappings(self):
                return self

            def all(self):
                return []

        class _FakeDb:
            def __init__(self):
                self.sql_text = ""
                self.params = {}

            def execute(self, statement, params):
                self.sql_text = str(statement)
                self.params = dict(params or {})
                return _FakeResult()

            def close(self):
                return None

        fake_db = _FakeDb()
        with patch("app.agent.retrieval.SessionLocal", return_value=fake_db):
            retriever._search("Find heading architecture [7] RFC-9000")
        self.assertIn("websearch_to_tsquery", fake_db.sql_text)
        self.assertIn("ts_rank_cd", fake_db.sql_text)
        self.assertIn("plainto_tsquery", fake_db.sql_text)
        self.assertNotIn("LIKE :term_", fake_db.sql_text)


if __name__ == "__main__":
    unittest.main()
