"""LangGraph-compatible HTTP surface.

Each endpoint typed by a Pydantic schema in `app/schemas/langgraph.py`
so bad inputs fail at parse time with a 422 (instead of deep inside
`langgraph_service` with a 500). The schemas use `extra="allow"` —
known fields are validated, unknown fields pass through. See the
docstring in `app/schemas/langgraph.py` for the rationale.
"""

from typing import Any

from fastapi import APIRouter, Depends, Query, Response
from fastapi.responses import JSONResponse, StreamingResponse

from app.core.dependencies import get_current_user
from app.schemas.langgraph import (
    CreateThreadRequest,
    SearchThreadsRequest,
    StreamRunRequest,
    ThreadHistoryRequest,
    UpdateThreadRequest,
)
from app.services import langgraph_service


router = APIRouter()


@router.get("/info", summary="LangGraph SDK introspection payload")
async def info() -> dict[str, Any]:
    return langgraph_service.get_info_payload()


@router.post(
    "/threads",
    summary="Create (or upsert) a chat thread for the current user",
    description=(
        "If `if_exists='do_nothing'` the call is idempotent on `thread_id`. "
        "Threads are owner-scoped — the authenticated user becomes the sole "
        "principal allowed to read/run/delete this thread."
    ),
)
async def create_thread(
    user: Any = Depends(get_current_user),
    payload: CreateThreadRequest | None = None,
) -> dict[str, Any]:
    payload_data = payload.model_dump(exclude_unset=True) if payload else {}
    return await langgraph_service.create_thread(
        payload_data, user
    )


@router.get(
    "/threads/{thread_id}",
    summary="Fetch a thread (owner-only)",
)
async def get_thread(
    thread_id: str,
    user: Any = Depends(get_current_user),
) -> dict[str, Any]:
    return await langgraph_service.get_thread(thread_id, user)


@router.patch(
    "/threads/{thread_id}",
    summary="Update thread metadata (owner-only)",
)
async def update_thread(
    thread_id: str,
    payload: UpdateThreadRequest,
    user: Any = Depends(get_current_user),
) -> dict[str, Any]:
    return await langgraph_service.update_thread(
        thread_id, payload.model_dump(exclude_unset=True), user
    )


@router.delete(
    "/threads/{thread_id}",
    status_code=204,
    summary="Delete a thread + its checkpoint state (owner-only)",
)
async def delete_thread(
    thread_id: str,
    user: Any = Depends(get_current_user),
) -> Response:
    langgraph_service.delete_thread(thread_id, user)
    return Response(status_code=204)


@router.post(
    "/threads/search",
    summary="Paginated thread search scoped to the authenticated user",
)
async def search_threads(
    user: Any = Depends(get_current_user),
    payload: SearchThreadsRequest | None = None,
) -> list[dict[str, Any]]:
    payload_data = payload.model_dump(exclude_unset=True) if payload else {}
    return await langgraph_service.search_threads(
        payload_data, user
    )


@router.post(
    "/threads/{thread_id}/history",
    summary="Return checkpoint history for a thread",
)
async def thread_history(
    thread_id: str,
    user: Any = Depends(get_current_user),
    payload: ThreadHistoryRequest | None = None,
) -> list[dict[str, Any]]:
    payload_data = payload.model_dump(exclude_unset=True) if payload else {}
    return await langgraph_service.thread_history(
        thread_id, payload_data, user
    )


@router.post(
    "/threads/{thread_id}/runs/stream",
    summary="Stream a run as SSE events",
    description=(
        "Returns `text/event-stream` with `Cache-Control: no-cache`. The client "
        "should reconnect via standard SSE retry semantics. Cancellation is via "
        "POST /threads/{thread_id}/runs/{run_id}/cancel."
    ),
)
async def stream_run(
    thread_id: str,
    user: Any = Depends(get_current_user),
    payload: StreamRunRequest | None = None,
) -> StreamingResponse:
    payload_data = payload.model_dump(exclude_unset=True) if payload else {}
    return StreamingResponse(
        langgraph_service.stream_run_events(
            thread_id, payload_data, user
        ),
        media_type="text/event-stream",
        headers={
            "Cache-Control": "no-cache",
            "Connection": "keep-alive",
            "X-Accel-Buffering": "no",
        },
    )


@router.post(
    "/threads/{thread_id}/runs/{run_id}/cancel",
    summary="Cancel a streaming run (owner-only)",
)
async def cancel_run(
    thread_id: str,
    run_id: str,
    wait: int = Query(0),
    action: str = Query("interrupt"),
    user: Any = Depends(get_current_user),
) -> JSONResponse:
    _ = wait
    _ = action
    langgraph_service.cancel_run(thread_id, run_id, user)
    return JSONResponse(content={})


@router.post("/threads/manifests/retention/run")
async def run_thread_manifest_retention(
    user: Any = Depends(get_current_user),
) -> dict[str, Any]:
    return langgraph_service.run_manifest_retention(user)
