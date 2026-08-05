import os
import unittest
from unittest.mock import patch

os.environ.setdefault("JWT_SECRET_KEY", "test-jwt-secret-key")
os.environ.setdefault("DATABASE_URL", "sqlite:///./test_runtime_startup_validation.db")
os.environ.setdefault("API_KEY_ENCRYPTION_KEY", "wUZ2v38ibYWdx-NcMa-qcMS0kE4aSYXnQ9uKd2LxjM4=")

from app.core.exceptions import AppException
from app import main as app_main


class RuntimeStartupValidationTests(unittest.TestCase):
    def test_create_app_fails_fast_when_runtime_backend_check_fails(self) -> None:
        with patch(
            "app.main.runtime_state_store.ensure_runtime_backend_available",
            side_effect=AppException("runtime backend unavailable", 500, "runtime_redis_unavailable"),
        ):
            with self.assertRaises(AppException):
                app_main.create_app()


if __name__ == "__main__":
    unittest.main()
