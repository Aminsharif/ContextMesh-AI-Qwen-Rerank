import logging
from pathlib import Path
from typing import Any
from uuid import uuid4

from fastapi import APIRouter, Depends, status, File, UploadFile, Request, Query
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.core.database import get_db
from app.core.dependencies import get_current_user, require_admin
from app.core.exceptions import AppException
from app.core.logging import get_request_id
from app.schemas.common import ResponseModel
from app.schemas.user import (
    AdminPasswordReset,
    UserMe,
    UserPasswordChange,
    UserPublic,
    UserStatusUpdate,
    UserUpdate,
)
from app.services.user_service import UserService
from app.utils.responses import success_response


router = APIRouter(dependencies=[Depends(get_current_user)])
logger = logging.getLogger(__name__)


def _audit_ctx(request: Request) -> dict[str, Any]:
    """Bundle HTTP-only context (IP, UA, request_id) the service layer
    can't see on its own. Centralized here so each admin route is one line.
    """
    client = getattr(request, "client", None)
    ua = request.headers.get("user-agent")
    return {
        "ip_address": getattr(client, "host", None) if client else None,
        "user_agent": ua[:512] if ua else None,
        "request_id": get_request_id(),
    }


@router.get(
    "/me",
    response_model=ResponseModel,
    summary="Return the authenticated user's profile",
)
def me(current_user=Depends(get_current_user)):
    logger.info("user.me user_id=%s", current_user.id)
    return success_response(UserMe.model_validate(current_user), "Profile loaded")


@router.put("/me", response_model=ResponseModel)
def update_me(
    payload: UserUpdate,
    db: Session = Depends(get_db),
    current_user=Depends(get_current_user),
):
    logger.info("user.update_me user_id=%s", current_user.id)
    service = UserService(db)
    user = service.update_user(
        current_user,
        payload.full_name,
        payload.profile_image,
        payload.password,
    )
    return success_response(UserMe.model_validate(user), "Profile updated")


@router.post("/me/profile-image", response_model=ResponseModel, status_code=status.HTTP_200_OK)
async def upload_profile_image(
    request: Request,
    file: UploadFile = File(...),
    db: Session = Depends(get_db),
    current_user=Depends(get_current_user),
):
    logger.info("user.upload_profile_image user_id=%s", current_user.id)
    if not file.filename:
        raise AppException("File name is required", 400, "invalid_file")

    content_type = file.content_type or ""
    allowed_types = {
        "image/jpeg": ".jpg",
        "image/png": ".png",
        "image/webp": ".webp",
        "image/gif": ".gif",
    }
    if content_type not in allowed_types:
        raise AppException("Unsupported image type", 400, "unsupported_file")

    settings = get_settings()
    storage_root = Path(settings.FILE_UPLOAD_DIR or "storage")
    user_dir = storage_root / "profile" / current_user.id
    user_dir.mkdir(parents=True, exist_ok=True)
    stored_name = f"{uuid4().hex}{allowed_types[content_type]}"
    destination = user_dir / stored_name
    max_bytes = settings.FILE_UPLOAD_MAX_MB * 1024 * 1024
    total_bytes = 0

    try:
        with destination.open("wb") as handle:
            while True:
                chunk = await file.read(1024 * 1024)
                if not chunk:
                    break
                total_bytes += len(chunk)
                if total_bytes > max_bytes:
                    raise AppException("File exceeds upload size limit", 413, "file_too_large")
                handle.write(chunk)
    except AppException:
        if destination.exists():
            destination.unlink(missing_ok=True)
        raise
    except Exception as exc:
        if destination.exists():
            destination.unlink(missing_ok=True)
        logger.exception("user.upload_profile_image error user_id=%s", current_user.id)
        raise AppException("Failed to store file", 500, "file_store_failed") from exc

    url_path = f"/profile/{current_user.id}/{stored_name}"
    base_url = str(request.base_url).rstrip("/")
    full_url = f"{base_url}{url_path}"

    service = UserService(db)
    user = service.update_user(current_user, None, full_url, None)
    return success_response(UserMe.model_validate(user), "Profile image updated")


@router.post("/me/password", response_model=ResponseModel, status_code=status.HTTP_200_OK)
def change_password(
    payload: UserPasswordChange,
    db: Session = Depends(get_db),
    current_user=Depends(get_current_user),
):
    logger.info("user.change_password user_id=%s", current_user.id)
    service = UserService(db)
    service.change_password(current_user, payload.current_password, payload.new_password)
    return success_response(message="Password updated")


@router.get("/{user_id}", response_model=ResponseModel)
def get_user(user_id: str, db: Session = Depends(get_db)):
    logger.info("user.get_user user_id=%s", user_id)
    service = UserService(db)
    user = service.get_user(user_id)
    return success_response(UserPublic.model_validate(user), "User loaded")


@router.get(
    "/",
    response_model=ResponseModel,
    summary="Admin: paginated user list with search/role/status filters",
    description=(
        "Returns up to `limit` users (≤100) matching the search/role/status filters. "
        "The response `meta` block carries `total`, `limit`, `offset`, and `has_more` "
        "so clients can drive pagination without recomputing arithmetic."
    ),
)
def list_users(
    search: str | None = Query(None),
    role: str | None = Query(None),
    status_filter: str | None = Query(None, alias="status"),
    limit: int = Query(20, ge=1, le=100),
    offset: int = Query(0, ge=0),
    db: Session = Depends(get_db),
    admin=Depends(require_admin),
):
    logger.info("user.list_users admin_id=%s", admin.id)
    service = UserService(db)
    is_active = None
    if status_filter:
        status_value = status_filter.lower()
        if status_value == "active":
            is_active = True
        elif status_value == "inactive":
            is_active = False
    users, total = service.list_users(search, role, is_active, limit, offset)
    data = [UserPublic.model_validate(user).model_dump() for user in users]
    # R12: include has_more so the client doesn't have to redo the math
    # (and so the contract matches Page[T] elsewhere).
    meta = {
        "total": total,
        "limit": limit,
        "offset": offset,
        "has_more": (offset + len(users)) < total,
    }
    logger.info("user.list_users admin_id=%s total=%s", admin.id, total)
    return success_response(data, "Users loaded", meta)


@router.patch("/{user_id}/status", response_model=ResponseModel)
def update_user_status(
    user_id: str,
    payload: UserStatusUpdate,
    request: Request,
    db: Session = Depends(get_db),
    admin=Depends(require_admin),
):
    logger.info("user.update_status admin_id=%s user_id=%s", admin.id, user_id)
    service = UserService(db)
    user = service.set_user_active(
        user_id,
        payload.is_active,
        actor=admin,
        audit_context=_audit_ctx(request),
    )
    return success_response(UserPublic.model_validate(user).model_dump(), "User status updated")


@router.patch("/{user_id}/password", response_model=ResponseModel, status_code=status.HTTP_200_OK)
def reset_user_password(
    user_id: str,
    payload: AdminPasswordReset,
    request: Request,
    db: Session = Depends(get_db),
    admin=Depends(require_admin),
):
    logger.info("user.reset_password admin_id=%s user_id=%s", admin.id, user_id)
    service = UserService(db)
    user = service.set_user_password(
        user_id,
        payload.password,
        actor=admin,
        audit_context=_audit_ctx(request),
    )
    return success_response(UserPublic.model_validate(user).model_dump(), "User password updated")


@router.delete(
    "/{user_id}",
    response_model=ResponseModel,
    summary="Admin: hard-delete a user and cascade-clean their data",
    description=(
        "Deletes the user, their refresh tokens, and every owned document "
        "(including vector store + parent/child rows). Logs an audit row "
        "(`admin_audit_logs`, action=`user.delete`) before returning."
    ),
)
def delete_user(
    user_id: str,
    request: Request,
    db: Session = Depends(get_db),
    admin=Depends(require_admin),
):
    logger.info("user.delete admin_id=%s user_id=%s", admin.id, user_id)
    service = UserService(db)
    service.delete_user(user_id, actor=admin, audit_context=_audit_ctx(request))
    return success_response({"user_id": user_id}, "User deleted")
