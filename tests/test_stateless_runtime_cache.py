import os
import unittest
from unittest.mock import patch

from langchain_core.documents import Document

os.environ.setdefault("JWT_SECRET_KEY", "test-jwt-secret-key")
os.environ.setdefault("DATABASE_URL", "sqlite:///./test_stateless_runtime_cache.db")
os.environ.setdefault("API_KEY_ENCRYPTION_KEY", "wUZ2v38ibYWdx-NcMa-qcMS0kE4aSYXnQ9uKd2LxjM4=")

from app.services import runtime_state_store


class _FakeRedis:
    def __init__(self) -> None:
        self.store: dict[str, str] = {}
        self.sets: dict[str, set[str]] = {}

    def get(self, key: str):
        return self.store.get(key)

    def setex(self, key: str, _ttl: int, value):
        self.store[key] = str(value)

    def sadd(self, key: str, value: str):
        self.sets.setdefault(key, set()).add(str(value))

    def expire(self, _key: str, _ttl: int):
        return True

    def smembers(self, key: str):
        return set(self.sets.get(key, set()))

    def delete(self, *keys: str):
        for key in keys:
            self.store.pop(key, None)
            self.sets.pop(key, None)

    def exists(self, key: str):
        return 1 if (key in self.store or key in self.sets) else 0

    def incr(self, key: str):
        current = int(self.store.get(key, "0"))
        current += 1
        self.store[key] = str(current)
        return current


class StatelessRuntimeCacheTests(unittest.TestCase):
    def setUp(self) -> None:
        self.redis_patcher = patch("app.services.runtime_state_store._get_redis", return_value=None)
        self.strict_mode_patcher = patch("app.services.runtime_state_store._runtime_requires_redis", return_value=False)
        self.redis_patcher.start()
        self.strict_mode_patcher.start()
        runtime_state_store._LOCAL_QUERY_CACHE.clear()
        runtime_state_store._LOCAL_RESULT_CACHE.clear()
        runtime_state_store._LOCAL_TENANT_NAMESPACES.clear()
        runtime_state_store._LOCAL_RUNS.clear()
        runtime_state_store._LOCAL_THREAD_RUNS.clear()
        runtime_state_store._LOCAL_CANCEL_EVENTS.clear()

    def tearDown(self) -> None:
        self.redis_patcher.stop()
        self.strict_mode_patcher.stop()

    def test_namespace_bump_invalidates_query_cache_addressability(self) -> None:
        tenant_id = "tenant-a"
        namespace_before = runtime_state_store.get_tenant_cache_namespace(tenant_id)
        self.assertEqual(namespace_before, 1)
        cache_key_v1 = f"ns={namespace_before}|policy=fixed|query=hello"
        runtime_state_store.set_query_cache(
            cache_key_v1,
            [Document(page_content="hello world", metadata={"tenant_id": tenant_id})],
            ttl_seconds=30,
        )
        self.assertIsNotNone(runtime_state_store.get_query_cache(cache_key_v1))
        namespace_after = runtime_state_store.bump_tenant_cache_namespace(
            tenant_id=tenant_id,
            reason="promotion_active_version_changed",
            document_id="doc-1",
        )
        self.assertEqual(namespace_after, 2)
        cache_key_v2 = f"ns={namespace_after}|policy=fixed|query=hello"
        self.assertIsNone(runtime_state_store.get_query_cache(cache_key_v2))

    def test_cancel_request_shared_state_and_thread_guard(self) -> None:
        runtime_state_store.register_run(thread_id="thread-1", run_id="run-1", status="running")
        self.assertFalse(runtime_state_store.request_run_cancel(thread_id="thread-2", run_id="run-1"))
        self.assertTrue(runtime_state_store.request_run_cancel(thread_id="thread-1", run_id="run-1"))
        self.assertTrue(runtime_state_store.is_run_cancel_requested("run-1"))

    def test_strict_mode_requires_redis_backend(self) -> None:
        with patch("app.services.runtime_state_store._runtime_requires_redis", return_value=True):
            with self.assertRaises(Exception):
                runtime_state_store.set_query_cache("k", [Document(page_content="x", metadata={})], ttl_seconds=30)

    def test_multi_instance_shared_cache_and_cancel_with_redis(self) -> None:
        fake_redis = _FakeRedis()
        with patch("app.services.runtime_state_store._runtime_requires_redis", return_value=True), patch(
            "app.services.runtime_state_store._get_redis", return_value=fake_redis
        ):
            runtime_state_store.set_query_cache(
                "cache-key-1",
                [Document(page_content="shared", metadata={"tenant_id": "tenant-a"})],
                ttl_seconds=60,
            )
            runtime_state_store.register_run(thread_id="thread-77", run_id="run-77", status="running")
            # Simulate another app instance with empty local memory but shared Redis.
            runtime_state_store._LOCAL_QUERY_CACHE.clear()
            runtime_state_store._LOCAL_RUNS.clear()
            runtime_state_store._LOCAL_THREAD_RUNS.clear()
            cached_docs = runtime_state_store.get_query_cache("cache-key-1")
            self.assertIsNotNone(cached_docs)
            self.assertEqual(cached_docs[0].page_content, "shared")
            self.assertTrue(runtime_state_store.request_run_cancel(thread_id="thread-77", run_id="run-77"))
            self.assertTrue(runtime_state_store.is_run_cancel_requested("run-77"))


if __name__ == "__main__":
    unittest.main()
