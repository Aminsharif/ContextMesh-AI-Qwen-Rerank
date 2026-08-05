"""RQ failure callback that lands poison messages in `dead_letter_jobs`.

A job reaches this callback only after the worker function has exhausted
its in-process retry budget (`INDEX_MAX_RETRIES`) and re-raised. Without
a DLQ the job would simply roll off RQ's `failed` registry once
`failure_ttl` elapses and ops would never see it. This module preserves
the failure record durably and emits a structured log so an external
alerter (Datadog monitor, log-forwarded webhook) can fan it out.

Design notes:
- The callback runs in the worker process, on a fresh RQ-managed
  connection. It MUST NOT raise — RQ does not retry the on_failure
  callback, and a raise here would just spam worker logs.
- Args/kwargs are stored as-is (subject to JSON serialisability). For
  the two known producers — process_document_indexing(document_id,
  job_id) and process_url_indexing(document_id, job_id, config,
  force_update) — we extract document_id / indexing_job_id into their
  own columns so ops queries don't have to JSON-probe.
"""

from __future__ import annotations

import json
import logging
import traceback as tb_module
from typing import Any

from app.core.database import SessionLocal
from app.models.dead_letter_job import DeadLetterJob
from app.models.indexing_job import IndexingJob


logger = logging.getLogger(__name__)


_INDEXING_FN_NAMES = {
    "app.worker.indexing.process_document_indexing",
    "app.worker.indexing.process_url_indexing",
}


def _safe_jsonable(value: Any) -> Any:
    try:
        json.dumps(value, default=str)
        return value
    except Exception:
        return str(value)


def _extract_indexing_job_ids(fn_name: str, args: tuple) -> tuple[str | None, str | None]:
    if fn_name not in _INDEXING_FN_NAMES:
        return None, None
    document_id = str(args[0]) if len(args) >= 1 and args[0] else None
    indexing_job_id = str(args[1]) if len(args) >= 2 and args[1] else None
    return document_id, indexing_job_id


def _resolve_tenant_id(indexing_job_id: str | None) -> str | None:
    if not indexing_job_id:
        return None
    try:
        with SessionLocal() as db:
            row = db.query(IndexingJob).filter(IndexingJob.id == indexing_job_id).first()
            return str(row.tenant_id) if row and row.tenant_id else None
    except Exception:
        # Failure-path only. Don't let a DB lookup taint the DLQ write.
        logger.debug("dlq.tenant_lookup_failed", exc_info=True)
        return None


def record_dead_letter(job, connection, exc_type, exc_value, traceback) -> None:
    """RQ-compatible failure callback.

    Signature is fixed by RQ: `(job, connection, exc_type, exc_value,
    traceback)`. We accept and ignore `connection` — the DLQ write goes
    through the app's SessionLocal, not the RQ Redis connection.
    """
    try:
        fn_name = str(getattr(job, "func_name", "") or "")
        args = tuple(getattr(job, "args", ()) or ())
        kwargs = dict(getattr(job, "kwargs", {}) or {})
        rq_job_id = str(getattr(job, "id", "") or "")
        queue_name = str(getattr(job, "origin", "") or "")

        document_id, indexing_job_id = _extract_indexing_job_ids(fn_name, args)
        tenant_id = _resolve_tenant_id(indexing_job_id)

        traceback_text = "".join(
            tb_module.format_exception(exc_type, exc_value, traceback)
        )

        with SessionLocal() as db:
            row = DeadLetterJob(
                rq_job_id=rq_job_id,
                fn_name=fn_name,
                queue_name=queue_name or None,
                document_id=document_id,
                indexing_job_id=indexing_job_id,
                tenant_id=tenant_id,
                args_json=[_safe_jsonable(a) for a in args],
                kwargs_json={k: _safe_jsonable(v) for k, v in kwargs.items()},
                error_class=getattr(exc_type, "__name__", "Exception") if exc_type else None,
                error_message=str(exc_value) if exc_value is not None else None,
                traceback_text=traceback_text,
                # RQ exposes `failure_count` on the job object (>=1.9). The
                # in-worker retry loop in process_document_indexing also
                # increments IndexingJob.attempts, so a query against
                # dead_letter_jobs.attempts gives the RQ-level retry count;
                # for the per-stage attempts query the indexing_jobs table.
                attempts=int(getattr(job, "failure_count", 0) or 0),
            )
            db.add(row)
            db.commit()

        logger.warning(
            "dead_letter.recorded fn=%s rq_job_id=%s document_id=%s indexing_job_id=%s tenant_id=%s error=%s",
            fn_name,
            rq_job_id,
            document_id,
            indexing_job_id,
            tenant_id,
            getattr(exc_type, "__name__", "Exception"),
        )
    except Exception:
        # Last-ditch logging — the DLQ row failed to land. We still want
        # the failure visible in worker logs so ops sees something.
        logger.exception("dead_letter.record_failed rq_job_id=%s", getattr(job, "id", ""))
