import logging

from fastapi import Depends, Request
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from sqlalchemy.orm import Session

from app.core.database import get_db
from app.core.exceptions import AppException
from app.core.security import TokenTypeError, TokenValidationError, decode_token
from app.repositories.user_repository import UserRepository


security = HTTPBearer(auto_error=False)
logger = logging.getLogger(__name__)


def _cookie_bearer_token(request: Request) -> str | None:
    token = request.cookies.get("access_token")
    if not token:
        return None
    stripped = token.strip()
    if stripped.lower().startswith("bearer "):
        return stripped[7:].strip() or None
    return stripped or None


def get_current_user(
    request: Request,
    credentials: HTTPAuthorizationCredentials = Depends(security),
    db: Session = Depends(get_db),
):
    auth_header_token = credentials.credentials if credentials else None
    cookie_token = _cookie_bearer_token(request) if request is not None else None
    if auth_header_token and cookie_token and auth_header_token != cookie_token:
        logger.warning("auth.ambiguous_credentials")
        raise AppException("Invalid token", 401, "invalid_token")
    token = auth_header_token or cookie_token
    if not token:
        raise AppException("Not authenticated", 401, "not_authenticated")
    try:
        payload = decode_token(token, token_type="access")
    except (TokenValidationError, TokenTypeError) as exc:
        raise AppException("Invalid token", 401, "invalid_token") from exc
    user = UserRepository(db).get_by_id(payload.get("sub"))
    if not user:
        raise AppException("User not found", 404, "user_not_found")
    if not user.is_active:
        raise AppException("User is inactive", 403, "inactive_user")
    logger.info("auth.current_user user_id=%s role=%s", user.id, user.role)
    return user


def require_admin(user=Depends(get_current_user)):
    if user.role != "admin":
        raise AppException("Admin access required", 403, "forbidden")
    logger.info("auth.require_admin user_id=%s", user.id)
    return user
