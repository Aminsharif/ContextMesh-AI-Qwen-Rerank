import logging
from typing import Any

from fastapi import APIRouter, Depends, Query, Request, status
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.core.database import get_db
from app.core.dependencies import get_current_user, require_admin
from app.core.exceptions import AppException
from app.core.logging import get_request_id
from app.models.llm_model import LLMModel
from app.models.llm_provider import LLMProvider
from app.models.settings import Setting
from app.models.usage_log import USAGE_REQUEST_TYPES
from app.schemas.common import ResponseModel
from app.schemas.llm import (
    LLMModelCreate,
    LLMModelPublic,
    LLMModelUpdate,
    LLMModelValidate,
    LLMProviderCreate,
    LLMProviderUpdate,
    LLMProviderValidate,
    SettingCreate,
    SettingPublic,
    SettingUpdate,
)
from app.services.admin_audit_service import (
    ACTION_LLM_MODEL_CREATE,
    ACTION_LLM_MODEL_DELETE,
    ACTION_LLM_MODEL_UPDATE,
    ACTION_LLM_PROVIDER_CREATE,
    ACTION_LLM_PROVIDER_DELETE,
    ACTION_LLM_PROVIDER_UPDATE,
    AdminAuditService,
)
from app.services.llm_model_service import LLMModelService
from app.services.llm_provider_service import LLMProviderService
from app.services import llm_validation_service
from app.services.llm_usage_service import (
    build_admin_dashboard as _build_admin_dashboard,
    build_usage_analytics as _build_usage_analytics,
    build_usage_logs as _build_usage_logs,
    build_user_usage_summary as _build_user_usage_summary,
)
from app.services.llm_validation_service import (
    ALLOWED_PROVIDER_NAMES,
    _is_model_not_found_error,
    _provider_error_message,
    provider_public_payload as _provider_public_payload,
    validate_api_key as _validate_api_key,
    validate_model as _validate_model,
)
from app.services.settings_service import SettingsService
from app.utils.responses import success_response


router = APIRouter(dependencies=[Depends(get_current_user)])
logger = logging.getLogger(__name__)


def _audit_ctx(request: Request) -> dict[str, Any]:
    client = getattr(request, "client", None)
    ua = request.headers.get("user-agent")
    return {
        "ip_address": getattr(client, "host", None) if client else None,
        "user_agent": ua[:512] if ua else None,
        "request_id": get_request_id(),
    }

__all__ = [
    "router",
    "_provider_error_message",
    "_is_model_not_found_error",
    "_request_json",
    "_validate_chat_model",
]

_request_json = llm_validation_service._request_json


@router.get("/configuration/status", response_model=ResponseModel)
def get_configuration_status(
    db: Session = Depends(get_db),
):
    provider_count = int(
        db.execute(select(func.count()).select_from(LLMProvider)).scalar_one() or 0
    )
    chat_model_count = int(
        db.execute(
            select(func.count())
            .select_from(LLMModel)
            .where(func.lower(LLMModel.model_type) == "chat")
        ).scalar_one()
        or 0
    )
    embedding_model_count = int(
        db.execute(
            select(func.count())
            .select_from(LLMModel)
            .where(func.lower(LLMModel.model_type) == "embedding")
        ).scalar_one()
        or 0
    )
    reranker_model_count = int(
        db.execute(
            select(func.count())
            .select_from(LLMModel)
            .where(func.lower(LLMModel.model_type) == "reranker")
        ).scalar_one()
        or 0
    )
    settings_count = int(
        db.execute(select(func.count()).select_from(Setting)).scalar_one() or 0
    )
    missing: list[str] = []
    if provider_count == 0:
        missing.append("provider")
    if chat_model_count == 0 or embedding_model_count == 0:
        missing.append("models")
    if settings_count == 0:
        missing.append("settings")
    data = {
        "configured": len(missing) == 0,
        "missing": missing,
        "counts": {
            "providers": provider_count,
            "chat_models": chat_model_count,
            "embedding_models": embedding_model_count,
            "reranker_models": reranker_model_count,
            "settings": settings_count,
        },
    }
    return success_response(data, "Configuration status loaded")


def _validate_chat_model(
    provider_key: str,
    model_name: str,
    api_key: str | None,
    base_url: str | None,
) -> tuple[bool, str]:
    original_request_json = llm_validation_service._request_json
    llm_validation_service._request_json = _request_json
    try:
        return llm_validation_service._validate_chat_model(
            provider_key,
            model_name,
            api_key,
            base_url,
        )
    finally:
        llm_validation_service._request_json = original_request_json


@router.get("/providers", response_model=ResponseModel)
def list_providers(
    search: str | None = Query(None),
    status_filter: str | None = Query(None, alias="status"),
    limit: int = Query(50, ge=1, le=200),
    offset: int = Query(0, ge=0),
    db: Session = Depends(get_db),
    admin=Depends(require_admin),
):
    is_active = None
    if status_filter:
        status_value = status_filter.lower()
        if status_value == "active":
            is_active = True
        elif status_value == "inactive":
            is_active = False
    logger.info("llm_provider.list admin_id=%s", admin.id)
    service = LLMProviderService(db)
    providers, total = service.list_providers(search, is_active, limit, offset)
    data = [_provider_public_payload(item) for item in providers]
    # R12: stable pagination envelope shared across list endpoints.
    meta = {
        "total": total,
        "limit": limit,
        "offset": offset,
        "has_more": (offset + len(providers)) < total,
    }
    return success_response(data, "LLM providers loaded", meta)


@router.get("/providers/options", response_model=ResponseModel)
def list_provider_options(
    admin=Depends(require_admin),
):
    options = list(ALLOWED_PROVIDER_NAMES.values())
    return success_response(options, "LLM provider options loaded")


@router.get("/usage/request-types", response_model=ResponseModel)
def list_usage_request_types(
    admin=Depends(require_admin),
):
    data = list(USAGE_REQUEST_TYPES)
    meta = {"total": len(data)}
    return success_response(data, "Usage request types loaded", meta)


@router.get("/usage/logs", response_model=ResponseModel)
def list_usage_logs(
    user: str | None = Query(None),
    provider_name: str | None = Query(None),
    model_name: str | None = Query(None),
    request_type: str | None = Query(None),
    limit: int = Query(50, ge=1, le=200),
    offset: int = Query(0, ge=0),
    db: Session = Depends(get_db),
    admin=Depends(require_admin),
):
    logger.info(
        "usage.logs admin_id=%s user=%s provider_name=%s model_name=%s request_type=%s limit=%s offset=%s",
        admin.id,
        user,
        provider_name,
        model_name,
        request_type,
        limit,
        offset,
    )
    try:
        data, total = _build_usage_logs(
            db,
            user,
            provider_name,
            model_name,
            request_type,
            limit,
            offset,
        )
    except AppException:
        raise
    except Exception as exc:
        logger.exception("usage.logs error admin_id=%s", admin.id)
        raise AppException(
            "Failed to load usage logs",
            500,
            "usage_logs_load_failed",
        ) from exc
    # R12: stable pagination envelope shared across list endpoints.
    meta = {
        "total": total,
        "limit": limit,
        "offset": offset,
        "has_more": (offset + len(data)) < total,
    }
    logger.info(
        "usage.logs.loaded admin_id=%s count=%s total=%s",
        admin.id,
        len(data),
        total,
    )
    return success_response(data, "Usage logs loaded", meta)


@router.get("/usage/users/{user_id}/summary", response_model=ResponseModel)
def get_user_usage_summary(
    user_id: str,
    db: Session = Depends(get_db),
    admin=Depends(require_admin),
):
    logger.info("usage.user_summary admin_id=%s user_id=%s", admin.id, user_id)
    try:
        data = _build_user_usage_summary(db, user_id)
    except AppException:
        raise
    except Exception as exc:
        logger.exception("usage.user_summary error admin_id=%s user_id=%s", admin.id, user_id)
        raise AppException(
            "Failed to load user usage summary",
            500,
            "usage_user_summary_load_failed",
        ) from exc
    logger.info(
        "usage.user_summary.loaded admin_id=%s user_id=%s api_calls=%s",
        admin.id,
        user_id,
        data["api_calls"],
    )
    return success_response(data, "User usage summary loaded")


@router.get("/usage/analytics", response_model=ResponseModel)
def get_usage_analytics(
    window_days: int = Query(7, ge=1, le=30),
    db: Session = Depends(get_db),
    admin=Depends(require_admin),
):
    logger.info("usage.analytics admin_id=%s window_days=%s", admin.id, window_days)
    try:
        data = _build_usage_analytics(db, window_days)
    except AppException:
        raise
    except Exception as exc:
        logger.exception("usage.analytics error admin_id=%s", admin.id)
        raise AppException(
            "Failed to load usage analytics",
            500,
            "usage_analytics_load_failed",
        ) from exc
    logger.info(
        "usage.analytics.loaded admin_id=%s total_requests=%s total_tokens=%s",
        admin.id,
        data["summary"]["total_requests"],
        data["summary"]["total_tokens"],
    )
    return success_response(data, "Usage analytics loaded", {"window_days": window_days})


@router.get("/usage/dashboard", response_model=ResponseModel)
def get_usage_dashboard(
    window_days: int = Query(7, ge=1, le=30),
    db: Session = Depends(get_db),
    admin=Depends(require_admin),
):
    logger.info("usage.dashboard admin_id=%s window_days=%s", admin.id, window_days)
    try:
        data = _build_admin_dashboard(window_days, db)
    except AppException:
        raise
    except Exception as exc:
        logger.exception("usage.dashboard error admin_id=%s", admin.id)
        raise AppException(
            "Failed to load dashboard usage",
            500,
            "usage_dashboard_load_failed",
        ) from exc
    logger.info(
        "usage.dashboard.loaded admin_id=%s total_users=%s total_tokens=%s",
        admin.id,
        data["summary"]["total_users"],
        data["summary"]["total_tokens"],
    )
    return success_response(data, "Dashboard usage loaded", {"window_days": window_days})


@router.get("/providers/{provider_id}", response_model=ResponseModel)
def get_provider(
    provider_id: str,
    db: Session = Depends(get_db),
    admin=Depends(require_admin),
):
    logger.info("llm_provider.get admin_id=%s provider_id=%s", admin.id, provider_id)
    service = LLMProviderService(db)
    provider = service.get_provider(provider_id)
    return success_response(_provider_public_payload(provider), "LLM provider loaded")


@router.post("/providers/validate", response_model=ResponseModel)
def validate_provider(
    payload: LLMProviderValidate,
    admin=Depends(require_admin),
):
    normalized_name = payload.name.strip().lower()
    canonical_name = ALLOWED_PROVIDER_NAMES.get(normalized_name)
    if not canonical_name:
        raise AppException("Unsupported LLM provider", 400, "llm_provider_invalid")
    api_key_value = (payload.api_key or "").strip()
    base_url_value = (payload.base_url or "").strip() or None
    if canonical_name.lower() != "ollama" and not api_key_value:
        raise AppException(
            "API key is required for this provider",
            400,
            "llm_provider_api_key_required",
        )
    status_code = _validate_api_key(normalized_name, api_key_value, base_url_value)
    if 200 <= status_code < 300:
        return success_response(
            {"valid": True, "message": "API key is valid."},
            "API key validated",
        )
    if status_code in {401, 403}:
        return success_response(
            {"valid": False, "message": "API key is invalid."},
            "API key validated",
        )
    return success_response(
        {
            "valid": False,
            "message": "Unable to validate API key with the provider.",
        },
        "API key validated",
    )


@router.post("/providers", response_model=ResponseModel, status_code=status.HTTP_201_CREATED)
def create_provider(
    payload: LLMProviderCreate,
    request: Request,
    db: Session = Depends(get_db),
    admin=Depends(require_admin),
):
    logger.info("llm_provider.create admin_id=%s", admin.id)
    normalized_name = payload.name.strip().lower()
    canonical_name = ALLOWED_PROVIDER_NAMES.get(normalized_name)
    if not canonical_name:
        raise AppException("Unsupported LLM provider", 400, "llm_provider_invalid")
    api_key_value = (payload.api_key or "").strip()
    if canonical_name.lower() != "ollama" and not api_key_value:
        raise AppException(
            "API key is required for this provider", 400, "llm_provider_api_key_required"
        )
    service = LLMProviderService(db)
    provider = service.create_provider(
        canonical_name,
        payload.type,
        payload.base_url,
        api_key_value or None,
        payload.is_active,
    )
    # L2: do NOT log api_key, even hashed — we don't want it in compliance
    # exports. Only the canonical provider name + type goes into details.
    ctx = _audit_ctx(request)
    AdminAuditService(db).record(
        action=ACTION_LLM_PROVIDER_CREATE,
        target_type="llm_provider",
        target_id=provider.id,
        actor_user_id=admin.id,
        actor_email=admin.email,
        ip_address=ctx.get("ip_address"),
        user_agent=ctx.get("user_agent"),
        request_id=ctx.get("request_id"),
        details={"name": canonical_name, "type": payload.type, "is_active": payload.is_active},
    )
    return success_response(_provider_public_payload(provider), "LLM provider created")


@router.patch("/providers/{provider_id}", response_model=ResponseModel)
def update_provider(
    provider_id: str,
    payload: LLMProviderUpdate,
    request: Request,
    db: Session = Depends(get_db),
    admin=Depends(require_admin),
):
    logger.info("llm_provider.update admin_id=%s provider_id=%s", admin.id, provider_id)
    service = LLMProviderService(db)
    existing_provider = service.get_provider(provider_id)
    target_name = (payload.name or existing_provider.name).strip()
    if target_name:
        normalized_name = target_name.lower()
        api_key_value = (
            payload.api_key
            if payload.api_key is not None
            else existing_provider.get_api_key()
        )
        api_key_value = (api_key_value or "").strip()
        if normalized_name != "ollama" and not api_key_value:
            raise AppException(
                "API key is required for this provider",
                400,
                "llm_provider_api_key_required",
            )
    provider = service.update_provider(
        provider_id,
        payload.name,
        payload.type,
        payload.base_url,
        payload.api_key,
        payload.is_active,
    )
    ctx = _audit_ctx(request)
    # Audit: capture which fields changed (not values for api_key).
    changed_fields = [
        f for f in ("name", "type", "base_url", "is_active")
        if getattr(payload, f) is not None
    ]
    if payload.api_key is not None:
        changed_fields.append("api_key")
    AdminAuditService(db).record(
        action=ACTION_LLM_PROVIDER_UPDATE,
        target_type="llm_provider",
        target_id=provider.id,
        actor_user_id=admin.id,
        actor_email=admin.email,
        ip_address=ctx.get("ip_address"),
        user_agent=ctx.get("user_agent"),
        request_id=ctx.get("request_id"),
        details={"changed_fields": changed_fields},
    )
    return success_response(_provider_public_payload(provider), "LLM provider updated")


@router.delete("/providers/{provider_id}", response_model=ResponseModel)
def delete_provider(
    provider_id: str,
    request: Request,
    db: Session = Depends(get_db),
    admin=Depends(require_admin),
):
    logger.info("llm_provider.delete admin_id=%s provider_id=%s", admin.id, provider_id)
    service = LLMProviderService(db)
    # Snapshot the provider before delete so the audit row carries name/type
    # even though the row is gone after the delete commits.
    snapshot = service.get_provider(provider_id)
    snapshot_name = snapshot.name
    snapshot_type = snapshot.type
    service.delete_provider(provider_id)
    ctx = _audit_ctx(request)
    AdminAuditService(db).record(
        action=ACTION_LLM_PROVIDER_DELETE,
        target_type="llm_provider",
        target_id=provider_id,
        actor_user_id=admin.id,
        actor_email=admin.email,
        ip_address=ctx.get("ip_address"),
        user_agent=ctx.get("user_agent"),
        request_id=ctx.get("request_id"),
        details={"deleted_name": snapshot_name, "deleted_type": snapshot_type},
    )
    return success_response({"provider_id": provider_id}, "LLM provider deleted")


@router.get("/models", response_model=ResponseModel)
def list_models(
    search: str | None = Query(None),
    provider_id: str | None = Query(None),
    model_type: str | None = Query(None),
    status_filter: str | None = Query(None, alias="status"),
    limit: int = Query(50, ge=1, le=200),
    offset: int = Query(0, ge=0),
    db: Session = Depends(get_db),
    admin=Depends(require_admin),
):
    is_active = None
    if status_filter:
        status_value = status_filter.lower()
        if status_value == "active":
            is_active = True
        elif status_value == "inactive":
            is_active = False
    logger.info("llm_model.list admin_id=%s", admin.id)
    service = LLMModelService(db)
    models, total = service.list_models(
        search, provider_id, model_type, is_active, limit, offset
    )
    data = [LLMModelPublic.model_validate(item).model_dump() for item in models]
    # R12: stable pagination envelope shared across list endpoints.
    meta = {
        "total": total,
        "limit": limit,
        "offset": offset,
        "has_more": (offset + len(models)) < total,
    }
    return success_response(data, "LLM models loaded", meta)


@router.post("/models/validate", response_model=ResponseModel)
def validate_model(
    payload: LLMModelValidate,
    db: Session = Depends(get_db),
    admin=Depends(require_admin),
):
    provider_service = LLMProviderService(db)
    provider = provider_service.get_provider(payload.provider_id)
    model_name = payload.model.strip()
    model_type = payload.model_type.strip().lower()
    if not model_name:
        raise AppException("Model name is required", 400, "llm_model_name_required")
    if model_type not in {"chat", "embedding", "reranker"}:
        raise AppException("Unsupported model type", 400, "llm_model_type_invalid")
    is_valid, message = _validate_model(
        provider.name,
        model_name,
        model_type,
        provider.get_api_key(),
        provider.base_url,
    )
    return success_response({"valid": is_valid, "message": message}, "LLM model validated")


@router.get("/models/{model_id}", response_model=ResponseModel)
def get_model(
    model_id: str,
    db: Session = Depends(get_db),
    admin=Depends(require_admin),
):
    logger.info("llm_model.get admin_id=%s model_id=%s", admin.id, model_id)
    service = LLMModelService(db)
    model = service.get_model(model_id)
    return success_response(LLMModelPublic.model_validate(model), "LLM model loaded")


@router.post("/models", response_model=ResponseModel, status_code=status.HTTP_201_CREATED)
def create_model(
    payload: LLMModelCreate,
    request: Request,
    db: Session = Depends(get_db),
    admin=Depends(require_admin),
):
    logger.info("llm_model.create admin_id=%s", admin.id)
    provider_service = LLMProviderService(db)
    provider = provider_service.get_provider(payload.provider_id)
    model_name = payload.model.strip()
    model_type = payload.model_type.strip().lower()
    if not model_name:
        raise AppException("Model name is required", 400, "llm_model_name_required")
    if model_type not in {"chat", "embedding", "reranker"}:
        raise AppException("Unsupported model type", 400, "llm_model_type_invalid")
    is_valid, message = _validate_model(
        provider.name,
        model_name,
        model_type,
        provider.get_api_key(),
        provider.base_url,
    )
    if not is_valid:
        raise AppException(message, 400, "llm_model_validation_failed")
    service = LLMModelService(db)
    model = service.create_model(
        payload.provider_id,
        payload.name,
        payload.model,
        payload.model_type,
        payload.context_size,
        payload.input_cost,
        payload.output_cost,
        payload.embedding_dimension,
        payload.is_active,
    )
    ctx = _audit_ctx(request)
    AdminAuditService(db).record(
        action=ACTION_LLM_MODEL_CREATE,
        target_type="llm_model",
        target_id=model.id,
        actor_user_id=admin.id,
        actor_email=admin.email,
        ip_address=ctx.get("ip_address"),
        user_agent=ctx.get("user_agent"),
        request_id=ctx.get("request_id"),
        details={
            "provider_id": payload.provider_id,
            "name": payload.name,
            "model": payload.model,
            "model_type": payload.model_type,
        },
    )
    return success_response(LLMModelPublic.model_validate(model), "LLM model created")


@router.patch("/models/{model_id}", response_model=ResponseModel)
def update_model(
    model_id: str,
    payload: LLMModelUpdate,
    request: Request,
    db: Session = Depends(get_db),
    admin=Depends(require_admin),
):
    logger.info("llm_model.update admin_id=%s model_id=%s", admin.id, model_id)
    service = LLMModelService(db)
    if (
        payload.provider_id is not None
        or payload.model is not None
        or payload.model_type is not None
    ):
        existing_model = service.get_model(model_id)
        provider_id = payload.provider_id or existing_model.provider_id
        model_name = (payload.model or existing_model.model).strip()
        model_type = (payload.model_type or existing_model.model_type).strip().lower()
        if not model_name:
            raise AppException("Model name is required", 400, "llm_model_name_required")
        if model_type not in {"chat", "embedding", "reranker"}:
            raise AppException("Unsupported model type", 400, "llm_model_type_invalid")
        provider_service = LLMProviderService(db)
        provider = provider_service.get_provider(provider_id)
        is_valid, message = _validate_model(
            provider.name,
            model_name,
            model_type,
            provider.get_api_key(),
            provider.base_url,
        )
        if not is_valid:
            raise AppException(message, 400, "llm_model_validation_failed")
    model = service.update_model(
        model_id,
        payload.provider_id,
        payload.name,
        payload.model,
        payload.model_type,
        payload.context_size,
        payload.input_cost,
        payload.output_cost,
        payload.embedding_dimension,
        payload.is_active,
    )
    ctx = _audit_ctx(request)
    changed_fields = [
        f for f in (
            "provider_id", "name", "model", "model_type", "context_size",
            "input_cost", "output_cost", "embedding_dimension", "is_active",
        ) if getattr(payload, f) is not None
    ]
    AdminAuditService(db).record(
        action=ACTION_LLM_MODEL_UPDATE,
        target_type="llm_model",
        target_id=model.id,
        actor_user_id=admin.id,
        actor_email=admin.email,
        ip_address=ctx.get("ip_address"),
        user_agent=ctx.get("user_agent"),
        request_id=ctx.get("request_id"),
        details={"changed_fields": changed_fields},
    )
    return success_response(LLMModelPublic.model_validate(model), "LLM model updated")


@router.delete("/models/{model_id}", response_model=ResponseModel)
def delete_model(
    model_id: str,
    request: Request,
    db: Session = Depends(get_db),
    admin=Depends(require_admin),
):
    logger.info("llm_model.delete admin_id=%s model_id=%s", admin.id, model_id)
    service = LLMModelService(db)
    snapshot = service.get_model(model_id)
    snapshot_name = snapshot.name
    snapshot_model = snapshot.model
    service.delete_model(model_id)
    ctx = _audit_ctx(request)
    AdminAuditService(db).record(
        action=ACTION_LLM_MODEL_DELETE,
        target_type="llm_model",
        target_id=model_id,
        actor_user_id=admin.id,
        actor_email=admin.email,
        ip_address=ctx.get("ip_address"),
        user_agent=ctx.get("user_agent"),
        request_id=ctx.get("request_id"),
        details={"deleted_name": snapshot_name, "deleted_model": snapshot_model},
    )
    return success_response({"model_id": model_id}, "LLM model deleted")


@router.get("/settings", response_model=ResponseModel)
def list_settings(
    limit: int = Query(50, ge=1, le=200),
    offset: int = Query(0, ge=0),
    db: Session = Depends(get_db),
    admin=Depends(require_admin),
):
    logger.info("settings.list admin_id=%s", admin.id)
    service = SettingsService(db)
    settings_items, total = service.list_settings(limit, offset)
    data = [
        SettingPublic.model_validate(item).model_dump(by_alias=True)
        for item in settings_items
    ]
    # R12: stable pagination envelope shared across list endpoints.
    meta = {
        "total": total,
        "limit": limit,
        "offset": offset,
        "has_more": (offset + len(settings_items)) < total,
    }
    return success_response(data, "Settings loaded", meta)


@router.get("/settings/{setting_id}", response_model=ResponseModel)
def get_setting(
    setting_id: str,
    db: Session = Depends(get_db),
    admin=Depends(require_admin),
):
    logger.info("settings.get admin_id=%s setting_id=%s", admin.id, setting_id)
    service = SettingsService(db)
    setting = service.get_setting(setting_id)
    return success_response(
        SettingPublic.model_validate(setting).model_dump(by_alias=True),
        "Setting loaded",
    )


@router.post("/settings", response_model=ResponseModel, status_code=status.HTTP_201_CREATED)
def create_setting(
    payload: SettingCreate,
    db: Session = Depends(get_db),
    admin=Depends(require_admin),
):
    logger.info("settings.create admin_id=%s", admin.id)
    service = SettingsService(db)
    setting = service.create_setting(
        payload.temperature,
        payload.max_tokens,
        payload.chunk_size,
        payload.chunk_overlap,
        payload.model_config_data,
    )
    return success_response(
        SettingPublic.model_validate(setting).model_dump(by_alias=True),
        "Setting created",
    )


@router.patch("/settings/{setting_id}", response_model=ResponseModel)
def update_setting(
    setting_id: str,
    payload: SettingUpdate,
    db: Session = Depends(get_db),
    admin=Depends(require_admin),
):
    logger.info("settings.update admin_id=%s setting_id=%s", admin.id, setting_id)
    service = SettingsService(db)
    setting = service.update_setting(
        setting_id,
        payload.temperature,
        payload.max_tokens,
        payload.chunk_size,
        payload.chunk_overlap,
        payload.model_config_data,
    )
    return success_response(
        SettingPublic.model_validate(setting).model_dump(by_alias=True),
        "Setting updated",
    )


@router.delete("/settings/{setting_id}", response_model=ResponseModel)
def delete_setting(
    setting_id: str,
    db: Session = Depends(get_db),
    admin=Depends(require_admin),
):
    logger.info("settings.delete admin_id=%s setting_id=%s", admin.id, setting_id)
    service = SettingsService(db)
    service.delete_setting(setting_id)
    return success_response({"setting_id": setting_id}, "Setting deleted")
