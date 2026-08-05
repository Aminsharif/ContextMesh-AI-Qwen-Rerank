import os
import unittest
from datetime import datetime, timedelta, timezone

from sqlalchemy import create_engine, text
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

os.environ.setdefault("JWT_SECRET_KEY", "test-jwt-secret-key")
os.environ.setdefault("DATABASE_URL", "sqlite:///./test_thread_state_storage.db")
os.environ.setdefault("API_KEY_ENCRYPTION_KEY", "wUZ2v38ibYWdx-NcMa-qcMS0kE4aSYXnQ9uKd2LxjM4=")

from app.core.database import Base
from app.models.thread import Thread
from app.models.thread_state_manifest import ThreadStateManifest
from app.services import thread_state_storage


class ThreadStateStorageTests(unittest.TestCase):
    def setUp(self) -> None:
        self.engine = create_engine(
            "sqlite://",
            connect_args={"check_same_thread": False},
            poolclass=StaticPool,
        )
        Base.metadata.create_all(self.engine, tables=[Thread.__table__, ThreadStateManifest.__table__])
        self.Session = sessionmaker(bind=self.engine)
        with self.Session() as db:
            db.add(Thread(thread_id="thread-1", owner_id="owner-1", metadata_json={"user_id": "owner-1"}))
            db.commit()

    def tearDown(self) -> None:
        self.engine.dispose()

    def test_roundtrip_save_and_load_manifest(self) -> None:
        with self.Session() as db:
            uri = thread_state_storage.save_manifest(
                thread_id="thread-1",
                payload={"latest_values": {"k": "v"}, "history": [{"metadata": {"run_id": "r-1"}}]},
                db=db,
            )
            db.commit()
            self.assertTrue(uri.startswith("db://thread-manifests/thread-1"))
            loaded_by_id = thread_state_storage.load_manifest_by_thread_id("thread-1", db=db)
            loaded_by_uri = thread_state_storage.load_manifest_by_uri(uri, db=db)
            self.assertEqual(loaded_by_id.get("latest_values", {}).get("k"), "v")
            self.assertEqual(loaded_by_uri.get("history", [])[0].get("metadata", {}).get("run_id"), "r-1")

    def test_retention_cleanup_removes_expired_rows(self) -> None:
        with self.Session() as db:
            thread_state_storage.save_manifest(
                thread_id="thread-1",
                payload={"latest_values": {"a": 1}},
                db=db,
            )
            db.flush()
            db.execute(
                text(
                    "UPDATE thread_state_manifests SET expires_at = :expires_at WHERE thread_id = :thread_id"
                ),
                {"expires_at": datetime.now(timezone.utc) - timedelta(days=1), "thread_id": "thread-1"},
            )
            db.commit()
            result = thread_state_storage.run_retention_cleanup(owner_id="owner-1", db=db)
            db.commit()
            self.assertEqual(int(result.get("removed_manifests", 0)), 1)
            self.assertEqual(thread_state_storage.load_manifest_by_thread_id("thread-1", db=db), {})


if __name__ == "__main__":
    unittest.main()
