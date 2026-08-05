from datetime import datetime
from uuid import uuid4

from sqlalchemy import Column, DateTime, String, Text
from sqlalchemy.dialects.postgresql import JSONB

from app.core.database import Base


class AdminAuditLog(Base):
    """Tamper-evident record of every admin / privileged action.

    L2 hardening — before this, admin actions like user delete, role change,
    and password reset only emitted `logger.info(...)` lines that get rotated
    out and have no structured query surface. Compliance reviewers (SOC2,
    GDPR data-subject requests) need a queryable trail of "who changed
    what, on whom, when."

    Writes happen at the SERVICE layer (not the route) so internal callers
    that bypass HTTP — e.g., a background re-keying job — also leave a
    trail. A failed insert here MUST NOT block the underlying action;
    callers wrap the write in try/except so audit-log unavailability
    degrades to "we lost a log line" rather than "the user delete failed."

    `details_json` is intentionally JSONB so we can index per-action fields
    later (e.g. `details_json->>'old_role'`) without schema migrations.
    """

    __tablename__ = "admin_audit_logs"

    id = Column(String(36), primary_key=True, default=lambda: str(uuid4()))
    # Acting principal (the admin). Nullable only for system-initiated
    # actions (cron sweeps, migration backfills) — those record actor=None.
    actor_user_id = Column(String(36), nullable=True, index=True)
    actor_email = Column(String(320), nullable=True)
    # Subject of the action. For non-user-targeted actions (e.g. deleting an
    # LLM provider config) target_user_id stays NULL and target_type/target_id
    # carry the resource pointer.
    target_user_id = Column(String(36), nullable=True, index=True)
    target_type = Column(String(64), nullable=False, index=True)
    target_id = Column(String(64), nullable=True, index=True)
    # Stable enum-ish string. Examples: "user.delete", "user.role_change",
    # "user.password_reset", "user.status_change", "llm.provider_create",
    # "llm.provider_delete", "llm.model_delete".
    action = Column(String(64), nullable=False, index=True)
    # Source of the request — included so we can spot a compromised admin
    # account being driven from an unfamiliar IP / UA.
    ip_address = Column(String(45), nullable=True)
    user_agent = Column(String(512), nullable=True)
    request_id = Column(String(64), nullable=True, index=True)
    # Free-form payload: before/after diff, reason text, anything that
    # helps an investigator reconstruct intent. Keep PII here lightweight
    # (no full document content); redact via the same logging filters used
    # for stdout.
    details_json = Column(JSONB, nullable=True)
    # Human-readable reason supplied by the admin UI when applicable
    # (e.g. "user requested deletion under GDPR Art. 17"). Optional.
    reason = Column(Text, nullable=True)
    created_at = Column(DateTime, nullable=False, default=datetime.utcnow, index=True)
