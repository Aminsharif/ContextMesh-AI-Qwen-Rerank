import asyncio
import json
import logging
from datetime import datetime, timezone
from typing import Any, AsyncIterator
from uuid import uuid4

from langchain_core.documents import Document
from langchain_core.messages import BaseMessage
from langchain_core.messages.base import message_to_dict
from langchain_core.messages.utils import convert_to_messages
from langgraph.types import Command
from sqlalchemy import asc, desc, select

from app.agent.graph import graph as graph_module
from app.core.config import get_settings
from app.core.database import SessionLocal
from app.core.exceptions import AppException
from app.models.thread import Thread
from app.services import runtime_state_store, thread_state_storage


logger = logging.getLogger(__name__)


def get_info_payload() -> dict[str, Any]:
    return {"name": "KnowledgeAI Graph API", "status": "ok"}


def _utc_now() -> str:
    return datetime.now(timezone.utc).isoformat()


def _utc_now_naive() -> datetime:
    return datetime.now(timezone.utc).replace(tzinfo=None)


def _read_thread_manifest(thread_id: str) -> dict[str, Any]:
    return thread_state_storage.load_manifest_by_thread_id(thread_id)


def _write_thread_manifest(thread_id: str, payload: dict[str, Any]) -> str:
    return thread_state_storage.save_manifest(thread_id=thread_id, payload=payload)


def _to_iso(value: Any) -> str:
    if isinstance(value, datetime):
        return value.replace(tzinfo=timezone.utc).isoformat()
    return str(value)


def _jsonable(value: Any) -> Any:
    if isinstance(value, BaseMessage):
        raw = message_to_dict(value)
        data = dict(raw.get("data", {}))
        data["type"] = raw.get("type")
        return data
    if isinstance(value, Document):
        return {
            "id": getattr(value, "id", None),
            "page_content": value.page_content,
            "metadata": _jsonable(value.metadata or {}),
        }
    if isinstance(value, dict):
        return {str(k): _jsonable(v) for k, v in value.items()}
    if isinstance(value, list):
        return [_jsonable(item) for item in value]
    if isinstance(value, tuple):
        return [_jsonable(item) for item in value]
    if isinstance(value, set):
        return [_jsonable(item) for item in value]
    if isinstance(value, datetime):
        return value.isoformat()
    if hasattr(value, "model_dump") and callable(getattr(value, "model_dump")):
        return _jsonable(value.model_dump())
    if hasattr(value, "dict") and callable(getattr(value, "dict")):
        return _jsonable(value.dict())
    if isinstance(value, bytes):
        return value.decode("utf-8", errors="replace")
    try:
        json.dumps(value)
        return value
    except Exception:
        return str(value)


def _db_json(value: Any) -> Any:
    return json.loads(json.dumps(_jsonable(value), ensure_ascii=False, default=str))


def _normalize_values(values: dict[str, Any] | None) -> dict[str, Any] | None:
    if values is None:
        return None
    payload = dict(values)
    messages = payload.get("messages")
    if isinstance(messages, list):
        payload["messages"] = convert_to_messages(messages)
    return payload


def _merge_message(values: dict[str, Any], message_data: dict[str, Any]) -> None:
    messages = values.get("messages")
    if not isinstance(messages, list):
        messages = []
    message_id = message_data.get("id")
    if message_id:
        index = next(
            (idx for idx, item in enumerate(messages) if isinstance(item, dict) and item.get("id") == message_id),
            -1,
        )
        if index >= 0:
            messages[index] = message_data
        else:
            messages.append(message_data)
    else:
        messages.append(message_data)
    values["messages"] = messages


def _build_runnable_config(
    thread_id: str,
    payload: dict[str, Any],
) -> dict[str, Any]:
    raw_config = payload.get("config")
    config = dict(raw_config) if isinstance(raw_config, dict) else {}
    configurable = dict(config.get("configurable") or {})
    configurable["thread_id"] = thread_id
    checkpoint = payload.get("checkpoint")
    checkpoint_id = payload.get("checkpoint_id")
    if isinstance(checkpoint, dict):
        cp_id = checkpoint.get("checkpoint_id")
        if cp_id:
            configurable["checkpoint_id"] = cp_id
    elif checkpoint_id:
        configurable["checkpoint_id"] = checkpoint_id
    config["configurable"] = configurable
    return config


def _serialize_checkpoint(config_obj: dict[str, Any] | None) -> dict[str, Any] | None:
    if not isinstance(config_obj, dict):
        return None
    configurable = config_obj.get("configurable")
    if not isinstance(configurable, dict):
        return None
    checkpoint_id = configurable.get("checkpoint_id")
    if not checkpoint_id:
        return None
    return {
        "thread_id": configurable.get("thread_id"),
        "checkpoint_ns": configurable.get("checkpoint_ns") or "",
        "checkpoint_id": checkpoint_id,
        "checkpoint_map": configurable.get("checkpoint_map"),
    }


def _serialize_interrupt(interrupt: Any) -> dict[str, Any]:
    if isinstance(interrupt, dict):
        return {
            "value": _jsonable(interrupt.get("value")),
            "when": interrupt.get("when") or "during",
            "resumable": interrupt.get("resumable"),
            "ns": interrupt.get("ns"),
        }
    return {
        "value": _jsonable(getattr(interrupt, "value", None)),
        "when": getattr(interrupt, "when", "during"),
        "resumable": getattr(interrupt, "resumable", None),
        "ns": getattr(interrupt, "ns", None),
    }


def _serialize_task(task: Any) -> dict[str, Any]:
    error = getattr(task, "error", None)
    if isinstance(error, Exception):
        error = {"error": error.__class__.__name__, "message": str(error)}
    if isinstance(error, (dict, list)):
        error = json.dumps(_jsonable(error))
    interrupts = getattr(task, "interrupts", None) or []
    return {
        "id": str(getattr(task, "id", uuid4())),
        "name": getattr(task, "name", "task"),
        "result": _jsonable(getattr(task, "result", None)),
        "error": error,
        "interrupts": [_serialize_interrupt(item) for item in interrupts],
        "checkpoint": None,
        "state": None,
    }


def _serialize_snapshot(snapshot: Any) -> dict[str, Any]:
    checkpoint = _serialize_checkpoint(getattr(snapshot, "config", None))
    parent_checkpoint = _serialize_checkpoint(getattr(snapshot, "parent_config", None))
    return {
        "values": _jsonable(getattr(snapshot, "values", {}) or {}),
        "next": list(getattr(snapshot, "next", []) or []),
        "checkpoint": checkpoint
        or {
            "thread_id": None,
            "checkpoint_ns": "",
            "checkpoint_id": None,
            "checkpoint_map": None,
        },
        "metadata": _jsonable(getattr(snapshot, "metadata", None)),
        "created_at": _jsonable(getattr(snapshot, "created_at", None)),
        "parent_checkpoint": parent_checkpoint,
        "tasks": [_serialize_task(task) for task in (getattr(snapshot, "tasks", []) or [])],
    }


def _thread_owner_matches(thread: Thread, user_id: Any) -> bool:
    if user_id is None:
        return False
    metadata = thread.metadata_json if isinstance(thread.metadata_json, dict) else {}
    thread_user_id = metadata.get("user_id")
    return thread.owner_id == user_id or thread_user_id == user_id


def _ensure_thread(thread_id: str) -> Thread:
    with SessionLocal() as db:
        thread = db.execute(select(Thread).where(Thread.thread_id == thread_id)).scalar_one_or_none()
    if thread is None:
        raise AppException("Thread not found", 404, "thread_not_found")
    return thread


def _thread_tenant_id(thread: Thread) -> Any:
    metadata = thread.metadata_json if isinstance(thread.metadata_json, dict) else {}
    return metadata.get("tenant_id")


def _ensure_thread_owned(thread_id: str, user: Any, action: str) -> Thread:
    thread = _ensure_thread(thread_id)
    user_id = getattr(user, "id", None)
    if _thread_owner_matches(thread, user_id):
        return thread
    tenant_id = _thread_tenant_id(thread) or getattr(user, "tenant_id", None)
    logger.warning(
        "threads.access_denied action=%s thread_id=%s user_id=%s tenant_id=%s owner_id=%s",
        action,
        thread_id,
        user_id,
        tenant_id,
        thread.owner_id,
    )
    raise AppException("Forbidden", 403, "forbidden")


def ensure_thread_exists(thread_id: str) -> None:
    _ensure_thread(thread_id)


def _metadata_matches(
    thread: Thread,
    metadata_filter: dict[str, Any] | None,
) -> bool:
    if not isinstance(metadata_filter, dict):
        return True
    metadata = thread.metadata_json
    thread_metadata = metadata if isinstance(metadata, dict) else {}
    for key, value in metadata_filter.items():
        if key == "user_id":
            owner_id = thread.owner_id
            if thread_metadata.get("user_id") == value or owner_id == value:
                continue
            return False
        if thread_metadata.get(key) != value:
            return False
    return True


async def _load_state_values(thread_id: str, user: Any) -> dict[str, Any]:
    thread = _ensure_thread_owned(thread_id, user, action="load_state")
    config = {"configurable": {"thread_id": thread_id}}
    try:
        snapshot = await graph_module.graph.aget_state(config)
    except Exception:
        manifest = (
            thread_state_storage.load_manifest_by_uri(thread.state_manifest_uri)
            if isinstance(getattr(thread, "state_manifest_uri", None), str) and thread.state_manifest_uri
            else _read_thread_manifest(thread_id)
        )
        latest_values = manifest.get("latest_values")
        return _jsonable(latest_values if isinstance(latest_values, dict) else {})
    values = getattr(snapshot, "values", None) or {}
    if values:
        return _jsonable(values)
    manifest = (
        thread_state_storage.load_manifest_by_uri(thread.state_manifest_uri)
        if isinstance(getattr(thread, "state_manifest_uri", None), str) and thread.state_manifest_uri
        else _read_thread_manifest(thread_id)
    )
    latest_values = manifest.get("latest_values")
    return _jsonable(latest_values if isinstance(latest_values, dict) else {})


async def _thread_payload(thread_id: str, user: Any) -> dict[str, Any]:
    thread = _ensure_thread_owned(thread_id, user, action="read_thread")
    values = await _load_state_values(thread_id, user)
    return {
        "thread_id": thread_id,
        "created_at": _to_iso(thread.created_at),
        "updated_at": _to_iso(thread.updated_at),
        "metadata": thread.metadata_json if isinstance(thread.metadata_json, dict) else {},
        "status": thread.status or "idle",
        "values": values,
        "interrupts": {},
    }


async def _thread_summary_payload(thread: Thread, user: Any, include_values: bool = False) -> dict[str, Any]:
    values: dict[str, Any] = {}
    if include_values:
        values = await _load_state_values(thread.thread_id, user)
    return {
        "thread_id": thread.thread_id,
        "created_at": _to_iso(thread.created_at),
        "updated_at": _to_iso(thread.updated_at),
        "metadata": thread.metadata_json if isinstance(thread.metadata_json, dict) else {},
        "status": thread.status or "idle",
        "values": values,
        "interrupts": {},
    }


async def create_thread(payload: dict[str, Any], user: Any) -> dict[str, Any]:
    requested_thread_id = payload.get("thread_id")
    thread_id = str(requested_thread_id) if requested_thread_id else str(uuid4())
    if_exists = str(payload.get("if_exists") or "raise").lower()
    metadata = payload.get("metadata")
    metadata_payload = dict(metadata) if isinstance(metadata, dict) else {}
    user_id = getattr(user, "id", None)
    if user_id is not None and "user_id" not in metadata_payload:
        metadata_payload["user_id"] = user_id
    now = _utc_now_naive()
    with SessionLocal() as db:
        existing = db.execute(select(Thread).where(Thread.thread_id == thread_id)).scalar_one_or_none()
        if existing is not None:
            if not _thread_owner_matches(existing, user_id):
                logger.warning(
                    "threads.access_denied action=create_thread_if_exists thread_id=%s user_id=%s tenant_id=%s owner_id=%s",
                    thread_id,
                    user_id,
                    _thread_tenant_id(existing) or metadata_payload.get("tenant_id"),
                    existing.owner_id,
                )
                raise AppException("Forbidden", 403, "forbidden")
            if if_exists == "do_nothing":
                return await _thread_payload(thread_id, user)
            raise AppException("Thread already exists", 409, "thread_exists")
        thread = Thread(
            thread_id=thread_id,
            owner_id=str(user_id) if user_id is not None else None,
            metadata_json=metadata_payload,
            status="idle",
            latest_run_id=None,
            latest_checkpoint_id=None,
            state_manifest_uri=None,
            state_updated_at=None,
            created_at=now,
            updated_at=now,
        )
        db.add(thread)
        db.commit()
    return await _thread_payload(thread_id, user)


async def get_thread(thread_id: str, user: Any) -> dict[str, Any]:
    return await _thread_payload(thread_id, user)


async def update_thread(thread_id: str, payload: dict[str, Any], user: Any) -> dict[str, Any]:
    _ensure_thread_owned(thread_id, user, action="update_thread")
    with SessionLocal() as db:
        thread = db.execute(select(Thread).where(Thread.thread_id == thread_id)).scalar_one_or_none()
        if thread is None:
            raise AppException("Thread not found", 404, "thread_not_found")
        metadata = payload.get("metadata")
        if isinstance(metadata, dict):
            thread.metadata_json = metadata
        thread.updated_at = _utc_now_naive()
        db.add(thread)
        db.commit()
    return await _thread_payload(thread_id, user)


def delete_thread(thread_id: str, user: Any) -> None:
    _ensure_thread_owned(thread_id, user, action="delete_thread")
    with SessionLocal() as db:
        thread = db.execute(select(Thread).where(Thread.thread_id == thread_id)).scalar_one_or_none()
        if thread is None:
            raise AppException("Thread not found", 404, "thread_not_found")
        # R12: delete dependent manifests before the thread to avoid FK violation
        thread_state_storage.delete_manifest(thread_id=thread_id, db=db)
        db.delete(thread)
        db.commit()
    runtime_state_store.clear_thread_runs(thread_id)


async def search_threads(payload: dict[str, Any], user: Any) -> list[dict[str, Any]]:
    metadata_filter = payload.get("metadata")
    status_filter = payload.get("status")
    sort_by = payload.get("sort_by") or "updated_at"
    sort_order = str(payload.get("sort_order") or "desc").lower()
    limit = int(payload.get("limit") or 10)
    offset = int(payload.get("offset") or 0)
    include_values = bool(payload.get("include_values", False))
    request_user_id = getattr(user, "id", None)
    if request_user_id is None:
        return []
    sort_column = Thread.updated_at if str(sort_by) == "updated_at" else (
        Thread.created_at if str(sort_by) == "created_at" else Thread.thread_id
    )
    sort_expr = asc(sort_column) if sort_order == "asc" else desc(sort_column)
    query = select(Thread).where(Thread.owner_id == str(request_user_id))
    if isinstance(status_filter, str) and status_filter:
        query = query.where(Thread.status == status_filter)
    if isinstance(metadata_filter, dict):
        for key, value in metadata_filter.items():
            if key == "user_id":
                continue
            if value is None:
                continue
            query = query.where(Thread.metadata_json[key].as_string() == str(value))
    query = query.order_by(sort_expr, desc(Thread.thread_id)).offset(max(0, offset)).limit(max(1, min(limit, 200)))
    items: list[dict[str, Any]] = []
    with SessionLocal() as db:
        threads = list(db.execute(query).scalars().all())
        
        # Backfill titles for threads that don't have one in metadata
        updated_threads = False
        for thread in threads:
            metadata = dict(thread.metadata_json) if isinstance(thread.metadata_json, dict) else {}
            if "title" not in metadata:
                try:
                    # Try to find the first human message to use as title
                    manifest = (
                        thread_state_storage.load_manifest_by_uri(thread.state_manifest_uri, db=db)
                        if thread.state_manifest_uri
                        else thread_state_storage.load_manifest_by_thread_id(thread.thread_id, db=db)
                    )
                    latest_values = manifest.get("latest_values")
                    if isinstance(latest_values, dict) and "messages" in latest_values:
                        messages = latest_values["messages"]
                        if isinstance(messages, list) and messages:
                            # Look for first human message
                            human_msg = next((m for m in messages if isinstance(m, dict) and m.get("type") == "human"), None)
                            if not human_msg and messages:
                                human_msg = messages[0] # Fallback to first message if no human one found
                            
                            if isinstance(human_msg, dict):
                                content = human_msg.get("content")
                                if isinstance(content, list):
                                    content = " ".join([c.get("text", "") for c in content if isinstance(c, dict) and c.get("type") == "text"])
                                
                                if content and isinstance(content, str):
                                    metadata["title"] = content[:100]
                                    thread.metadata_json = metadata
                                    db.add(thread)
                                    updated_threads = True
                except Exception:
                    logger.warning("threads.backfill_title_failed thread_id=%s", thread.thread_id, exc_info=True)
            
            items.append(await _thread_summary_payload(thread, user, include_values=include_values))
            
        if updated_threads:
            db.commit()
            
    return items


async def thread_history(thread_id: str, payload: dict[str, Any], user: Any) -> list[dict[str, Any]]:
    _ensure_thread_owned(thread_id, user, action="thread_history")
    limit = int(payload.get("limit") or 10)
    checkpoint = payload.get("checkpoint")
    metadata = payload.get("metadata")
    before = payload.get("before")
    config = {"configurable": {"thread_id": thread_id}}
    if isinstance(before, dict):
        configurable = before.get("configurable")
        if isinstance(configurable, dict) and configurable.get("checkpoint_id"):
            config["configurable"]["checkpoint_id"] = configurable["checkpoint_id"]
    if isinstance(checkpoint, dict) and checkpoint.get("checkpoint_id"):
        config["configurable"]["checkpoint_id"] = checkpoint["checkpoint_id"]
    items: list[dict[str, Any]] = []
    try:
        async for snapshot in graph_module.graph.aget_state_history(config, limit=limit):
            serialized = _serialize_snapshot(snapshot)
            if isinstance(metadata, dict):
                state_metadata = serialized.get("metadata")
                if not isinstance(state_metadata, dict):
                    continue
                matched = all(state_metadata.get(k) == v for k, v in metadata.items())
                if not matched:
                    continue
            items.append(serialized)
    except Exception:
        thread = _ensure_thread(thread_id)
        manifest = (
            thread_state_storage.load_manifest_by_uri(thread.state_manifest_uri)
            if isinstance(getattr(thread, "state_manifest_uri", None), str) and thread.state_manifest_uri
            else _read_thread_manifest(thread_id)
        )
        fallback = manifest.get("history")
        if not isinstance(fallback, list):
            fallback = []
        for entry in fallback[:limit]:
            if isinstance(metadata, dict):
                state_metadata = entry.get("metadata")
                if not isinstance(state_metadata, dict):
                    continue
                matched = all(state_metadata.get(k) == v for k, v in metadata.items())
                if not matched:
                    continue
            items.append(entry)
    return items


def _as_command(command_payload: Any) -> Command | None:
    if not isinstance(command_payload, dict):
        return None
    kwargs: dict[str, Any] = {}
    if "update" in command_payload:
        kwargs["update"] = command_payload.get("update")
    if "resume" in command_payload:
        kwargs["resume"] = command_payload.get("resume")
    if "goto" in command_payload:
        kwargs["goto"] = command_payload.get("goto")
    if not kwargs:
        return None
    return Command(**kwargs)


def _sse(event: str, data: Any) -> bytes:
    body = json.dumps(_jsonable(data), ensure_ascii=False, default=str)
    return f"event: {event}\ndata: {body}\n\n".encode("utf-8")


def _resolve_stream_modes(payload: dict[str, Any]) -> list[str]:
    stream_mode = payload.get("stream_mode")
    if isinstance(stream_mode, str):
        return [stream_mode]
    if isinstance(stream_mode, list):
        return [str(item) for item in stream_mode if isinstance(item, str)]
    return ["messages", "updates", "custom", "values"]


async def _stream_run(
    thread_id: str,
    payload: dict[str, Any],
    user: Any,
) -> AsyncIterator[bytes]:
    thread = _ensure_thread_owned(thread_id, user, action="stream_run")
    persist_state = bool(getattr(get_settings(), "THREAD_PERSIST_GRAPH_STATE", False))
    run_id = str(uuid4())
    cancel_event = asyncio.Event()
    manifest_payload = (
        thread_state_storage.load_manifest_by_uri(thread.state_manifest_uri)
        if isinstance(getattr(thread, "state_manifest_uri", None), str) and thread.state_manifest_uri
        else _read_thread_manifest(thread_id)
    )
    manifest_values = manifest_payload.get("latest_values")
    manifest_history = manifest_payload.get("history")
    initial_values = dict(manifest_values or {}) if isinstance(manifest_values, dict) else {}
    initial_history = list(manifest_history or []) if isinstance(manifest_history, list) else []
    runtime_state_store.register_local_cancel_event(run_id, cancel_event)
    runtime_state_store.register_run(thread_id=thread_id, run_id=run_id, status="running")
    with SessionLocal() as db:
        db_thread = db.execute(select(Thread).where(Thread.thread_id == thread_id)).scalar_one_or_none()
        if db_thread is None:
            raise AppException("Thread not found", 404, "thread_not_found")
        db_thread.status = "busy"
        db_thread.updated_at = _utc_now_naive()
        db.add(db_thread)
        db.commit()
    config = _build_runnable_config(thread_id, payload)
    stream_modes = _resolve_stream_modes(payload)
    input_values = _normalize_values(payload.get("input"))
    command = _as_command(payload.get("command"))
    run_input: Any = input_values
    if command is not None:
        run_input = command
    if run_input is None and command is None:
        run_input = {}
    latest_values: dict[str, Any] | None = None
    latest_history: list[dict[str, Any]] = initial_history
    live_values: dict[str, Any] = initial_values
    yield _sse("metadata", {"run_id": run_id, "thread_id": thread_id})
    was_cancelled = False
    try:
        async for item in graph_module.graph.astream(
            run_input,
            config=config,
            stream_mode=stream_modes,
        ):
            if cancel_event.is_set() or runtime_state_store.is_run_cancel_requested(run_id):
                was_cancelled = True
                runtime_state_store.mark_run_status(run_id, "cancelled")
                with SessionLocal() as db:
                    db_thread = db.execute(select(Thread).where(Thread.thread_id == thread_id)).scalar_one_or_none()
                    if db_thread is not None:
                        db_thread.status = "interrupted"
                        db_thread.updated_at = _utc_now_naive()
                        db.add(db_thread)
                        db.commit()
                break
            event_name = "values"
            event_data = item
            if (
                isinstance(item, tuple)
                and len(item) == 2
                and isinstance(item[0], str)
            ):
                event_name = item[0]
                event_data = item[1]
            if event_name == "messages":
                if isinstance(event_data, tuple) and len(event_data) == 2:
                    message, message_meta = event_data
                    serialized_message = _jsonable(message)
                    event_data = [serialized_message, _jsonable(message_meta)]
                    if isinstance(serialized_message, dict):
                        _merge_message(live_values, serialized_message)
                else:
                    event_data = [_jsonable(event_data), {}]
            elif event_name == "values":
                event_data = _jsonable(event_data)
                if isinstance(event_data, dict):
                    live_values = event_data
                    latest_values = event_data
            else:
                event_data = _jsonable(event_data)
            yield _sse(event_name, event_data)
        with SessionLocal() as db:
            db_thread = db.execute(select(Thread).where(Thread.thread_id == thread_id)).scalar_one_or_none()
            if db_thread is not None and db_thread.status == "busy":
                db_thread.status = "idle"
                db_thread.updated_at = _utc_now_naive()
                db.add(db_thread)
                db.commit()
        final_values = latest_values if isinstance(latest_values, dict) else live_values
        checkpoint_id = str(uuid4())
        history_entry = {
            "values": _db_json(final_values),
            "next": [],
            "checkpoint": {
                "thread_id": thread_id,
                "checkpoint_ns": "",
                "checkpoint_id": checkpoint_id,
                "checkpoint_map": None,
            },
            "metadata": {"run_id": run_id, "thread_id": thread_id},
            "created_at": _utc_now(),
            "parent_checkpoint": None,
            "tasks": [],
        }
        latest_history.insert(0, history_entry)
        latest_history = latest_history[:1000]
        state_manifest_uri: str | None = None
        if persist_state:
            state_manifest_uri = _write_thread_manifest(
                thread_id,
                {
                    "thread_id": thread_id,
                    "latest_run_id": run_id,
                    "latest_checkpoint_id": checkpoint_id,
                    "latest_values": _db_json(final_values),
                    "history": _db_json(latest_history),
                    "updated_at": _utc_now(),
                },
            )
        with SessionLocal() as db:
            db_thread = db.execute(select(Thread).where(Thread.thread_id == thread_id)).scalar_one_or_none()
            if db_thread is not None:
                if db_thread.status == "busy":
                    db_thread.status = "idle"
                db_thread.latest_run_id = run_id
                db_thread.latest_checkpoint_id = checkpoint_id
                db_thread.state_manifest_uri = state_manifest_uri
                db_thread.state_updated_at = _utc_now_naive()
                db_thread.updated_at = _utc_now_naive()
                db.add(db_thread)
                db.commit()
        runtime_state_store.mark_run_status(run_id, "cancelled" if was_cancelled else "completed")
    except Exception as exc:
        logger.exception("runs.stream.error thread_id=%s run_id=%s", thread_id, run_id)
        with SessionLocal() as db:
            db_thread = db.execute(select(Thread).where(Thread.thread_id == thread_id)).scalar_one_or_none()
            if db_thread is not None:
                db_thread.status = "error"
                db_thread.updated_at = _utc_now_naive()
                db.add(db_thread)
                db.commit()
        runtime_state_store.mark_run_status(run_id, "error")
        yield _sse(
            "error",
            {
                "error": exc.__class__.__name__,
                "message": str(exc),
                "run_id": run_id,
                "thread_id": thread_id,
            },
        )
    finally:
        runtime_state_store.unregister_local_cancel_event(run_id)


def stream_run_events(thread_id: str, payload: dict[str, Any], user: Any) -> AsyncIterator[bytes]:
    _ensure_thread_owned(thread_id, user, action="stream_run")
    return _stream_run(thread_id, payload, user)


def cancel_run(thread_id: str, run_id: str, user: Any) -> None:
    _ensure_thread_owned(thread_id, user, action="cancel_run")
    cancelled = runtime_state_store.request_run_cancel(thread_id=thread_id, run_id=run_id)
    if cancelled:
        with SessionLocal() as db:
            db_thread = db.execute(select(Thread).where(Thread.thread_id == thread_id)).scalar_one_or_none()
            if db_thread is not None:
                db_thread.status = "interrupted"
                db_thread.updated_at = _utc_now_naive()
                db.add(db_thread)
                db.commit()


def run_manifest_retention(user: Any) -> dict[str, Any]:
    user_id = getattr(user, "id", None)
    return thread_state_storage.run_retention_cleanup(owner_id=str(user_id) if user_id else None)
