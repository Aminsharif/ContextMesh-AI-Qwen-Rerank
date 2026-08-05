import logging
from typing import Any

from sqlalchemy.orm import Session

from app.core.exceptions import AppException
from app.core.security import get_password_hash, verify_password
from app.utils.validators import validate_password_strength
from app.models.user import User
from app.repositories.user_repository import UserRepository
from app.repositories.token_repository import TokenRepository
from app.repositories.ingest_repository import IngestRepository
from app.services.admin_audit_service import (
    ACTION_USER_DELETE,
    ACTION_USER_PASSWORD_RESET,
    ACTION_USER_ROLE_CHANGE,
    ACTION_USER_STATUS_CHANGE,
    AdminAuditService,
)
from app.services.ingest_service import IngestService


class UserService:
    def __init__(self, db: Session):
        self.db = db
        self.user_repo = UserRepository(db)
        self.audit = AdminAuditService(db)
        self.logger = logging.getLogger(__name__)

    def get_user(self, user_id: str) -> User:
        self.logger.info("user.get_user service user_id=%s", user_id)
        user = self.user_repo.get_by_id(user_id)
        if not user:
            raise AppException("User not found", 404, "user_not_found")
        return user

    def update_user(
        self,
        user: User,
        full_name: str | None,
        profile_image: str | None,
        password: str | None,
    ) -> User:
        self.logger.info("user.update_user service user_id=%s", user.id)
        if full_name is not None:
            user.full_name = full_name
        if profile_image is not None:
            user.profile_image = profile_image
        if password:
            if not validate_password_strength(password):
                raise AppException("Password does not meet complexity rules", 400, "weak_password")
            user.hashed_password = get_password_hash(password)
        return self.user_repo.update(user)

    def list_users(
        self,
        search: str | None,
        role: str | None,
        is_active: bool | None,
        limit: int,
        offset: int,
    ) -> tuple[list[User], int]:
        users, total = self.user_repo.list_users(search, role, is_active, limit, offset)
        self.logger.info("user.list_users service count=%s", total)
        return users, total

    def set_user_active(
        self,
        user_id: str,
        is_active: bool,
        *,
        actor: User | None = None,
        audit_context: dict[str, Any] | None = None,
    ) -> User:
        self.logger.info("user.set_active service user_id=%s active=%s", user_id, is_active)
        user = self.get_user(user_id)
        previous = bool(user.is_active)
        user.is_active = is_active
        updated = self.user_repo.update(user)
        # L2: emit BEFORE returning so the audit row commits in the same
        # transaction as the user update — partial commits in this path
        # would mean we'd see "user disabled" with no audit row.
        self._audit(
            action=ACTION_USER_STATUS_CHANGE,
            target=updated,
            actor=actor,
            details={"previous_is_active": previous, "new_is_active": bool(is_active)},
            audit_context=audit_context,
        )
        return updated

    def set_user_password(
        self,
        user_id: str,
        password: str,
        *,
        actor: User | None = None,
        audit_context: dict[str, Any] | None = None,
    ) -> User:
        self.logger.info("user.set_password service user_id=%s", user_id)
        if not validate_password_strength(password):
            raise AppException("Password does not meet complexity rules", 400, "weak_password")
        user = self.get_user(user_id)
        user.hashed_password = get_password_hash(password)
        updated = self.user_repo.update(user)
        # L2: NEVER include the new password in audit details_json — the
        # audit table is the absolute LAST place a plaintext credential
        # should ever land. We record the action only.
        self._audit(
            action=ACTION_USER_PASSWORD_RESET,
            target=updated,
            actor=actor,
            details=None,
            audit_context=audit_context,
        )
        return updated

    def set_user_role(
        self,
        user_id: str,
        role: str,
        *,
        actor: User | None = None,
        audit_context: dict[str, Any] | None = None,
    ) -> User:
        self.logger.info("user.set_role service user_id=%s role=%s", user_id, role)
        user = self.get_user(user_id)
        previous = user.role
        user.role = role
        updated = self.user_repo.update(user)
        self._audit(
            action=ACTION_USER_ROLE_CHANGE,
            target=updated,
            actor=actor,
            details={"previous_role": previous, "new_role": role},
            audit_context=audit_context,
        )
        return updated

    def delete_user(
        self,
        user_id: str,
        *,
        actor: User | None = None,
        audit_context: dict[str, Any] | None = None,
    ) -> None:
        self.logger.info("user.delete service user_id=%s", user_id)
        user = self.get_user(user_id)
        # Snapshot identifying fields BEFORE delete so the audit row still
        # carries the email even though the User row is gone after this
        # method returns.
        target_email = user.email
        target_id = user.id
        ingest_repo = IngestRepository(self.db)
        ingest_service = IngestService(self.db)
        documents = ingest_repo.list_by_user_id(user_id)
        for document in documents:
            ingest_service.delete_document(user_id, document.id)
        TokenRepository(self.db).delete_by_user_id(user_id)
        self.user_repo.delete(user)
        self._audit(
            action=ACTION_USER_DELETE,
            target=None,
            actor=actor,
            target_user_id=target_id,
            details={"deleted_email": target_email, "document_count": len(documents)},
            audit_context=audit_context,
        )

    def change_password(self, user: User, current_password: str, new_password: str) -> User:
        self.logger.info("user.change_password service user_id=%s", user.id)
        if not verify_password(current_password, user.hashed_password):
            raise AppException("Current password is incorrect", 400, "invalid_password")
        if not validate_password_strength(new_password):
            raise AppException("Password does not meet complexity rules", 400, "weak_password")
        user.hashed_password = get_password_hash(new_password)
        return self.user_repo.update(user)

    # ---- audit helper ------------------------------------------------------
    def _audit(
        self,
        *,
        action: str,
        target: User | None,
        actor: User | None,
        details: dict[str, Any] | None = None,
        target_user_id: str | None = None,
        audit_context: dict[str, Any] | None = None,
    ) -> None:
        """Internal audit-write shim. Pulls IP/UA/request_id from the
        per-call `audit_context` dict (set by the route layer) so service-
        only callers (worker, future SDK) can still write rows even
        without HTTP context.
        """
        ctx = audit_context or {}
        self.audit.record(
            action=action,
            target_type="user",
            target_id=getattr(target, "id", None) or target_user_id,
            actor_user_id=getattr(actor, "id", None) if actor else None,
            actor_email=getattr(actor, "email", None) if actor else None,
            target_user_id=getattr(target, "id", None) or target_user_id,
            ip_address=ctx.get("ip_address"),
            user_agent=ctx.get("user_agent"),
            request_id=ctx.get("request_id"),
            details=details,
            reason=ctx.get("reason"),
        )
