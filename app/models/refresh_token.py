from datetime import datetime
from uuid import uuid4

from sqlalchemy import Boolean, Column, DateTime, ForeignKey, String

from app.core.database import Base


class RefreshToken(Base):
    __tablename__ = "refresh_tokens"

    id = Column(String(36), primary_key=True, default=lambda: str(uuid4()))
    user_id = Column(String(36), ForeignKey("users.id"), nullable=False, index=True)
    token_jti = Column(String(36), unique=True, nullable=False, index=True)
    revoked = Column(Boolean, default=False, nullable=False)
    expires_at = Column(DateTime, nullable=False)
    # R9: issued-at of the FIRST token in the refresh chain. Each descendant
    # token (issued via /refresh) inherits this value; once `chain_iat +
    # REFRESH_TOKEN_CHAIN_MAX_DAYS` passes, the chain is rejected even if
    # the per-token `expires_at` would otherwise allow it. Nullable so old
    # rows from before the migration keep working until they expire.
    chain_iat = Column(DateTime, nullable=True)
    # L3: per-device binding. Hash of (user_agent || normalized_ip) captured
    # at first login; refresh requests must present a fingerprint that
    # matches or the chain is revoked. Hash (sha256, hex) — never the raw
    # values — so a leak of this column doesn't reveal browsing context.
    # Nullable: rows from before the column existed (and the dev-mode opt-out
    # path) keep working without it.
    device_fingerprint_hash = Column(String(64), nullable=True, index=True)
    # Friendly label captured for the user-visible "active sessions" UI.
    # Truncated UA. Best-effort, never security-load-bearing.
    device_label = Column(String(255), nullable=True)
    last_seen_at = Column(DateTime, nullable=True)
    created_at = Column(DateTime, default=datetime.utcnow, nullable=False)
