import logging
from datetime import datetime, timedelta

from sqlalchemy import case, func, select
from sqlalchemy.orm import Session

from app.core.exceptions import AppException
from app.models.document import Document
from app.models.llm_model import LLMModel
from app.models.llm_provider import LLMProvider
from app.models.usage_log import REQUEST_TYPE_CHAT_ONLY, REQUEST_TYPE_EMBEDDING, UsageLog
from app.models.user import User

logger = logging.getLogger(__name__)


def build_usage_analytics(db: Session, window_days: int) -> dict:
    logger.info("llm_usage.analytics.build window_days=%s", window_days)
    try:
        today = datetime.utcnow().date()
        start_date = today - timedelta(days=window_days - 1)
        start_dt = datetime.combine(start_date, datetime.min.time())

        summary_stmt = select(
            func.count(UsageLog.id),
            func.coalesce(func.sum(UsageLog.prompt_tokens), 0),
            func.coalesce(func.sum(UsageLog.completion_tokens), 0),
            func.coalesce(func.sum(UsageLog.total_tokens), 0),
            func.coalesce(func.sum(UsageLog.cost), 0.0),
            func.coalesce(
                func.sum(
                    case(
                        (UsageLog.request_type == REQUEST_TYPE_EMBEDDING, UsageLog.total_tokens),
                        else_=0,
                    )
                ),
                0,
            ),
        ).where(UsageLog.created_at >= start_dt)
        (
            total_requests,
            prompt_tokens,
            completion_tokens,
            total_tokens,
            total_cost,
            embedding_tokens,
        ) = db.execute(summary_stmt).one()

        daily_stmt = (
            select(
                func.date(UsageLog.created_at).label("day"),
                func.coalesce(func.sum(UsageLog.total_tokens), 0).label("total_tokens"),
                func.coalesce(
                    func.sum(
                        case(
                            (UsageLog.request_type == REQUEST_TYPE_EMBEDDING, UsageLog.total_tokens),
                            else_=0,
                        )
                    ),
                    0,
                ).label("embedding_tokens"),
            )
            .where(UsageLog.created_at >= start_dt)
            .group_by(func.date(UsageLog.created_at))
            .order_by(func.date(UsageLog.created_at))
        )
        daily_rows = db.execute(daily_stmt).all()
        daily_lookup = {}
        for row in daily_rows:
            day_key = row.day.isoformat() if hasattr(row.day, "isoformat") else str(row.day)
            daily_lookup[day_key] = {
                "total_tokens": int(row.total_tokens or 0),
                "embedding_tokens": int(row.embedding_tokens or 0),
            }

        daily_total_tokens = []
        daily_embedding_tokens = []
        daily_chat_tokens = []
        for offset in range(window_days):
            day = start_date + timedelta(days=offset)
            key = day.isoformat()
            label = day.strftime("%a")
            day_values = daily_lookup.get(key, {"total_tokens": 0, "embedding_tokens": 0})
            total_value = int(day_values["total_tokens"])
            embedding_value = int(day_values["embedding_tokens"])
            chat_value = max(total_value - embedding_value, 0)
            daily_total_tokens.append({"name": label, "value": total_value})
            daily_embedding_tokens.append({"name": label, "value": embedding_value})
            daily_chat_tokens.append({"name": label, "value": chat_value})

        request_type_stmt = (
            select(
                UsageLog.request_type,
                func.count(UsageLog.id).label("requests"),
                func.coalesce(func.sum(UsageLog.total_tokens), 0).label("tokens"),
                func.coalesce(func.sum(UsageLog.cost), 0.0).label("cost"),
            )
            .where(UsageLog.created_at >= start_dt)
            .group_by(UsageLog.request_type)
            .order_by(func.coalesce(func.sum(UsageLog.total_tokens), 0).desc())
        )
        request_type_rows = db.execute(request_type_stmt).all()
        request_type_breakdown = [
            {
                "request_type": row.request_type,
                "requests": int(row.requests or 0),
                "tokens": int(row.tokens or 0),
                "cost": float(row.cost or 0.0),
            }
            for row in request_type_rows
        ]

        top_users_stmt = (
            select(
                UsageLog.user_id,
                func.count(UsageLog.id).label("requests"),
                func.coalesce(func.sum(UsageLog.total_tokens), 0).label("tokens"),
                func.coalesce(func.sum(UsageLog.cost), 0.0).label("cost"),
            )
            .where(UsageLog.created_at >= start_dt, UsageLog.user_id.is_not(None))
            .group_by(UsageLog.user_id)
            .order_by(func.coalesce(func.sum(UsageLog.total_tokens), 0).desc())
            .limit(10)
        )
        top_user_rows = db.execute(top_users_stmt).all()
        user_ids = [row.user_id for row in top_user_rows if row.user_id]
        user_name_map = {}
        if user_ids:
            users = db.execute(select(User.id, User.full_name, User.email).where(User.id.in_(user_ids))).all()
            user_name_map = {
                user.id: (user.full_name.strip() if user.full_name and user.full_name.strip() else user.email)
                for user in users
            }
        top_users = [
            {
                "user_id": row.user_id,
                "name": user_name_map.get(row.user_id, row.user_id),
                "requests": int(row.requests or 0),
                "tokens": int(row.tokens or 0),
                "cost": float(row.cost or 0.0),
            }
            for row in top_user_rows
        ]

        total_tokens_value = int(total_tokens or 0)
        embedding_tokens_value = int(embedding_tokens or 0)
        response = {
            "summary": {
                "total_requests": int(total_requests or 0),
                "prompt_tokens": int(prompt_tokens or 0),
                "completion_tokens": int(completion_tokens or 0),
                "total_tokens": total_tokens_value,
                "total_cost": float(total_cost or 0.0),
                "embedding_tokens": embedding_tokens_value,
                "chat_tokens": max(total_tokens_value - embedding_tokens_value, 0),
            },
            "charts": {
                "daily_total_tokens": daily_total_tokens,
                "daily_embedding_tokens": daily_embedding_tokens,
                "daily_chat_tokens": daily_chat_tokens,
            },
            "breakdown": {
                "request_types": request_type_breakdown,
                "top_users": top_users,
            },
        }
        logger.info(
            "llm_usage.analytics.built window_days=%s total_requests=%s total_tokens=%s",
            window_days,
            response["summary"]["total_requests"],
            response["summary"]["total_tokens"],
        )
        return response
    except AppException:
        raise
    except Exception as exc:
        logger.exception("llm_usage.analytics.error window_days=%s", window_days)
        raise AppException(
            "Failed to build usage analytics",
            500,
            "usage_analytics_build_failed",
        ) from exc


def build_admin_dashboard(window_days: int, db: Session) -> dict:
    logger.info("llm_usage.dashboard.build window_days=%s", window_days)
    try:
        today = datetime.utcnow().date()
        start_date = today - timedelta(days=window_days - 1)
        start_dt = datetime.combine(start_date, datetime.min.time())
        today_start = datetime.combine(today, datetime.min.time())
        last_24h_start = datetime.utcnow() - timedelta(hours=24)

        total_users = db.execute(select(func.count(User.id))).scalar_one()
        total_vectors = db.execute(
            select(func.coalesce(func.sum(Document.chunk_count), 0))
        ).scalar_one()
        total_tokens = db.execute(
            select(func.coalesce(func.sum(UsageLog.total_tokens), 0))
        ).scalar_one()
        api_calls_today = db.execute(
            select(func.count(UsageLog.id)).where(UsageLog.created_at >= today_start)
        ).scalar_one()

        api_daily_rows = db.execute(
            select(
                func.date(UsageLog.created_at).label("day"),
                func.count(UsageLog.id).label("requests"),
            )
            .where(UsageLog.created_at >= start_dt)
            .group_by(func.date(UsageLog.created_at))
            .order_by(func.date(UsageLog.created_at))
        ).all()
        api_daily_lookup = {}
        for row in api_daily_rows:
            day_key = row.day.isoformat() if hasattr(row.day, "isoformat") else str(row.day)
            api_daily_lookup[day_key] = int(row.requests or 0)

        token_daily_rows = db.execute(
            select(
                func.date(UsageLog.created_at).label("day"),
                func.coalesce(func.sum(UsageLog.total_tokens), 0).label("tokens"),
            )
            .where(UsageLog.created_at >= start_dt)
            .group_by(func.date(UsageLog.created_at))
            .order_by(func.date(UsageLog.created_at))
        ).all()
        token_daily_lookup = {}
        for row in token_daily_rows:
            day_key = row.day.isoformat() if hasattr(row.day, "isoformat") else str(row.day)
            token_daily_lookup[day_key] = int(row.tokens or 0)

        api_usage = []
        token_usage = []
        for offset in range(window_days):
            day = start_date + timedelta(days=offset)
            key = day.isoformat()
            label = day.strftime("%a")
            api_usage.append({"name": label, "value": int(api_daily_lookup.get(key, 0))})
            token_usage.append({"name": label, "value": int(token_daily_lookup.get(key, 0))})

        usage_rows = db.execute(
            select(
                UsageLog.id,
                UsageLog.created_at,
                UsageLog.request_type,
                UsageLog.total_tokens,
                User.full_name.label("user_full_name"),
                User.email.label("user_email"),
            )
            .select_from(UsageLog)
            .outerjoin(User, UsageLog.user_id == User.id)
            .where(
                UsageLog.created_at >= last_24h_start,
                UsageLog.request_type.in_([REQUEST_TYPE_EMBEDDING, REQUEST_TYPE_CHAT_ONLY]),
            )
            .order_by(UsageLog.created_at.desc(), UsageLog.id.desc())
            .limit(10)
        ).all()
        recent_activity = []
        for row in usage_rows:
            full_name = (row.user_full_name or "").strip()
            email = (row.user_email or "").strip()
            actor = full_name or email or "Unknown user"
            recent_activity.append(
                {
                    "id": f"usage-{row.id}",
                    "type": "usage",
                    "message": f"{actor} made {row.request_type} request ({int(row.total_tokens or 0)} tokens)",
                    "created_at": row.created_at.isoformat()
                    if row.created_at and hasattr(row.created_at, "isoformat")
                    else None,
                }
            )

        response = {
            "summary": {
                "total_users": int(total_users or 0),
                "total_tokens": int(total_tokens or 0),
                "total_vectors": int(total_vectors or 0),
                "api_calls_today": int(api_calls_today or 0),
            },
            "charts": {
                "api_usage": api_usage,
                "token_usage": token_usage,
            },
            "recent_activity": recent_activity,
        }
        logger.info(
            "llm_usage.dashboard.built window_days=%s total_users=%s total_tokens=%s recent_activity=%s",
            window_days,
            response["summary"]["total_users"],
            response["summary"]["total_tokens"],
            len(response["recent_activity"]),
        )
        return response
    except AppException:
        raise
    except Exception as exc:
        logger.exception("llm_usage.dashboard.error window_days=%s", window_days)
        raise AppException(
            "Failed to build dashboard usage",
            500,
            "usage_dashboard_build_failed",
        ) from exc


def build_usage_logs(
    db: Session,
    user: str | None,
    provider_name: str | None,
    model_name: str | None,
    request_type: str | None,
    limit: int,
    offset: int,
) -> tuple[list[dict], int]:
    logger.info(
        "llm_usage.logs.build user=%s provider_name=%s model_name=%s request_type=%s limit=%s offset=%s",
        user,
        provider_name,
        model_name,
        request_type,
        limit,
        offset,
    )
    try:
        base_stmt = (
            select(
                UsageLog.id,
                UsageLog.user_id,
                User.full_name.label("user_full_name"),
                User.email.label("user_email"),
                LLMProvider.name.label("provider_name"),
                LLMModel.name.label("model_name"),
                UsageLog.request_type,
                UsageLog.prompt_tokens,
                UsageLog.completion_tokens,
                UsageLog.total_tokens,
                UsageLog.cost,
                UsageLog.created_at,
            )
            .select_from(UsageLog)
            .outerjoin(User, UsageLog.user_id == User.id)
            .outerjoin(LLMProvider, UsageLog.provider_id == LLMProvider.id)
            .outerjoin(LLMModel, UsageLog.model_id == LLMModel.id)
        )
        total_stmt = (
            select(func.count(UsageLog.id))
            .select_from(UsageLog)
            .outerjoin(User, UsageLog.user_id == User.id)
            .outerjoin(LLMProvider, UsageLog.provider_id == LLMProvider.id)
            .outerjoin(LLMModel, UsageLog.model_id == LLMModel.id)
        )

        if user and user.strip():
            user_filter = f"%{user.strip().lower()}%"
            user_clause = (
                func.lower(func.coalesce(User.full_name, "")).like(user_filter)
                | func.lower(func.coalesce(User.email, "")).like(user_filter)
            )
            base_stmt = base_stmt.where(user_clause)
            total_stmt = total_stmt.where(user_clause)

        if provider_name and provider_name.strip():
            provider_filter = f"%{provider_name.strip().lower()}%"
            provider_clause = func.lower(func.coalesce(LLMProvider.name, "")).like(provider_filter)
            base_stmt = base_stmt.where(provider_clause)
            total_stmt = total_stmt.where(provider_clause)

        if model_name and model_name.strip():
            model_filter = f"%{model_name.strip().lower()}%"
            model_clause = func.lower(func.coalesce(LLMModel.name, "")).like(model_filter)
            base_stmt = base_stmt.where(model_clause)
            total_stmt = total_stmt.where(model_clause)

        if request_type and request_type.strip():
            request_type_filter = request_type.strip().lower()
            request_type_clause = func.lower(UsageLog.request_type) == request_type_filter
            base_stmt = base_stmt.where(request_type_clause)
            total_stmt = total_stmt.where(request_type_clause)

        rows = db.execute(
            base_stmt.order_by(UsageLog.created_at.desc(), UsageLog.id.desc()).limit(limit).offset(offset)
        ).all()
        total = int(db.execute(total_stmt).scalar_one() or 0)

        data = []
        for row in rows:
            full_name = (row.user_full_name or "").strip()
            email = (row.user_email or "").strip()
            user_name = full_name or email or (row.user_id or "Unknown")
            provider_label = (row.provider_name or "").strip() or "Unknown"
            model_label = (row.model_name or "").strip() or "Unknown"
            created_at_value = (
                row.created_at.isoformat()
                if row.created_at and hasattr(row.created_at, "isoformat")
                else None
            )
            data.append(
                {
                    "id": row.id,
                    "user_name": user_name,
                    "provider_name": provider_label,
                    "model_name": model_label,
                    "request_type": row.request_type,
                    "prompt_tokens": int(row.prompt_tokens or 0),
                    "completion_tokens": int(row.completion_tokens or 0),
                    "total_tokens": int(row.total_tokens or 0),
                    "cost": float(row.cost or 0.0),
                    "created_at": created_at_value,
                }
            )
        logger.info("llm_usage.logs.built count=%s total=%s", len(data), total)
        return data, total
    except AppException:
        raise
    except Exception as exc:
        logger.exception("llm_usage.logs.error")
        raise AppException(
            "Failed to build usage logs",
            500,
            "usage_logs_build_failed",
        ) from exc


def build_user_usage_summary(db: Session, user_id: str) -> dict:
    logger.info("llm_usage.user_summary.build user_id=%s", user_id)
    try:
        exists = db.execute(select(User.id).where(User.id == user_id)).scalar_one_or_none()
        if not exists:
            raise AppException("User not found", 404, "user_not_found")
        (
            api_calls,
            prompt_tokens,
            completion_tokens,
            total_tokens,
            total_cost,
        ) = db.execute(
            select(
                func.count(UsageLog.id),
                func.coalesce(func.sum(UsageLog.prompt_tokens), 0),
                func.coalesce(func.sum(UsageLog.completion_tokens), 0),
                func.coalesce(func.sum(UsageLog.total_tokens), 0),
                func.coalesce(func.sum(UsageLog.cost), 0.0),
            ).where(UsageLog.user_id == user_id)
        ).one()
        response = {
            "user_id": user_id,
            "api_calls": int(api_calls or 0),
            "prompt_tokens": int(prompt_tokens or 0),
            "completion_tokens": int(completion_tokens or 0),
            "total_tokens": int(total_tokens or 0),
            "total_cost": float(total_cost or 0.0),
        }
        logger.info(
            "llm_usage.user_summary.built user_id=%s api_calls=%s total_tokens=%s",
            user_id,
            response["api_calls"],
            response["total_tokens"],
        )
        return response
    except AppException:
        raise
    except Exception as exc:
        logger.exception("llm_usage.user_summary.error user_id=%s", user_id)
        raise AppException(
            "Failed to build user usage summary",
            500,
            "usage_user_summary_build_failed",
        ) from exc
