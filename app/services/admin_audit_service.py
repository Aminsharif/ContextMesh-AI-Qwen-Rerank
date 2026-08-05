"""Service for recording admin / privileged action audit trails (L2).

The two design points worth flagging:

1. **Failures here MUST NOT abort the action being audited.** If the DB
   insert fails (e.g., admin_audit_logs table down for migration), the
   underlying user-delete still succeeds — we'd rather lose a log line
   than refuse a legitimate operation. Callers wrap `record(...)` in a
   try/except that downgrades to `logger.exception(...)`.

2. **Service-layer placement, not route-layer.** Internal callers (cron
   sweeps, future admin SDK) skip HTTP. Recording at the service layer
   ensures every code path that mutates a user record leaves a trail.
   The route layer enriches with HTTP-only context (ip, user_agent,
   request_id) via `record_from_request(...)`.
"""

from __future__ import annotations

import logging
from typing import Any

from fastapi import Request
from sqlalchemy.orm import Session

from app.core.logging import get_request_id
from app.models.admin_audit_log import AdminAuditLog


logger = logging.getLogger(__name__)


# Stable string vocabulary. Putting these here (vs. inline strings at call
# sites) means a typo in one caller doesn't silently fragment the audit
# data — we'd rather reviewers see "user.delete" with N rows than
# "user.delete"+"users.delete" each with N/2.
ACTION_USER_DELETE = "user.delete"
ACTION_USER_STATUS_CHANGE = "user.status_change"
ACTION_USER_ROLE_CHANGE = "user.role_change"
ACTION_USER_PASSWORD_RESET = "user.password_reset"
ACTION_LLM_PROVIDER_CREATE = "llm.provider_create"
ACTION_LLM_PROVIDER_UPDATE = "llm.provider_update"
ACTION_LLM_PROVIDER_DELETE = "llm.provider_delete"
ACTION_LLM_MODEL_CREATE = "llm.model_create"
ACTION_LLM_MODEL_UPDATE = "llm.model_update"
ACTION_LLM_MODEL_DELETE = "llm.model_delete"


class AdminAuditService:
    def __init__(self, db: Session):
        self.db = db

    def record(
        self,
        *,
        action: str,
        target_type: str,
        target_id: str | None = None,
        actor_user_id: str | None = None,
        actor_email: str | None = None,
        target_user_id: str | None = None,
        ip_address: str | None = None,
        user_agent: str | None = None,
        request_id: str | None = None,
        details: dict[str, Any] | None = None,
        reason: str | None = None,
    ) -> None:
        """Write one audit row. Best-effort — never raises to the caller."""
        try:
            entry = AdminAuditLog(
                actor_user_id=actor_user_id,
                actor_email=actor_email,
                target_user_id=target_user_id,
                target_type=target_type,
                target_id=target_id,
                action=action,
                ip_address=ip_address,
                user_agent=user_agent,
                request_id=request_id,
                details_json=details,
                reason=reason,
            )
            self.db.add(entry)
            self.db.flush()  # surface FK / NOT NULL errors without committing
        except Exception:
            # Audit logging must never block the action being audited.
            # The exception is logged so we can still see it in stdout/JSON
            # logs; the underlying transaction rolls back any flush partials.
            logger.exception(
                "admin_audit.record_failed action=%s target_type=%s target_id=%s",
                action,
                target_type,
                target_id,
            )
            try:
                self.db.rollback()
            except Exception:
                pass

    def record_from_request(
        self,
        request: Request | None,
        *,
        action: str,
        target_type: str,
        target_id: str | None = None,
        actor=None,
        target_user_id: str | None = None,
        details: dict[str, Any] | None = None,
        reason: str | None = None,
    ) -> None:
        """Convenience wrapper that pulls IP / UA / request_id off the
        FastAPI Request. Pass `actor=current_user` and we'll extract id+email.
        """
        ip = None
        user_agent = None
        if request is not None:
            client = getattr(request, "client", None)
            ip = getattr(client, "host", None) if client else None
            ua = request.headers.get("user-agent")
            # Cap UA at column length so an absurdly long header doesn't
            # blow the insert.
            user_agent = ua[:512] if ua else None

        self.record(
            action=action,
            target_type=target_type,
            target_id=target_id,
            actor_user_id=getattr(actor, "id", None) if actor else None,
            actor_email=getattr(actor, "email", None) if actor else None,
            target_user_id=target_user_id,
            ip_address=ip,
            user_agent=user_agent,
            request_id=get_request_id(),
            details=details,
            reason=reason,
        )
