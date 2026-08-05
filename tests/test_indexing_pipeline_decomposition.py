import os
import unittest
from uuid import uuid4
from unittest.mock import patch

from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

os.environ.setdefault("JWT_SECRET_KEY", "test-jwt-secret-key")
os.environ.setdefault("DATABASE_URL", "sqlite:///./test_indexing_pipeline_decomposition.db")
os.environ.setdefault("API_KEY_ENCRYPTION_KEY", "wUZ2v38ibYWdx-NcMa-qcMS0kE4aSYXnQ9uKd2LxjM4=")

from app.core.database import Base
from app.core.exceptions import AppException
from app.models.indexing_job import IndexingJob
from app.queue import redis_queue
from app.repositories.indexing_job_repository import IndexingJobRepository
from app.worker.indexing_profiles import resolve_content_family, resolve_index_profile


class QueueDurabilityTests(unittest.TestCase):
    def test_document_queue_requires_durable_configuration(self) -> None:
        with patch.object(redis_queue.settings, "INDEXING_QUEUE_ENFORCE_DURABLE", True), patch.object(
            redis_queue.settings,
            "REDIS_URI",
            None,
        ):
            with self.assertRaises(AppException):
                redis_queue.enqueue_document_indexing("doc-1", "job-1", priority=3)

    def test_queue_name_separated_by_workload(self) -> None:
        captured_names: list[str] = []

        class _FakeRqJob:
            id = "rq-job-1"

        class _FakeQueue:
            def __init__(self, name: str):
                self.name = name
                self.connection = object()

            def enqueue(self, *_args, **_kwargs):
                return _FakeRqJob()

        def _fake_get_queue(name: str):
            captured_names.append(name)
            return _FakeQueue(name)

        with patch.object(redis_queue.settings, "INDEXING_QUEUE_ENFORCE_DURABLE", False), patch(
            "app.queue.redis_queue.get_queue",
            side_effect=_fake_get_queue,
        ), patch("app.queue.redis_queue._has_active_worker", return_value=True):
            redis_queue.enqueue_document_indexing("doc-1", "job-1", priority=1)
            redis_queue.enqueue_document_indexing("doc-2", "job-2", priority=5)
            redis_queue.enqueue_url_indexing("doc-url", "job-url", config={}, force_update=False)
        self.assertIn(str(redis_queue.settings.INDEXING_QUEUE_DOCUMENT_REALTIME), captured_names)
        self.assertIn(str(redis_queue.settings.INDEXING_QUEUE_DOCUMENT_BATCH), captured_names)
        self.assertIn(str(redis_queue.settings.INDEXING_QUEUE_URL), captured_names)


class AtomicLeaseTests(unittest.TestCase):
    def setUp(self) -> None:
        self.engine = create_engine(
            "sqlite://",
            connect_args={"check_same_thread": False},
            poolclass=StaticPool,
        )
        Base.metadata.create_all(self.engine, tables=[IndexingJob.__table__])
        self.Session = sessionmaker(bind=self.engine)

    def tearDown(self) -> None:
        self.engine.dispose()

    def _create_job(self) -> str:
        session = self.Session()
        try:
            repo = IndexingJobRepository(session)
            job = IndexingJob(
                document_id=str(uuid4()),
                tenant_id=str(uuid4()),
                job_type="batch_index",
                priority=3,
                status="pending",
                attempts=0,
                idempotency_key=f"k-{uuid4()}",
                resume_from_stage="raw",
            )
            repo.create(job)
            return str(job.id)
        finally:
            session.close()

    def test_lease_claim_is_single_owner(self) -> None:
        job_id = self._create_job()
        session = self.Session()
        try:
            repo = IndexingJobRepository(session)
            j1 = repo.get_by_id(job_id)
            self.assertTrue(repo.claim_lease(j1, lease_owner="worker-a", lease_seconds=120))
            fresh = repo.get_by_id(job_id)
            self.assertFalse(repo.claim_lease(fresh, lease_owner="worker-b", lease_seconds=120))
        finally:
            session.close()

    def test_stage_and_heartbeat_update_requires_owner(self) -> None:
        job_id = self._create_job()
        session = self.Session()
        try:
            repo = IndexingJobRepository(session)
            job = repo.get_by_id(job_id)
            self.assertTrue(repo.claim_lease(job, lease_owner="worker-a", lease_seconds=120))
            self.assertTrue(repo.update_stage_and_heartbeat(job, stage="normalized", lease_owner="worker-a", lease_seconds=120))
            self.assertFalse(repo.update_stage_and_heartbeat(job, stage="dense_assets", lease_owner="worker-b", lease_seconds=120))
        finally:
            session.close()


class IndexProfileTests(unittest.TestCase):
    def test_content_family_resolution(self) -> None:
        self.assertEqual(resolve_content_family("pdf"), "pdf")
        self.assertEqual(resolve_content_family("url", "https://example.com/a"), "web")
        self.assertEqual(resolve_content_family("csv"), "csv")
        self.assertEqual(resolve_content_family("xlsx"), "excel")
        self.assertEqual(resolve_content_family("txt"), "text")

    def test_profile_override_and_versioning(self) -> None:
        fake_settings = type(
            "FakeSettings",
            (),
            {
                "INDEXING_PROFILE_DEFAULT_VERSION": "v3",
                "INDEXING_PROFILE_OVERRIDES_JSON": '{"pdf":{"version":"v9","normalize_chunk_size":3000,"child_chunk_size":333}}',
            },
        )()
        profile = resolve_index_profile(fake_settings, "pdf")
        self.assertEqual(profile.version, "v9")
        self.assertEqual(profile.normalize_chunk_size, 3000)
        self.assertEqual(profile.child_chunk_size, 333)


if __name__ == "__main__":
    unittest.main()
