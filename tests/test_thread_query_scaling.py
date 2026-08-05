import os
import unittest
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch

from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

os.environ.setdefault("JWT_SECRET_KEY", "test-jwt-secret-key")
os.environ.setdefault("DATABASE_URL", "sqlite:///./test_thread_query_scaling.db")
os.environ.setdefault("API_KEY_ENCRYPTION_KEY", "wUZ2v38ibYWdx-NcMa-qcMS0kE4aSYXnQ9uKd2LxjM4=")

from app.core.database import Base
from app.models.thread import Thread
from app.services import langgraph_service


class ThreadQueryScalingTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self) -> None:
        self.engine = create_engine(
            "sqlite://",
            connect_args={"check_same_thread": False},
            poolclass=StaticPool,
        )
        Base.metadata.create_all(self.engine, tables=[Thread.__table__])
        self.Session = sessionmaker(bind=self.engine)
        now = datetime.now(timezone.utc)
        with self.Session() as db:
            rows = []
            for i in range(0, 1500):
                owner_id = "owner-1" if i < 1200 else "other-owner"
                rows.append(
                    Thread(
                        thread_id=f"thread-{i:05d}",
                        owner_id=owner_id,
                        metadata_json={"user_id": owner_id, "team": "alpha" if i % 2 == 0 else "beta"},
                        status="idle" if i % 3 else "busy",
                        created_at=now - timedelta(minutes=i),
                        updated_at=now - timedelta(seconds=i),
                    )
                )
            db.add_all(rows)
            db.commit()

    def tearDown(self) -> None:
        self.engine.dispose()

    async def test_search_threads_sql_pagination_and_filtering(self) -> None:
        user = SimpleNamespace(id="owner-1")
        with patch("app.services.langgraph_service.SessionLocal", self.Session):
            rows = await langgraph_service.search_threads(
                {
                    "status": "idle",
                    "metadata": {"team": "alpha"},
                    "sort_by": "updated_at",
                    "sort_order": "desc",
                    "limit": 40,
                    "offset": 20,
                    "include_values": False,
                },
                user,
            )
        self.assertEqual(len(rows), 40)
        for row in rows:
            self.assertEqual(row["metadata"].get("user_id"), "owner-1")
            self.assertEqual(row["metadata"].get("team"), "alpha")
            self.assertEqual(row["status"], "idle")
            self.assertEqual(row["values"], {})

    async def test_search_threads_avoids_hydration_when_not_requested(self) -> None:
        user = SimpleNamespace(id="owner-1")
        with patch("app.services.langgraph_service.SessionLocal", self.Session), patch(
            "app.services.langgraph_service._load_state_values",
            new=AsyncMock(return_value={"k": "v"}),
        ) as load_state:
            rows = await langgraph_service.search_threads({"limit": 25, "offset": 0, "include_values": False}, user)
        self.assertEqual(len(rows), 25)
        self.assertEqual(load_state.await_count, 0)

    async def test_search_threads_can_opt_in_to_values(self) -> None:
        user = SimpleNamespace(id="owner-1")
        with patch("app.services.langgraph_service.SessionLocal", self.Session), patch(
            "app.services.langgraph_service._load_state_values",
            new=AsyncMock(return_value={"state": "ok"}),
        ) as load_state:
            rows = await langgraph_service.search_threads({"limit": 10, "offset": 0, "include_values": True}, user)
        self.assertEqual(len(rows), 10)
        self.assertEqual(load_state.await_count, 10)
        for row in rows:
            self.assertEqual(row["values"], {"state": "ok"})


if __name__ == "__main__":
    unittest.main()
