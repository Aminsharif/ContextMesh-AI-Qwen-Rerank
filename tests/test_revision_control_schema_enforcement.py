import inspect
import os
import unittest

from sqlalchemy import text

os.environ.setdefault("JWT_SECRET_KEY", "test-jwt-secret-key")
os.environ.setdefault("DATABASE_URL", "sqlite:///./test_revision_control_schema_enforcement.db")
os.environ.setdefault("API_KEY_ENCRYPTION_KEY", "wUZ2v38ibYWdx-NcMa-qcMS0kE4aSYXnQ9uKd2LxjM4=")

from app.core.database import Base, engine, SessionLocal
from app.repositories.vector_repository import (
    ChromaVectorRepository,
    PgVectorRepository,
    PineconeVectorRepository,
    QdrantVectorRepository,
    VectorRepository,
    WeaviateVectorRepository,
)


class _SharedRevisionRepository(VectorRepository):
    provider_name = "shared-test"

    def store_documents(self, documents):
        return []

    def delete_documents_by_document_id(self, document_id: str, staging=None) -> int:
        return 0

    def activate_batch(self, document_id: str, new_ids, batch_id=None) -> None:
        return None

    def query_dense(self, request):
        return []


class RevisionControlSchemaTests(unittest.TestCase):
    def setUp(self) -> None:
        Base.metadata.create_all(bind=engine)

    def tearDown(self) -> None:
        with SessionLocal() as db:
            db.execute(text("DELETE FROM vector_active_revisions"))
            db.commit()

    def test_set_get_and_rollback_use_shared_revision_state(self) -> None:
        repo = _SharedRevisionRepository()
        tenant_id = "12345678-1234-5678-1234-567812345678"
        repo.set_active_revision(
            tenant_id=tenant_id,
            dense_revision="dense:rev:1",
            sparse_revision="sparse:rev:1",
            metadata={"source": "promotion"},
        )
        active = repo.get_active_revision(tenant_id)
        self.assertIsNotNone(active)
        self.assertEqual(active["dense_revision"], "dense:rev:1")
        self.assertEqual(active["sparse_revision"], "sparse:rev:1")
        self.assertEqual(active["backend_provider"], "shared-test")

        repo.rollback_active_revision(
            tenant_id=tenant_id,
            dense_revision="dense:rev:0",
            sparse_revision="sparse:rev:0",
            reason="manual_rollback",
        )
        rolled_back = repo.get_active_revision(tenant_id)
        self.assertIsNotNone(rolled_back)
        self.assertEqual(rolled_back["dense_revision"], "dense:rev:0")
        self.assertEqual(rolled_back["metadata"].get("rollback_reason"), "manual_rollback")

    def test_runtime_create_table_removed_from_pgvector_revision_setter(self) -> None:
        source = inspect.getsource(PgVectorRepository.set_active_revision)
        self.assertNotIn("CREATE TABLE IF NOT EXISTS vector_active_revisions", source)

    def test_all_backends_report_revision_switch_capability(self) -> None:
        backends = [
            WeaviateVectorRepository(weaviate_url="https://example", weaviate_api_key="token"),
            ChromaVectorRepository(persist_directory="./.tmp_chroma", collection_name="test"),
            PineconeVectorRepository(api_key="x", environment="test", index_name="idx", namespace="ns"),
            QdrantVectorRepository(url="http://localhost:6333", api_key=None, collection_name="idx"),
            PgVectorRepository(connection_string="sqlite:///./tmp_pgvector.db", collection_name="idx"),
        ]
        for backend in backends:
            self.assertTrue(backend.get_capabilities().supports_active_revision_switch)


if __name__ == "__main__":
    unittest.main()
