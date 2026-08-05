import os
import unittest
from types import SimpleNamespace
from unittest.mock import patch

os.environ.setdefault("JWT_SECRET_KEY", "test-jwt-secret-key")
os.environ.setdefault("DATABASE_URL", "sqlite:///./test_langgraph_ownership.db")
os.environ.setdefault("API_KEY_ENCRYPTION_KEY", "wUZ2v38ibYWdx-NcMa-qcMS0kE4aSYXnQ9uKd2LxjM4=")

from app.core.exceptions import AppException
from app.services import langgraph_service


class LanggraphOwnershipTests(unittest.IsolatedAsyncioTestCase):
    async def test_get_thread_allows_owner(self) -> None:
        owner = SimpleNamespace(id="owner-1")
        thread = SimpleNamespace(
            thread_id="thread-1",
            owner_id="owner-1",
            metadata_json={"user_id": "owner-1", "tenant_id": "tenant-a"},
            status="idle",
            values={"ok": True},
            interrupts={},
            history=[],
            created_at="2026-01-01T00:00:00+00:00",
            updated_at="2026-01-01T00:00:00+00:00",
        )
        with patch("app.services.langgraph_service._ensure_thread", return_value=thread):
            result = await langgraph_service.get_thread("thread-1", owner)
        self.assertEqual(result["thread_id"], "thread-1")
        self.assertEqual(result["metadata"]["tenant_id"], "tenant-a")

    async def test_get_thread_rejects_non_owner(self) -> None:
        outsider = SimpleNamespace(id="user-2")
        thread = SimpleNamespace(
            thread_id="thread-1",
            owner_id="owner-1",
            metadata_json={"user_id": "owner-1", "tenant_id": "tenant-a"},
            status="idle",
            values={},
            interrupts={},
            history=[],
            created_at="2026-01-01T00:00:00+00:00",
            updated_at="2026-01-01T00:00:00+00:00",
        )
        with patch("app.services.langgraph_service._ensure_thread", return_value=thread):
            with self.assertRaises(AppException) as ctx:
                await langgraph_service.get_thread("thread-1", outsider)
        self.assertEqual(ctx.exception.status_code, 403)
        self.assertEqual(ctx.exception.code, "forbidden")

    async def test_stream_run_rejects_non_owner(self) -> None:
        outsider = SimpleNamespace(id="user-2")
        thread = SimpleNamespace(
            thread_id="thread-1",
            owner_id="owner-1",
            metadata_json={"user_id": "owner-1"},
            status="idle",
            values={},
            interrupts={},
            history=[],
            created_at="2026-01-01T00:00:00+00:00",
            updated_at="2026-01-01T00:00:00+00:00",
        )
        with patch("app.services.langgraph_service._ensure_thread", return_value=thread):
            with self.assertRaises(AppException) as ctx:
                langgraph_service.stream_run_events("thread-1", {}, outsider)
        self.assertEqual(ctx.exception.status_code, 403)
        self.assertEqual(ctx.exception.code, "forbidden")

    async def test_update_thread_rejects_non_owner(self) -> None:
        outsider = SimpleNamespace(id="user-2")
        thread = SimpleNamespace(
            thread_id="thread-1",
            owner_id="owner-1",
            metadata_json={"user_id": "owner-1"},
            status="idle",
            values={},
            interrupts={},
            history=[],
            created_at="2026-01-01T00:00:00+00:00",
            updated_at="2026-01-01T00:00:00+00:00",
        )
        with patch("app.services.langgraph_service._ensure_thread", return_value=thread):
            with self.assertRaises(AppException) as ctx:
                await langgraph_service.update_thread("thread-1", {"metadata": {"x": 1}}, outsider)
        self.assertEqual(ctx.exception.status_code, 403)
        self.assertEqual(ctx.exception.code, "forbidden")

    async def test_delete_thread_rejects_non_owner(self) -> None:
        outsider = SimpleNamespace(id="user-2")
        thread = SimpleNamespace(
            thread_id="thread-1",
            owner_id="owner-1",
            metadata_json={"user_id": "owner-1"},
            status="idle",
            values={},
            interrupts={},
            history=[],
            created_at="2026-01-01T00:00:00+00:00",
            updated_at="2026-01-01T00:00:00+00:00",
        )
        with patch("app.services.langgraph_service._ensure_thread", return_value=thread):
            with self.assertRaises(AppException) as ctx:
                langgraph_service.delete_thread("thread-1", outsider)
        self.assertEqual(ctx.exception.status_code, 403)
        self.assertEqual(ctx.exception.code, "forbidden")

    async def test_thread_history_rejects_non_owner(self) -> None:
        outsider = SimpleNamespace(id="user-2")
        thread = SimpleNamespace(
            thread_id="thread-1",
            owner_id="owner-1",
            metadata_json={"user_id": "owner-1"},
            status="idle",
            values={},
            interrupts={},
            history=[],
            created_at="2026-01-01T00:00:00+00:00",
            updated_at="2026-01-01T00:00:00+00:00",
        )
        with patch("app.services.langgraph_service._ensure_thread", return_value=thread):
            with self.assertRaises(AppException) as ctx:
                await langgraph_service.thread_history("thread-1", {}, outsider)
        self.assertEqual(ctx.exception.status_code, 403)
        self.assertEqual(ctx.exception.code, "forbidden")

    async def test_cancel_run_rejects_non_owner(self) -> None:
        outsider = SimpleNamespace(id="user-2")
        thread = SimpleNamespace(
            thread_id="thread-1",
            owner_id="owner-1",
            metadata_json={"user_id": "owner-1"},
            status="idle",
            values={},
            interrupts={},
            history=[],
            created_at="2026-01-01T00:00:00+00:00",
            updated_at="2026-01-01T00:00:00+00:00",
        )
        with patch("app.services.langgraph_service._ensure_thread", return_value=thread):
            with self.assertRaises(AppException) as ctx:
                langgraph_service.cancel_run("thread-1", "run-1", outsider)
        self.assertEqual(ctx.exception.status_code, 403)
        self.assertEqual(ctx.exception.code, "forbidden")


if __name__ == "__main__":
    unittest.main()
