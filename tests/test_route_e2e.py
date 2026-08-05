"""L5: route-level E2E coverage.

The audit flagged that several auth-adjacent and langgraph endpoints had
no per-route tests — failures only surfaced after a deploy when a curl
came back 500. These tests pin their wire contracts (status codes,
required fields, error shapes) so a refactor that breaks the route
handler fails locally instead.

We deliberately avoid touching a real DB / Redis. The service layer is
tested elsewhere; here we patch around it to exercise:
  * dependency injection (auth, db session, request shape)
  * Pydantic validation (extra='forbid', field shapes)
  * route -> service plumbing (kwargs, response envelope)

If a test wants more end-to-end coverage than that, it should live in
the service or repository tests (which already use SQLite fixtures).
"""

from __future__ import annotations

import os
import unittest
from datetime import datetime, timezone
from types import SimpleNamespace
from unittest.mock import MagicMock, patch

# Set env BEFORE importing the app — Settings is `lru_cache`d on first read.
os.environ.setdefault("JWT_SECRET_KEY", "test-jwt-secret-key-32-chars-long-enough")
os.environ.setdefault("REFRESH_SECRET_KEY", "test-refresh-secret-key-32-chars-long-enough")
os.environ.setdefault("DATABASE_URL", "sqlite:///./test_route_e2e.db")
os.environ.setdefault(
    "API_KEY_ENCRYPTION_KEY",
    "wUZ2v38ibYWdx-NcMa-qcMS0kE4aSYXnQ9uKd2LxjM4=",
)

from fastapi import FastAPI
from fastapi.testclient import TestClient

from app.api.v1 import auth as auth_router
from app.api.v1 import langgraph_api as langgraph_router
from app.api.v1 import user as user_router
from app.core.database import get_db
from app.core.dependencies import get_current_user, require_admin


def _fake_user(role: str = "user") -> SimpleNamespace:
    return SimpleNamespace(
        id="user-1",
        email="user@example.com",
        username="alice",
        full_name="Alice",
        profile_image=None,
        role=role,
        email_verified=True,
        is_active=True,
        created_at=datetime(2026, 1, 1, tzinfo=timezone.utc),
        updated_at=datetime(2026, 1, 1, tzinfo=timezone.utc),
    )


def _build_app(current_user: SimpleNamespace | None = None) -> FastAPI:
    """Mount only the routers under test. We do NOT call `create_app()`
    because that triggers DB engine initialization and middleware that
    needs Redis. The point of these tests is route-level wiring, not
    process bootstrap (covered by test_runtime_startup_validation).
    """
    app = FastAPI()
    app.include_router(auth_router.router, prefix="/api/v1/auth")
    app.include_router(user_router.router, prefix="/api/v1/user")
    app.include_router(langgraph_router.router, prefix="/api/v1")

    fake_db = MagicMock()
    user_obj = current_user or _fake_user()

    app.dependency_overrides[get_db] = lambda: fake_db
    app.dependency_overrides[get_current_user] = lambda: user_obj
    app.dependency_overrides[require_admin] = lambda: user_obj
    return app


# ---------------------------------------------------------------------------
# /me + password-change
# ---------------------------------------------------------------------------
class UserMeRouteTests(unittest.TestCase):
    def test_me_returns_envelope(self) -> None:
        app = _build_app()
        client = TestClient(app)
        resp = client.get("/api/v1/user/me")
        self.assertEqual(resp.status_code, 200)
        body = resp.json()
        self.assertTrue(body["success"])
        self.assertEqual(body["data"]["id"], "user-1")
        self.assertEqual(body["data"]["email"], "user@example.com")

    def test_change_password_calls_service(self) -> None:
        app = _build_app()
        with patch("app.api.v1.user.UserService") as svc_cls:
            svc = svc_cls.return_value
            client = TestClient(app)
            resp = client.post(
                "/api/v1/user/me/password",
                json={
                    "current_password": "oldpass1234",
                    "new_password": "newpass5678",
                },
            )
        self.assertEqual(resp.status_code, 200)
        svc.change_password.assert_called_once()
        # The handler should pass the current user instance through.
        args, _ = svc.change_password.call_args
        self.assertEqual(args[0].id, "user-1")
        self.assertEqual(args[1], "oldpass1234")
        self.assertEqual(args[2], "newpass5678")

    def test_change_password_rejects_extra_fields(self) -> None:
        # L1: extra='forbid' on UserPasswordChange means a stray "role"
        # field gets a 422, not silently ignored.
        app = _build_app()
        client = TestClient(app)
        resp = client.post(
            "/api/v1/user/me/password",
            json={
                "current_password": "oldpass1234",
                "new_password": "newpass5678",
                "role": "admin",
            },
        )
        self.assertEqual(resp.status_code, 422)

    def test_change_password_rejects_short_password(self) -> None:
        app = _build_app()
        client = TestClient(app)
        resp = client.post(
            "/api/v1/user/me/password",
            json={
                "current_password": "oldpass1234",
                "new_password": "short",
            },
        )
        self.assertEqual(resp.status_code, 422)


# ---------------------------------------------------------------------------
# /list-users (admin)
# ---------------------------------------------------------------------------
class ListUsersRouteTests(unittest.TestCase):
    def test_list_users_returns_paginated_envelope(self) -> None:
        admin = _fake_user(role="admin")
        app = _build_app(admin)
        with patch("app.api.v1.user.UserService") as svc_cls:
            svc = svc_cls.return_value
            svc.list_users.return_value = ([_fake_user(), _fake_user()], 2)
            client = TestClient(app)
            resp = client.get("/api/v1/user/?limit=10&offset=0")
        self.assertEqual(resp.status_code, 200)
        body = resp.json()
        self.assertTrue(body["success"])
        self.assertEqual(len(body["data"]), 2)
        self.assertEqual(body["meta"]["total"], 2)
        self.assertEqual(body["meta"]["limit"], 10)
        self.assertEqual(body["meta"]["offset"], 0)
        self.assertFalse(body["meta"]["has_more"])

    def test_list_users_has_more_signals_remaining_pages(self) -> None:
        admin = _fake_user(role="admin")
        app = _build_app(admin)
        with patch("app.api.v1.user.UserService") as svc_cls:
            svc = svc_cls.return_value
            svc.list_users.return_value = ([_fake_user()], 137)
            client = TestClient(app)
            resp = client.get("/api/v1/user/?limit=1&offset=0")
        self.assertEqual(resp.status_code, 200)
        meta = resp.json()["meta"]
        self.assertTrue(meta["has_more"])
        self.assertEqual(meta["total"], 137)

    def test_list_users_rejects_oversized_limit(self) -> None:
        admin = _fake_user(role="admin")
        app = _build_app(admin)
        client = TestClient(app)
        # Route caps `limit` at 100 via Query(le=100).
        resp = client.get("/api/v1/user/?limit=10000")
        self.assertEqual(resp.status_code, 422)


# ---------------------------------------------------------------------------
# langgraph_api endpoints
# ---------------------------------------------------------------------------
class LanggraphRouteTests(unittest.TestCase):
    def test_info_returns_payload(self) -> None:
        app = _build_app()
        with patch(
            "app.api.v1.langgraph_api.langgraph_service.get_info_payload",
            return_value={"flavor": "test"},
        ):
            client = TestClient(app)
            resp = client.get("/api/v1/info")
        self.assertEqual(resp.status_code, 200)
        self.assertEqual(resp.json(), {"flavor": "test"})

    def test_create_thread_passes_payload(self) -> None:
        app = _build_app()
        async def _fake(payload, user):
            return {"thread_id": "t-1", "received": payload}
        with patch(
            "app.api.v1.langgraph_api.langgraph_service.create_thread",
            side_effect=_fake,
        ):
            client = TestClient(app)
            resp = client.post(
                "/api/v1/threads",
                json={"thread_id": "t-1", "if_exists": "do_nothing"},
            )
        self.assertEqual(resp.status_code, 200)
        body = resp.json()
        self.assertEqual(body["thread_id"], "t-1")
        self.assertEqual(body["received"]["thread_id"], "t-1")
        self.assertEqual(body["received"]["if_exists"], "do_nothing")

    def test_create_thread_accepts_unknown_fields(self) -> None:
        # Schema uses extra='allow' on purpose — the langgraph SDK adds
        # forward-compat fields. We assert the handler doesn't 422 them.
        app = _build_app()
        async def _fake(payload, user):
            return {"ok": True}
        with patch(
            "app.api.v1.langgraph_api.langgraph_service.create_thread",
            side_effect=_fake,
        ):
            client = TestClient(app)
            resp = client.post(
                "/api/v1/threads",
                json={"thread_id": "t-1", "future_field_we_havent_added": 42},
            )
        self.assertEqual(resp.status_code, 200)

    def test_search_threads_validates_limit_bounds(self) -> None:
        app = _build_app()
        client = TestClient(app)
        # Schema caps limit at 200 via Field(le=200).
        resp = client.post("/api/v1/threads/search", json={"limit": 9999})
        self.assertEqual(resp.status_code, 422)

    def test_get_thread_calls_service_with_user(self) -> None:
        app = _build_app()
        async def _fake(thread_id, user):
            return {"thread_id": thread_id, "user_id": user.id}
        with patch(
            "app.api.v1.langgraph_api.langgraph_service.get_thread",
            side_effect=_fake,
        ):
            client = TestClient(app)
            resp = client.get("/api/v1/threads/t-42")
        self.assertEqual(resp.status_code, 200)
        body = resp.json()
        self.assertEqual(body["thread_id"], "t-42")
        self.assertEqual(body["user_id"], "user-1")

    def test_delete_thread_returns_204(self) -> None:
        app = _build_app()
        with patch(
            "app.api.v1.langgraph_api.langgraph_service.delete_thread",
        ) as fake:
            client = TestClient(app)
            resp = client.delete("/api/v1/threads/t-1")
        self.assertEqual(resp.status_code, 204)
        fake.assert_called_once()

    def test_cancel_run_passes_query_args(self) -> None:
        app = _build_app()
        with patch(
            "app.api.v1.langgraph_api.langgraph_service.cancel_run",
        ) as fake:
            client = TestClient(app)
            resp = client.post("/api/v1/threads/t-1/runs/r-1/cancel?wait=1&action=interrupt")
        self.assertEqual(resp.status_code, 200)
        fake.assert_called_once()
        args, _ = fake.call_args
        # service signature: (thread_id, run_id, user)
        self.assertEqual(args[0], "t-1")
        self.assertEqual(args[1], "r-1")
        self.assertEqual(args[2].id, "user-1")


# ---------------------------------------------------------------------------
# /auth/refresh — exercise the L3 device-binding plumbing.
# ---------------------------------------------------------------------------
class RefreshDeviceBindingTests(unittest.TestCase):
    def test_login_passes_device_metadata_to_service(self) -> None:
        app = _build_app()
        # Ensure binding feature is on so the route computes a fingerprint.
        with patch("app.api.v1.auth.settings") as settings_mock, \
             patch("app.api.v1.auth.AuthService") as svc_cls:
            settings_mock.REFRESH_TOKEN_DEVICE_BINDING_ENABLED = True
            settings_mock.REFRESH_TOKEN_DEVICE_BINDING_IGNORE_IP = True
            settings_mock.EXPOSE_INTERNAL_TOKENS = False
            svc = svc_cls.return_value
            svc.authenticate.return_value = _fake_user()
            svc.create_tokens.return_value = {
                "access_token": "a",
                "refresh_token": "r",
                "token_type": "bearer",
                "access_expires_at": "2030-01-01T00:00:00Z",
                "refresh_expires_at": "2030-01-01T00:00:00Z",
            }
            client = TestClient(app)
            resp = client.post(
                "/api/v1/auth/login",
                json={"email": "user@example.com", "password": "pw1234"},
                headers={"User-Agent": "pytest-suite/1.0"},
            )
        self.assertEqual(resp.status_code, 200)
        kwargs = svc.create_tokens.call_args.kwargs
        # The route must compute a fingerprint and label and pass them by
        # keyword. Verifying types rather than exact hash so a future
        # algorithm tweak doesn't break the test.
        self.assertIsNotNone(kwargs.get("device_fingerprint"))
        self.assertIsInstance(kwargs.get("device_label"), str)


if __name__ == "__main__":
    unittest.main()
