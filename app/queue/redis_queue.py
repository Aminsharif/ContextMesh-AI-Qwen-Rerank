import logging

from uuid import uuid4
from redis import Redis

from app.core.config import get_settings
from app.core.exceptions import AppException


logger = logging.getLogger(__name__)
settings = get_settings()


def get_redis_connection() -> Redis:
    if not settings.REDIS_URI:
        raise AppException("Redis is not configured", 500, "redis_not_configured")
    return Redis.from_url(settings.REDIS_URI)


def get_queue(name: str = "document-indexing"):
    connection = get_redis_connection()
    from rq import Queue

    return Queue(name=name, connection=connection)


def _has_active_worker(connection: Redis) -> bool:
    for _ in connection.scan_iter(match="rq:worker:*", count=10):
        return True
    return False


def _require_durable_queue() -> None:
    if bool(getattr(settings, "INDEXING_QUEUE_ENFORCE_DURABLE", True)) and not settings.REDIS_URI:
        raise AppException("Durable indexing queue requires REDIS_URI", 500, "durable_queue_not_configured")


def _queue_name_for_document(priority: int) -> str:
    if int(priority or 0) <= 1:
        return str(getattr(settings, "INDEXING_QUEUE_DOCUMENT_REALTIME", "indexing:document:realtime"))
    return str(getattr(settings, "INDEXING_QUEUE_DOCUMENT_BATCH", "indexing:document:batch"))


def _queue_name_for_url() -> str:
    return str(getattr(settings, "INDEXING_QUEUE_URL", "indexing:url"))


def _run_local_fallback(fn_name: str, *args, **kwargs):
    """Run a worker function in a background thread as a fallback."""
    import threading

    def _task_wrapper():
        try:
            # Dynamic import to avoid circular dependency
            import importlib

            module_name, func_name = fn_name.rsplit(".", 1)
            module = importlib.import_module(module_name)
            func = getattr(module, func_name)
            logger.info("queue.local_fallback starting fn=%s args=%s", fn_name, args)
            func(*args, **kwargs)
            logger.info("queue.local_fallback completed fn=%s", fn_name)
        except Exception:
            logger.exception("queue.local_fallback failed fn=%s", fn_name)

    thread = threading.Thread(target=_task_wrapper, daemon=True)
    thread.start()


def enqueue_document_indexing(document_id: str, job_id: str, priority: int) -> str:
    _require_durable_queue()
    queue_name = _queue_name_for_document(priority=priority)
    queue = get_queue(name=queue_name)
    has_worker = _has_active_worker(queue.connection)

    if not has_worker:
        logger.warning(
            "queue.document_indexing no_active_worker_detected queue=%s job_id=%s document_id=%s",
            queue_name,
            job_id,
            document_id,
        )
        if getattr(settings, "INDEXING_WORKER_LOCAL_FALLBACK", False):
            logger.info("queue.document_indexing using local fallback thread")
            _run_local_fallback("app.worker.indexing.process_document_indexing", document_id, job_id)
            return f"local_fallback:{uuid4()}"

    rq_job = queue.enqueue(
        "app.worker.indexing.process_document_indexing",
        document_id,
        job_id,
        job_timeout=int(getattr(settings, "INDEXING_QUEUE_DEFAULT_TIMEOUT_SECONDS", 1800) or 1800),
        result_ttl=int(getattr(settings, "INDEXING_QUEUE_RESULT_TTL_SECONDS", 86400) or 86400),
        failure_ttl=int(getattr(settings, "INDEXING_QUEUE_FAILURE_TTL_SECONDS", 604800) or 604800),
        on_failure="app.worker.failure_handler.record_dead_letter",
    )
    logger.info(
        "queue.document_indexing enqueued queue=%s job_id=%s document_id=%s priority=%s",
        queue_name,
        job_id,
        document_id,
        priority,
    )
    return rq_job.id


def enqueue_url_indexing(document_id: str, job_id: str, config: dict, force_update: bool) -> str:
    _require_durable_queue()
    queue_name = _queue_name_for_url()
    queue = get_queue(name=queue_name)
    has_worker = _has_active_worker(queue.connection)

    if not has_worker:
        logger.warning(
            "queue.url_indexing no_active_worker_detected queue=%s job_id=%s document_id=%s",
            queue_name,
            job_id,
            document_id,
        )
        if getattr(settings, "INDEXING_WORKER_LOCAL_FALLBACK", False):
            logger.info("queue.url_indexing using local fallback thread")
            _run_local_fallback("app.worker.indexing.process_url_indexing", document_id, job_id, config, force_update)
            return f"local_fallback:{uuid4()}"

    rq_job = queue.enqueue(
        "app.worker.indexing.process_url_indexing",
        document_id,
        job_id,
        config,
        force_update,
        job_timeout=int(getattr(settings, "INDEXING_QUEUE_DEFAULT_TIMEOUT_SECONDS", 1800) or 1800),
        result_ttl=int(getattr(settings, "INDEXING_QUEUE_RESULT_TTL_SECONDS", 86400) or 86400),
        failure_ttl=int(getattr(settings, "INDEXING_QUEUE_FAILURE_TTL_SECONDS", 604800) or 604800),
        on_failure="app.worker.failure_handler.record_dead_letter",
    )
    logger.info("queue.url_indexing enqueued queue=%s job_id=%s document_id=%s", queue_name, job_id, document_id)
    return rq_job.id
