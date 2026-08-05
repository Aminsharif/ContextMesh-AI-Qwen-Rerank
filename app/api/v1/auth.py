import logging

from fastapi import APIRouter, Depends, Request, status
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.core.database import get_db
from app.core.exceptions import AppException
from app.middleware.rate_limit import email_or_ip_identifier, rate_limit_dep
from app.schemas.auth import (
    EmailVerificationResponse,
    LoginRequest,
    LogoutRequest,
    PasswordResetConfirm,
    PasswordResetRequest,
    RefreshRequest,
    RegisterRequest,
)
from app.schemas.common import ResponseModel
from app.services.auth_service import AuthService, compute_device_fingerprint
from app.utils.responses import success_response


router = APIRouter()
settings = get_settings()
logger = logging.getLogger(__name__)


# --- Rate-limit policies for auth endpoints ---------------------------------
# Numbers chosen for "block obvious abuse, don't break legit flows":
#   * register/login: 10/min per IP — covers a real user mistyping password,
#     blocks credential-stuffing scanners (which need thousands/sec).
#   * refresh:        30/min per IP — single-page apps refresh frequently.
#   * password-reset / forgot-password: 5/min per (IP+email). The combined
#     identifier means an attacker can't enumerate emails by cycling targets
#     from one IP, while a user behind a corporate NAT can still legitimately
#     reset their own password.
#   * verify-email:   20/min per IP — emails sometimes get shared/refreshed.
_LOGIN_LIMIT = rate_limit_dep("auth_login", times=10, per_seconds=60)
_REGISTER_LIMIT = rate_limit_dep("auth_register", times=10, per_seconds=60)
_REFRESH_LIMIT = rate_limit_dep("auth_refresh", times=30, per_seconds=60)
_VERIFY_LIMIT = rate_limit_dep("auth_verify", times=20, per_seconds=60)
_PWRESET_LIMIT = rate_limit_dep(
    "auth_password_reset",
    times=5,
    per_seconds=60,
    identifier=email_or_ip_identifier("email"),
)
_PWRESET_CONFIRM_LIMIT = rate_limit_dep("auth_password_reset_confirm", times=10, per_seconds=60)


def _send_password_reset_email(email: str, db: Session):
    service = AuthService(db)
    token = service.request_password_reset(email)
    data = {}
    if token and settings.EXPOSE_INTERNAL_TOKENS:
        data["reset_token"] = token
    return token, data


def _device_context(request: Request) -> tuple[str | None, str | None]:
    """Pull (fingerprint, label) off the FastAPI Request for L3 device
    binding. Returns (None, None) when device binding is disabled.
    """
    ua = request.headers.get("user-agent")
    label = (ua or "")[:255] or None
    if not settings.REFRESH_TOKEN_DEVICE_BINDING_ENABLED:
        return None, label
    client = getattr(request, "client", None)
    ip = getattr(client, "host", None) if client else None
    fingerprint = compute_device_fingerprint(
        ua,
        ip,
        ignore_ip=settings.REFRESH_TOKEN_DEVICE_BINDING_IGNORE_IP,
    )
    return fingerprint, label


@router.post(
    "/register",
    response_model=ResponseModel,
    status_code=status.HTTP_201_CREATED,
    dependencies=[Depends(_REGISTER_LIMIT)],
    summary="Register a new user",
    description=(
        "Creates a user with email + password and dispatches an email-verification "
        "token. Returns 409 when email/username already exists, 400 on weak passwords. "
        "Rate-limited per IP."
    ),
)
def register(payload: RegisterRequest, db: Session = Depends(get_db)):
    logger.info("auth.register request email=%s username=%s", payload.email, payload.username)
    service = AuthService(db)
    user, verification_token = service.register_user(
        email=payload.email,
        username=payload.username,
        password=payload.password,
        full_name=payload.full_name,
    )
    logger.info("auth.register success user_id=%s", user.id)
    data = {
        "user_id": user.id,
        "email": user.email,
        "username": user.username,
    }
    if settings.EXPOSE_INTERNAL_TOKENS:
        data["verification_token"] = verification_token
    return success_response(data, "Registration successful")


@router.post(
    "/login",
    response_model=ResponseModel,
    dependencies=[Depends(_LOGIN_LIMIT)],
    summary="Exchange credentials for access + refresh tokens",
    description=(
        "Returns a 30-minute access token and a 7-day refresh token. The refresh "
        "chain has a hard cap at REFRESH_TOKEN_CHAIN_MAX_DAYS regardless of refresh "
        "frequency. With device binding enabled, the issuing device's UA fingerprint "
        "is bound to the chain and refresh from a different device fails."
    ),
)
def login(payload: LoginRequest, request: Request, db: Session = Depends(get_db)):
    logger.info("auth.login request email=%s", payload.email)
    service = AuthService(db)
    user = service.authenticate(payload.email, payload.password)
    fingerprint, label = _device_context(request)
    tokens = service.create_tokens(user, device_fingerprint=fingerprint, device_label=label)
    data={
        "tokens":tokens,
        "user":{
            "id":user.id,
            "email":user.email,
            "username":user.username,
            "role":user.role,
            "full_name":user.full_name,
            "profile_image":user.profile_image,
        }
    }
    logger.info("auth.login success user_id=%s", user.id)
    return success_response(data, "Login successful")


@router.post(
    "/refresh",
    response_model=ResponseModel,
    dependencies=[Depends(_REFRESH_LIMIT)],
    summary="Rotate the refresh token (revokes the old one)",
    description=(
        "Each refresh issues a new pair AND revokes the presented refresh token. "
        "Reusing a revoked token returns 401. Returns 401/refresh_chain_expired when "
        "the chain hits its absolute lifetime; returns 401/refresh_device_mismatch "
        "when device binding is on and the UA fingerprint differs from the issuing device."
    ),
)
def refresh(payload: RefreshRequest, request: Request, db: Session = Depends(get_db)):
    logger.info("auth.refresh request")
    service = AuthService(db)
    fingerprint, label = _device_context(request)
    tokens = service.refresh_tokens(
        payload.refresh_token,
        device_fingerprint=fingerprint,
        device_label=label,
    )
    logger.info("auth.refresh success")
    return success_response(tokens, "Token refreshed")


@router.post("/logout", response_model=ResponseModel, status_code=status.HTTP_200_OK)
def logout(payload: LogoutRequest, db: Session = Depends(get_db)):
    logger.info("auth.logout request")
    service = AuthService(db)
    service.logout(payload.refresh_token)
    logger.info("auth.logout success")
    return success_response(message="Logged out")


@router.get(
    "/verify-email/{token}",
    response_model=ResponseModel,
    dependencies=[Depends(_VERIFY_LIMIT)],
)
def verify_email(token: str, db: Session = Depends(get_db)):
    logger.info("auth.verify_email request")
    service = AuthService(db)
    verified = service.verify_email(token)
    logger.info("auth.verify_email success verified=%s", verified)
    return success_response(EmailVerificationResponse(verified=verified), "Email verified")


@router.post(
    "/password-reset",
    response_model=ResponseModel,
    status_code=status.HTTP_200_OK,
    dependencies=[Depends(_PWRESET_LIMIT)],
)
def password_reset(payload: PasswordResetRequest, db: Session = Depends(get_db)):
    logger.info("auth.password_reset request email=%s", payload.email)
    token, data = _send_password_reset_email(payload.email, db)
    if not token:
        logger.info("auth.password_reset email_not_found email=%s", payload.email)
        raise AppException("Email not found", 404, "email_not_found")
    logger.info("auth.password_reset success email=%s", payload.email)
    return success_response(data, "Password reset sent")


@router.post(
    "/forgot-password/send-email",
    response_model=ResponseModel,
    status_code=status.HTTP_200_OK,
    dependencies=[Depends(_PWRESET_LIMIT)],
)
def forgot_password_send_email(payload: PasswordResetRequest, db: Session = Depends(get_db)):
    logger.info("auth.forgot_password_send_email request email=%s", payload.email)
    token, data = _send_password_reset_email(payload.email, db)
    if token:
        logger.info("auth.forgot_password_send_email success email=%s", payload.email)
    else:
        logger.info("auth.forgot_password_send_email email_not_found email=%s", payload.email)
    return success_response(data, "If the email exists, a reset link has been sent")


@router.post(
    "/password-reset/confirm",
    response_model=ResponseModel,
    status_code=status.HTTP_200_OK,
    dependencies=[Depends(_PWRESET_CONFIRM_LIMIT)],
)
def password_reset_confirm(payload: PasswordResetConfirm, db: Session = Depends(get_db)):
    logger.info("auth.password_reset_confirm request")
    service = AuthService(db)
    service.confirm_password_reset(payload.token, payload.new_password)
    logger.info("auth.password_reset_confirm success")
    return success_response(message="Password reset confirmed")
