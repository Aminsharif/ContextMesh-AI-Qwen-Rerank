import hashlib
import logging
from datetime import datetime, timedelta, timezone

from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.core.exceptions import AppException
from app.core.security import (
    TokenTypeError,
    TokenValidationError,
    create_access_token,
    create_refresh_token,
    decode_token,
    generate_plain_token,
    get_password_hash,
    hash_token,
    verify_hashed_token,
    verify_password,
)
from app.models.refresh_token import RefreshToken
from app.models.user import User
from app.repositories.token_repository import TokenRepository
from app.repositories.user_repository import UserRepository
from app.services.email_service import EmailService
from app.utils.validators import validate_password_strength


# L3: device binding for refresh tokens.
#
# Build a stable fingerprint from inputs an attacker who only stole the
# token wouldn't reproduce: the UA string and (optionally) the source
# IP. We hash the concatenation rather than store either value — the DB
# row should never reveal browsing context if a backup leaks.
#
# Caveats called out so future readers don't oversell this:
#   * UA + IP both vary in legitimate ways: corporate proxies rotate IPs,
#     mobile clients change networks, browsers update UA on auto-update.
#     The default config (`IGNORE_IP=true`) is the looser-but-survivable
#     posture. Strict mode includes IP, accepts higher false-reject rate.
#   * This is one defense layer. The chain expiry (R9), revoke-on-refresh,
#     and rate limits are the others. Don't pretend it's session-stealing-
#     proof on its own.
def _normalize_ip(ip: str | None) -> str:
    """Pull the network prefix off the source IP so the fingerprint
    survives last-mile NAT churn but breaks if the user moves continents.
    Best-effort; on parse failure we return the value verbatim."""
    if not ip:
        return ""
    try:
        import ipaddress
        addr = ipaddress.ip_address(ip)
        if isinstance(addr, ipaddress.IPv4Address):
            # /24 is the smallest network where DHCP-rotated IPs typically
            # stay together for a single client.
            net = ipaddress.ip_network(f"{addr}/24", strict=False)
            return str(net.network_address)
        # IPv6: /48 is the typical site allocation.
        net = ipaddress.ip_network(f"{addr}/48", strict=False)
        return str(net.network_address)
    except ValueError:
        return ip.strip()


def compute_device_fingerprint(
    user_agent: str | None,
    ip: str | None,
    *,
    ignore_ip: bool,
) -> str | None:
    """sha256-hex of UA (and optionally normalized IP). Returns None when
    we can't compute anything useful — an empty fingerprint must NEVER
    match a stored one (treat it as "unknown device, fail open if the
    feature is disabled, fail closed if enabled and a stored hash exists").
    """
    ua = (user_agent or "").strip()
    if not ua:
        return None
    parts = [ua]
    if not ignore_ip:
        parts.append(_normalize_ip(ip))
    raw = "||".join(parts).encode("utf-8")
    return hashlib.sha256(raw).hexdigest()


class AuthService:
    def __init__(self, db: Session):
        self.db = db
        self.settings = get_settings()
        self.user_repo = UserRepository(db)
        self.token_repo = TokenRepository(db)
        self.email_service = EmailService()
        self.logger = logging.getLogger(__name__)

    def _build_password_reset_link(self, token: str) -> str:
        base_url = (
            self.settings.NEXT_PUBLIC_APP_BASE_URL
            or self.settings.NEXT_PUBLIC_BASE_URL
            or "http://localhost:3000"
        )
        normalized = base_url.rstrip("/")
        return f"{normalized}/reset-password?token={token}"

    def _build_password_reset_body(self, token: str) -> str:
        reset_link = self._build_password_reset_link(token)
        return (
            "We received a request to reset your password.\n\n"
            f"Reset your password: {reset_link}\n\n"
            f"Reset token: {token}\n\n"
            "If you did not request this, you can safely ignore this email."
        )

    def register_user(self, email: str, username: str | None, password: str, full_name: str | None):
        self.logger.info("auth.register_user start email=%s username=%s", email, username)
        if self.user_repo.get_by_email(email):
            raise AppException("Email already registered", 409, "email_exists")
        if username and self.user_repo.get_by_username(username):
            raise AppException("Username already registered", 409, "username_exists")
        if not validate_password_strength(password):
            raise AppException("Password does not meet complexity rules", 400, "weak_password")

        user = User(
            email=email,
            username=username,
            full_name=full_name,
            hashed_password=get_password_hash(password),
            role="user",
        )
        verification_token = generate_plain_token()
        user.email_verification_token_hash = hash_token(verification_token)
        user.email_verification_sent_at = datetime.now(timezone.utc)
        created = self.user_repo.create(user)
        self.logger.info("auth.register_user created user_id=%s", created.id)
        self.email_service.send_email(
            recipient=created.email,
            subject="Verify your email",
            body=f"Verify token: {verification_token}",
        )
        return created, verification_token

    def authenticate(self, email: str, password: str) -> User:
        self.logger.info("auth.authenticate start email=%s", email)
        user = self.user_repo.get_by_email(email)
        if not user or not verify_password(password, user.hashed_password):
            raise AppException("Invalid credentials", 401, "invalid_credentials")
        if not user.is_active:
            raise AppException("User is inactive", 403, "inactive_user")
        # R8: a successful login proves the user controls the inbox enough to
        # not need an unused verification link sitting around. Burn any
        # outstanding token so a leaked old email can't be replayed later.
        if user.email_verification_token_hash:
            user.email_verification_token_hash = None
            user.email_verification_sent_at = None
            self.user_repo.update(user)
        self.logger.info("auth.authenticate success user_id=%s", user.id)
        return user

    def create_tokens(
        self,
        user: User,
        chain_iat: datetime | None = None,
        *,
        device_fingerprint: str | None = None,
        device_label: str | None = None,
    ) -> dict:
        self.logger.info("auth.create_tokens user_id=%s", user.id)
        access = create_access_token(user.id, user.role)
        # R9: chain_iat is the issued-at of the FIRST token in the refresh
        # chain. Fresh login -> None -> stamp it as now. Refresh -> caller
        # passes the original iat through so the absolute deadline travels
        # with every descendant.
        refresh = create_refresh_token(user.id, chain_iat=chain_iat)
        token_record = RefreshToken(
            user_id=user.id,
            token_jti=refresh["jti"],
            revoked=False,
            expires_at=refresh["expires_at"],
            chain_iat=refresh["chain_iat"],
            device_fingerprint_hash=device_fingerprint,
            device_label=(device_label or "")[:255] or None,
            last_seen_at=datetime.now(timezone.utc),
        )
        self.token_repo.create(token_record)
        self.logger.info("auth.create_tokens issued user_id=%s jti=%s", user.id, refresh["jti"])
        return {
            "access_token": access["token"],
            "refresh_token": refresh["token"],
            "token_type": "bearer",
            "access_expires_at": access["expires_at"],
            "refresh_expires_at": refresh["expires_at"],
        }

    def _check_device_binding(
        self,
        token_record: RefreshToken,
        candidate_fingerprint: str | None,
    ) -> None:
        """Reject the refresh if the candidate device doesn't match the
        stored fingerprint. No-op when feature flag is off OR when the
        stored row pre-dates the column (`device_fingerprint_hash IS NULL`).
        """
        if not self.settings.REFRESH_TOKEN_DEVICE_BINDING_ENABLED:
            return
        stored = token_record.device_fingerprint_hash
        if stored is None:
            # Legacy / unbound row. Nothing to compare against; let it pass.
            # New tokens issued downstream will pick up a fingerprint.
            return
        if not candidate_fingerprint or candidate_fingerprint != stored:
            # Treat a mismatch as suspicious enough to revoke the WHOLE
            # chain — the alternative (just denying this request) lets an
            # attacker keep retrying with different fingerprints. Revoking
            # forces a fresh login that we know will be auditable.
            self.token_repo.revoke(token_record)
            self.logger.warning(
                "auth.refresh_device_mismatch user_id=%s jti=%s",
                token_record.user_id,
                token_record.token_jti,
            )
            raise AppException(
                "Refresh token does not match the originating device",
                401,
                "refresh_device_mismatch",
            )

    def refresh_tokens(
        self,
        refresh_token: str,
        *,
        device_fingerprint: str | None = None,
        device_label: str | None = None,
    ) -> dict:
        self.logger.info("auth.refresh_tokens start")
        try:
            payload = decode_token(refresh_token, token_type="refresh")
        except (TokenValidationError, TokenTypeError) as exc:
            raise AppException("Invalid token", 401, "invalid_token") from exc
        token_record = self.token_repo.get_by_jti(payload.get("jti"))
        if not token_record or token_record.revoked:
            raise AppException("Token revoked", 401, "token_revoked")
        expires_at = token_record.expires_at
        if expires_at.tzinfo is None or expires_at.tzinfo.utcoffset(expires_at) is None:
            expires_at = expires_at.replace(tzinfo=timezone.utc)
        if expires_at < datetime.now(timezone.utc):
            raise AppException("Token expired", 401, "token_expired")
        # R9: enforce absolute chain expiry. Prefer the DB-stored chain_iat
        # (we trust our own row), fall back to the JWT claim for tokens
        # issued before the column existed.
        chain_iat = token_record.chain_iat
        if chain_iat is None:
            iat_claim = payload.get("chain_iat") or payload.get("iat")
            if iat_claim is not None:
                try:
                    chain_iat = datetime.fromtimestamp(int(iat_claim), tz=timezone.utc)
                except (TypeError, ValueError):
                    chain_iat = None
        if chain_iat is not None:
            if chain_iat.tzinfo is None or chain_iat.tzinfo.utcoffset(chain_iat) is None:
                chain_iat = chain_iat.replace(tzinfo=timezone.utc)
            max_days = max(1, int(self.settings.REFRESH_TOKEN_CHAIN_MAX_DAYS))
            if chain_iat + timedelta(days=max_days) < datetime.now(timezone.utc):
                self.token_repo.revoke(token_record)
                raise AppException(
                    "Refresh chain expired; please log in again",
                    401,
                    "refresh_chain_expired",
                )
        # L3: device-binding gate. Runs AFTER chain-expiry so a fingerprint
        # mismatch on an already-expired chain still surfaces the more
        # informative "expired" error.
        self._check_device_binding(token_record, device_fingerprint)
        self.token_repo.revoke(token_record)
        user = self.user_repo.get_by_id(payload.get("sub"))
        if not user:
            raise AppException("User not found", 404, "user_not_found")
        self.logger.info("auth.refresh_tokens success user_id=%s jti=%s", user.id, payload.get("jti"))
        return self.create_tokens(
            user,
            chain_iat=chain_iat,
            # Carry the (now-validated) fingerprint forward so the new
            # token in the chain stays bound to the same device.
            device_fingerprint=device_fingerprint or token_record.device_fingerprint_hash,
            device_label=device_label or token_record.device_label,
        )

    def logout(self, refresh_token: str) -> None:
        self.logger.info("auth.logout start")
        try:
            payload = decode_token(refresh_token, token_type="refresh")
        except (TokenValidationError, TokenTypeError) as exc:
            raise AppException("Invalid token", 401, "invalid_token") from exc
        token_record = self.token_repo.get_by_jti(payload.get("jti"))
        if token_record and not token_record.revoked:
            self.token_repo.revoke(token_record)
            self.logger.info("auth.logout revoked jti=%s", payload.get("jti"))

    def verify_email(self, token: str) -> bool:
        self.logger.info("auth.verify_email start")
        user = self.db.query(User).filter(User.email_verification_token_hash == hash_token(token)).first()
        if not user:
            raise AppException("Invalid verification token", 400, "invalid_token")
        # R8: bound token lifetime. We compare against `email_verification_sent_at`
        # rather than hashing an expiry into the token itself so we can rotate
        # the TTL without invalidating in-flight tokens. Single-use is enforced
        # by clearing the hash below; token reuse hits the "no user found" path.
        sent_at = user.email_verification_sent_at
        ttl_hours = max(1, int(self.settings.EMAIL_VERIFICATION_TOKEN_TTL_HOURS))
        if sent_at is None:
            # No timestamp = legacy/unknown token. Reject rather than accept
            # silently; a verified user shouldn't have a token to verify with
            # anyway (we clear it on success).
            raise AppException("Verification token expired", 400, "token_expired")
        if sent_at.tzinfo is None or sent_at.tzinfo.utcoffset(sent_at) is None:
            sent_at = sent_at.replace(tzinfo=timezone.utc)
        if sent_at + timedelta(hours=ttl_hours) < datetime.now(timezone.utc):
            # Burn the expired token so a leaked link can't be replayed.
            user.email_verification_token_hash = None
            user.email_verification_sent_at = None
            self.user_repo.update(user)
            raise AppException("Verification token expired", 400, "token_expired")
        user.email_verified = True
        user.email_verification_token_hash = None
        user.email_verification_sent_at = None
        self.user_repo.update(user)
        self.logger.info("auth.verify_email success user_id=%s", user.id)
        return True

    def request_password_reset(self, email: str) -> str:
        self.logger.info("auth.request_password_reset start email=%s", email)
        user = self.user_repo.get_by_email(email)
        if not user:
            self.logger.info("auth.request_password_reset not_found email=%s", email)
            return ""
        token = generate_plain_token()
        user.password_reset_token_hash = hash_token(token)
        user.password_reset_sent_at = datetime.now(timezone.utc)
        self.user_repo.update(user)
        self.logger.info("auth.request_password_reset issued user_id=%s", user.id)
        self.email_service.send_email(
            recipient=user.email,
            subject="Password reset",
            body=self._build_password_reset_body(token),
        )
        return token

    def confirm_password_reset(self, token: str, new_password: str) -> None:
        self.logger.info("auth.confirm_password_reset start")
        if not validate_password_strength(new_password):
            raise AppException("Password does not meet complexity rules", 400, "weak_password")
        user = self.db.query(User).filter(User.password_reset_token_hash == hash_token(token)).first()
        if not user:
            raise AppException("Invalid reset token", 400, "invalid_token")
        expiry = user.password_reset_sent_at or datetime.now(timezone.utc) - timedelta(days=1)
        if expiry.tzinfo is None or expiry.tzinfo.utcoffset(expiry) is None:
            expiry = expiry.replace(tzinfo=timezone.utc)
        if expiry + timedelta(hours=2) < datetime.now(timezone.utc):
            raise AppException("Reset token expired", 400, "token_expired")
        user.hashed_password = get_password_hash(new_password)
        user.password_reset_token_hash = None
        user.password_reset_sent_at = None
        self.user_repo.update(user)
        self.logger.info("auth.confirm_password_reset success user_id=%s", user.id)
