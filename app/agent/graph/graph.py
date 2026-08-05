
"""
Conversational RAG Graph
-----------------------------------------
Features:
- Proper router (chat vs retrieval)
- Multi-query generation
- Deduplicated retrieval
- Relevance grading (0–10)
- Safe fallback
- Chat-only path
- Conversation persistence ready
"""

import asyncio
import hashlib
import json
import logging
import re
import time
import urllib.error
import urllib.request
from datetime import datetime, timedelta, timezone
from typing import Any, Dict, List

from pydantic import Field
from langchain_core.documents import Document
from langchain_core.messages import AIMessage
from langchain_core.prompts import ChatPromptTemplate, MessagesPlaceholder
from langchain_core.runnables import RunnableConfig
from langchain_core.output_parsers import StrOutputParser

from langgraph.graph import StateGraph, END, MessagesState
from langgraph.config import get_stream_writer

from sqlalchemy import desc, select, func, or_

from app.core.config import get_settings
from app.core.database import SessionLocal
from app.models.settings import Setting
from app.models.llm_model import LLMModel
from app.models.indexing_job import IndexingJob
from app.models.child_node import ChildNode
from app.models.document_version import DocumentVersion
from app.models.retrieval_log import RetrievalLog
from app.models.usage_log import (
    UsageLog,
    REQUEST_TYPE_CHAT_ONLY,
    REQUEST_TYPE_FALLBACK_ANSWER,
    REQUEST_TYPE_GENERATE_ANSWER,
    REQUEST_TYPE_GENERATE_QUERIES,
    REQUEST_TYPE_REWRITE_QUESTION,
    REQUEST_TYPE_RERANK_DOCUMENTS,
    REQUEST_TYPE_ROUTE_QUERY,
)
from app.agent.utils import load_chat_model, create_reranker, get_message_text
from app.agent.configuration import Configuration
from app.agent import retrieval
from app.agent.embeddings import get_embeddings_model
from app.services.retrieval_audit_service import RetrievalAuditService
from app.services import runtime_state_store

logger = logging.getLogger(__name__)

QUERY_COUNT = 3
VECTOR_TOP_K = 20
BM25_TOP_K = 20
# MERGED_DOCS is the candidate pool handed to the reranker. Set well above
# the expected rerank output (RERANKED_DOCS) so the reranker has room to reorder.
MERGED_DOCS = 48
RERANKED_DOCS = 8
CONTEXT_DOCS = 4
RERANK_SCORE_THRESHOLD = 3
RERANK_MIN_RESULTS = 4

MAX_CONTEXT_DOC_CHARS = 2000
DEDUPE_PROGRESS_STEP = 10
_GENERIC_PRIVACY_REFUSAL_PATTERNS = (
    r"\bi don'?t have access to personal (?:contact )?information\b",
    r"\bi do not have access to personal (?:contact )?information\b",
    r"\bi can'?t access personal (?:contact )?information\b",
    r"\bi cannot access personal (?:contact )?information\b",
    r"\bi can'?t provide personal information\b",
)


def _adaptive_top_k(query: str) -> int:
    settings = get_settings()
    max_fanout = int(getattr(settings, "ENTERPRISE_MAX_RETRIEVAL_FANOUT", 64) or 64)
    normalized = (query or "").strip().lower()
    if not normalized:
        return min(VECTOR_TOP_K, max_fanout)
    wide_intent = any(token in normalized for token in ("compare", "all", "list", "difference", "steps", "timeline"))
    target = VECTOR_TOP_K + 8 if wide_intent else VECTOR_TOP_K
    return max(8, min(target, max_fanout))


def _config_with_retrieval_overrides(config: RunnableConfig, query_text: str, retrieval_mode: str) -> RunnableConfig:
    runtime_config = dict(config or {})
    configurable = dict((runtime_config.get("configurable") or {}))
    search_kwargs = dict((configurable.get("search_kwargs") or {}))
    search_kwargs["query_text"] = str(query_text or "")
    search_kwargs["retrieval_mode"] = str(retrieval_mode or "hybrid")
    configurable["search_kwargs"] = search_kwargs
    runtime_config["configurable"] = configurable
    return runtime_config



# ============================================================
# STATE
# ============================================================

class GraphState(MessagesState):
    queries: List[str] = Field(default_factory=list)
    rewritten_question: str = ""
    retrieved_docs: List[Document] = Field(default_factory=list)
    doc_scores: List[int] = Field(default_factory=list)
    user_query: str = ""
    intent: str = "chat"
    entities: List[str] = Field(default_factory=list)
    task_plan: List[Dict[str, str]] = Field(default_factory=list)
    selected_tool_categories: List[str] = Field(default_factory=list)
    tool_registry_snapshot: Dict[str, Dict[str, Any]] = Field(default_factory=dict)
    selected_tool_category: str = ""
    memory_context: List[str] = Field(default_factory=list)
    tool_execution_trace: List[Dict[str, Any]] = Field(default_factory=list)
    tool_execution_errors: List[str] = Field(default_factory=list)
    execution_path: str = "chat"
    response_mode: str = "chat"
    validation_status: str = "pending"
    validation_notes: List[str] = Field(default_factory=list)
    should_continue: str = "chat"
    active_node: str = ""
    retrieved_count: int = 0
    reranked_count: int = 0
    rerank_metadata: Dict[str, Any] = Field(default_factory=dict)
    context_packing_metadata: Dict[str, Any] = Field(default_factory=dict)
    stage_metrics: Dict[str, Any] = Field(default_factory=dict)


# ============================================================
# HELPERS
# ============================================================

async def _classify_query_intent_llm(state: GraphState, config: RunnableConfig, question: str) -> str:
    return retrieval._classify_query_intent(question)

async def _ainvoke_with_timeout(chain, inputs, config: RunnableConfig, timeout_seconds: float):
    timeout = max(1.0, float(timeout_seconds or 0))
    return await asyncio.wait_for(chain.ainvoke(inputs, config), timeout=timeout)


async def _bounded_retriever_fanout(
    retriever,
    queries: list[str],
    config: RunnableConfig,
    max_concurrency: int,
    per_query_timeout_seconds: float,
):
    semaphore = asyncio.Semaphore(max(1, int(max_concurrency)))
    timeout = max(1.0, float(per_query_timeout_seconds or 0.0))

    async def _call(query_text: str):
        async with semaphore:
            try:
                return await asyncio.wait_for(
                    retriever.ainvoke(query_text, config),
                    timeout=timeout,
                )
            except Exception as exc:
                return exc

    return await asyncio.gather(*[_call(query) for query in queries], return_exceptions=False)


def _tenant_load_profile(tenant_id: str, settings) -> dict[str, Any]:
    normalized_tenant = str(tenant_id or "").strip()
    if not normalized_tenant:
        return {
            "mode": "normal",
            "recent_query_count": 0,
            "running_jobs": 0,
            "pending_jobs": 0,
            "scale_factor": 1.0,
        }
    window_seconds = int(getattr(settings, "ENTERPRISE_LOAD_WINDOW_SECONDS", 300) or 300)
    high_query_count = int(getattr(settings, "ENTERPRISE_LOAD_HIGH_QUERY_COUNT", 120) or 120)
    high_pending_jobs = int(getattr(settings, "ENTERPRISE_LOAD_HIGH_PENDING_JOBS", 20) or 20)
    high_running_jobs = int(getattr(settings, "ENTERPRISE_LOAD_HIGH_RUNNING_JOBS", 8) or 8)
    now = datetime.now(timezone.utc)
    window_start = now - timedelta(seconds=max(60, window_seconds))
    db = SessionLocal()
    try:
        recent_query_count = (
            db.execute(
                select(func.count(RetrievalLog.id)).where(
                    RetrievalLog.tenant_id == normalized_tenant,
                    RetrievalLog.created_at >= window_start,
                )
            ).scalar_one()
            or 0
        )
        running_jobs = (
            db.execute(
                select(func.count(IndexingJob.id)).where(
                    IndexingJob.tenant_id == normalized_tenant,
                    IndexingJob.status == "running",
                )
            ).scalar_one()
            or 0
        )
        pending_jobs = (
            db.execute(
                select(func.count(IndexingJob.id)).where(
                    IndexingJob.tenant_id == normalized_tenant,
                    IndexingJob.status == "pending",
                )
            ).scalar_one()
            or 0
        )
    finally:
        db.close()
    mode = "normal"
    scale_factor = 1.0
    if (
        int(recent_query_count) >= (2 * high_query_count)
        or int(running_jobs) >= (2 * high_running_jobs)
        or int(pending_jobs) >= (2 * high_pending_jobs)
    ):
        mode = "critical"
        scale_factor = 0.5
    elif (
        int(recent_query_count) >= high_query_count
        or int(running_jobs) >= high_running_jobs
        or int(pending_jobs) >= high_pending_jobs
    ):
        mode = "high"
        scale_factor = 0.7
    return {
        "mode": mode,
        "recent_query_count": int(recent_query_count),
        "running_jobs": int(running_jobs),
        "pending_jobs": int(pending_jobs),
        "scale_factor": float(scale_factor),
    }

def _effective_query_count(question: str, max_default: int, settings) -> int:
    text = str(question or "").strip()
    if not text:
        return 1
    fast_cap = int(getattr(settings, "ENTERPRISE_MAX_QUERIES_FAST_PATH", 2) or 2)
    fast_cap = max(1, min(fast_cap, max_default))
    intent = retrieval._classify_query_intent(text)
    # Keep query fanout small by default for latency, expand only when semantic breadth is needed.
    if _is_document_name_query(text):
        return 1
    if intent == "semantic" and len(text.split()) >= 8:
        return max(2, fast_cap)
    if intent == "mixed":
        return max(2, fast_cap)
    return 1


def _query_planning_policy(config: RunnableConfig, settings) -> dict[str, Any]:
    config_obj = Configuration.from_runnable_config(config)
    search_kwargs = dict(config_obj.search_kwargs or {})
    raw_policy = search_kwargs.get("query_planning")
    policy = dict(raw_policy) if isinstance(raw_policy, dict) else {}
    base_optimizer_enabled = bool(getattr(settings, "ENTERPRISE_ENABLE_QUERY_OPTIMIZER", True))
    base_llm_expansion_enabled = bool(getattr(settings, "ENTERPRISE_ENABLE_LLM_QUERY_EXPANSION", False))
    enabled = bool(policy.get("enabled", base_optimizer_enabled))
    deterministic_only = bool(policy.get("deterministic_only", not base_llm_expansion_enabled))
    rewrite_enabled = bool(policy.get("rewrite_enabled", True))
    section_expansion_enabled = bool(policy.get("section_expansion_enabled", True))

    max_queries = policy.get("max_queries")
    try:
        max_queries = int(max_queries) if max_queries is not None else None
    except (TypeError, ValueError):
        max_queries = None
    if max_queries is not None:
        max_queries = max(1, min(max_queries, 10))

    latency_budget_ms = policy.get("latency_budget_ms")
    try:
        latency_budget_ms = int(latency_budget_ms) if latency_budget_ms is not None else None
    except (TypeError, ValueError):
        latency_budget_ms = None
    if latency_budget_ms is not None:
        latency_budget_ms = max(250, min(latency_budget_ms, 120000))

    return {
        "enabled": enabled,
        "deterministic_only": deterministic_only,
        "rewrite_enabled": rewrite_enabled,
        "section_expansion_enabled": section_expansion_enabled,
        "max_queries": max_queries,
        "latency_budget_ms": latency_budget_ms,
    }


def _rerank_policy(config: RunnableConfig, settings) -> dict[str, Any]:
    config_obj = Configuration.from_runnable_config(config)
    search_kwargs = dict(config_obj.search_kwargs or {})
    raw_policy = search_kwargs.get("rerank_policy")
    policy = dict(raw_policy) if isinstance(raw_policy, dict) else {}
    execution_mode = str(
        policy.get(
            "execution_mode",
            getattr(settings, "ENTERPRISE_RERANK_EXECUTION_MODE", "service"),
        )
        or "service"
    ).strip().lower()
    if execution_mode not in {"service", "local", "disabled"}:
        execution_mode = "service"
    service_url = str(
        policy.get("service_url", getattr(settings, "ENTERPRISE_RERANK_SERVICE_URL", "") or "")
    ).strip()
    service_timeout_ms = policy.get("service_timeout_ms")
    try:
        service_timeout_ms = int(service_timeout_ms) if service_timeout_ms is not None else int(
            getattr(settings, "ENTERPRISE_RERANK_SERVICE_TIMEOUT_MS", 1200) or 1200
        )
    except (TypeError, ValueError):
        service_timeout_ms = 1200
    service_timeout_ms = max(100, min(service_timeout_ms, 10000))
    fail_open = bool(policy.get("fail_open", True))
    max_docs = policy.get("max_docs")
    try:
        max_docs = int(max_docs) if max_docs is not None else int(getattr(settings, "ENTERPRISE_MAX_RERANK_DOCS", 40) or 40)
    except (TypeError, ValueError):
        max_docs = int(getattr(settings, "ENTERPRISE_MAX_RERANK_DOCS", 40) or 40)
    max_docs = max(1, min(max_docs, 100))
    result_docs = policy.get("result_docs")
    try:
        result_docs = int(result_docs) if result_docs is not None else RERANKED_DOCS
    except (TypeError, ValueError):
        result_docs = RERANKED_DOCS
    result_docs = max(1, min(result_docs, 20))
    score_threshold = policy.get("score_threshold")
    try:
        score_threshold = float(score_threshold) if score_threshold is not None else 0.25
    except (TypeError, ValueError):
        score_threshold = 0.25
    score_threshold = max(0.0, min(score_threshold, 1.0))
    return {
        "execution_mode": execution_mode,
        "service_url": service_url,
        "service_timeout_ms": service_timeout_ms,
        "fail_open": fail_open,
        "max_docs": max_docs,
        "result_docs": result_docs,
        "score_threshold": score_threshold,
    }


def _context_packing_policy(config: RunnableConfig, settings, docs: list[Document]) -> dict[str, Any]:
    config_obj = Configuration.from_runnable_config(config)
    search_kwargs = dict(config_obj.search_kwargs or {})
    raw_policy = search_kwargs.get("context_packing")
    policy = dict(raw_policy) if isinstance(raw_policy, dict) else {}
    default_strategy = str(getattr(settings, "ENTERPRISE_CONTEXT_PACKING_STRATEGY", "section_stitch") or "section_stitch")
    strategy = str(policy.get("strategy", default_strategy) or default_strategy).strip().lower()
    if strategy not in {"section_stitch", "flat_topk", "hybrid_family"}:
        strategy = "section_stitch"
    max_docs = policy.get("max_docs")
    try:
        max_docs = int(max_docs) if max_docs is not None else int(getattr(settings, "ENTERPRISE_CONTEXT_DOCS", CONTEXT_DOCS) or CONTEXT_DOCS)
    except (TypeError, ValueError):
        max_docs = CONTEXT_DOCS
    max_docs = max(1, min(max_docs, 12))
    max_chars = policy.get("max_doc_chars")
    try:
        max_chars = int(max_chars) if max_chars is not None else int(getattr(settings, "ENTERPRISE_CONTEXT_MAX_DOC_CHARS", MAX_CONTEXT_DOC_CHARS) or MAX_CONTEXT_DOC_CHARS)
    except (TypeError, ValueError):
        max_chars = MAX_CONTEXT_DOC_CHARS
    max_chars = max(256, min(max_chars, 12000))
    if strategy == "hybrid_family":
        has_tabular = any(
            str((doc.metadata or {}).get("content_family", "")).lower() in {"csv", "excel"}
            for doc in docs
        )
        strategy = "flat_topk" if has_tabular else "section_stitch"
    return {"strategy": strategy, "max_docs": max_docs, "max_doc_chars": max_chars}


def _build_deterministic_queries(question: str, query_count: int) -> List[str]:
    base = _normalize_query(question)
    if not base:
        return [question] if question else []
    queries: List[str] = [base]
    section_targets = [str(x).strip() for x in retrieval._query_section_targets(base) if str(x).strip()]
    for target in section_targets[: max(1, query_count)]:
        candidate = _normalize_query(f"{target} {base}")
        if candidate and candidate.lower() not in {q.lower() for q in queries}:
            queries.append(candidate)
        if len(queries) >= query_count + 1:
            break
    return queries[: query_count + 1]

def _messages(state):
    messages = state.get("messages", [])
    return [
        msg
        for msg in messages
        if getattr(msg, "type", None) != "tool"
        and getattr(msg, "role", None) != "tool"
    ]

def _docs(state):
    return state.get("retrieved_docs", [])

def _queries(state):
    return state.get("queries", [])

def _latest_question_text(state) -> str:
    messages = _messages(state)
    if not messages:
        return ""
    return get_message_text(messages[-1])


def _latest_user_question_text(state) -> str:
    messages = _messages(state)
    for msg in reversed(messages):
        role = getattr(msg, "type", None) or getattr(msg, "role", None)
        if role in {"human", "user"}:
            return get_message_text(msg)
    return _latest_question_text(state)

def _question_for_retrieval(state) -> str:
    rewritten = str(state.get("rewritten_question") or "").strip()
    if rewritten:
        return rewritten
    return _latest_question_text(state)


def _cache_policy_fingerprint(config: RunnableConfig) -> str:
    config_obj = Configuration.from_runnable_config(config)
    configurable = dict((config or {}).get("configurable") or {})
    search_kwargs = dict(configurable.get("search_kwargs") or {})
    # Query text is request-specific and should not explode policy cache cardinality.
    search_kwargs.pop("query_text", None)
    selected_doc_ids = sorted(str(item) for item in list(config_obj.selected_document_ids or []))
    payload = {
        "user_id": str(config_obj.user_id or ""),
        "selected_document_ids": selected_doc_ids,
        "search_kwargs": search_kwargs,
    }
    raw = json.dumps(payload, sort_keys=True, ensure_ascii=True, default=str)
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()


def _cache_namespace(config: RunnableConfig) -> int:
    tenant_id = str(Configuration.from_runnable_config(config).user_id or "")
    return runtime_state_store.get_tenant_cache_namespace(tenant_id)


def _stable_text_digest(value: str) -> str:
    return hashlib.sha256(str(value or "").encode("utf-8")).hexdigest()


def _collect_memory_context(state, question: str, max_items: int = 4) -> List[str]:
    """Collect lightweight semantic memory from prior conversation turns."""
    tokens = set(re.findall(r"[a-z0-9_]+", (question or "").lower()))
    candidates: List[tuple[int, str]] = []
    for msg in _messages(state)[:-1]:
        role = getattr(msg, "type", "") or getattr(msg, "role", "")
        if role not in {"human", "user"}:
            continue
        text = get_message_text(msg).strip()
        if not text:
            continue
        msg_tokens = set(re.findall(r"[a-z0-9_]+", text.lower()))
        overlap = len(tokens.intersection(msg_tokens))
        score = overlap if tokens else 0
        candidates.append((score, text))
    candidates.sort(key=lambda item: item[0], reverse=True)
    selected: List[str] = []
    seen = set()
    for _, text in candidates:
        if text in seen:
            continue
        seen.add(text)
        selected.append(text)
        if len(selected) >= max_items:
            break
    return selected


def _extract_json_array(text: str) -> list[dict]:
    candidate = (text or "").strip()
    if not candidate:
        return []
    try:
        parsed = json.loads(candidate)
        return parsed if isinstance(parsed, list) else []
    except Exception:
        match = re.search(r"\[[\s\S]*\]", candidate)
        if not match:
            return []
        try:
            parsed = json.loads(match.group(0))
            return parsed if isinstance(parsed, list) else []
        except Exception:
            return []


def _needs_retrieval_by_heuristic(question: str, config_obj: Configuration) -> bool:
    text = (question or "").strip().lower()
    if not text:
        return False
    selected_document_ids = [
        str(item).strip()
        for item in config_obj.selected_document_ids
        if str(item).strip()
    ]
    if selected_document_ids:
        return True
    if text in {"hi", "hello", "hey", "thanks", "thank you", "ok", "okay", "bye", "goodbye"}:
        return False
    retrieval_signals = (
        "document",
        "doc",
        "file",
        "pdf",
        "in my",
        "from my",
        "context",
        "policy",
        "what is",
        "who is",
        "when",
        "where",
        "explain",
        "summarize",
        "find",
    )
    if any(token in text for token in retrieval_signals):
        return True
    return len(text.split()) >= 5

def _finalize_stream_message(response):
    to_message = getattr(response, "to_message", None)
    if callable(to_message):
        return to_message()
    return response

def _emit_progress(stream_writer, payload: dict) -> None:
    try:
        stream_writer(payload)
    except Exception:
        logger.debug("Failed to write pipeline progress event", exc_info=True)


def _stage_start() -> float:
    return time.perf_counter()


def _stage_metric_payload(
    state: GraphState,
    stage_name: str,
    started_at: float,
    outcome: str = "success",
    **extras: Any,
) -> dict[str, Any]:
    metrics = dict(state.get("stage_metrics") or {})
    stage_entry = dict(metrics.get(stage_name) or {})
    stage_entry["latency_ms"] = max(0, int((time.perf_counter() - started_at) * 1000))
    stage_entry["outcome"] = str(outcome or "success")
    for key, value in extras.items():
        stage_entry[key] = value
    metrics[stage_name] = stage_entry
    return metrics

def _normalize_query(text: str) -> str:
    return " ".join(text.split()).strip("-•*0123456789. ").strip()


_FILENAME_EXT_RE = re.compile(
    r"\.(?:pdf|doc|docx|txt|csv|md|xls|xlsx)\b",
    flags=re.IGNORECASE,
)


def _is_document_name_query(query: str) -> bool:
    """Detect if a query references a specific document by filename pattern."""
    normalized = str(query or "").strip().lower()
    if not normalized:
        return False
    filename_patterns = (
        r"[a-z0-9_.-]+\.pdf",
        r"[a-z0-9_.-]+\.doc",
        r"[a-z0-9_.-]+\.docx",
        r"[a-z0-9_.-]+\.txt",
        r"[a-z0-9_.-]+\.csv",
        r"[a-z0-9_.-]+\.md",
        r"document\s+[a-z0-9_.-]+",
        r"file\s+[a-z0-9_.-]+",
    )
    return bool(re.search(r"|".join(filename_patterns), normalized))


def _resolve_filename_selection(query: str, tenant_id: str) -> list[str]:
    """Resolve filename mentions in `query` to `document_id`s for this tenant.

    Used to auto-scope retrieval when the user says something like "what is
    the conclusion of llm.pdf" — we want that question to transparently
    behave as if the user had picked "LLM.pdf" from the file selector.

    We invert the usual "extract filename from query" parsing, which is
    brittle for multi-word names like "Amin Sharif.pdf" (where a whitespace-
    tolerant regex over-consumes prefix words). Instead, we load this
    tenant's actual `documents.file_name` values and check which ones appear
    as case-insensitive substrings in the question. This handles:

        - "what is the conclusion of llm.pdf"       -> matches "LLM.pdf"
        - "summarize Amin Sharif.pdf please"        -> matches "Amin Sharif.pdf"
        - "compare llm.pdf to amin sharif.pdf"      -> matches both
        - "what does the report say"                -> no extension, skipped
        - "what is in nonexistent.pdf"              -> no match, empty result

    Fast path: if no known filename extension appears in the query, skip
    the DB round-trip entirely — the usual case for most questions.
    """
    if not query or not tenant_id:
        return []
    if not _FILENAME_EXT_RE.search(str(query)):
        return []
    normalized_query = str(query).lower()
    from sqlalchemy import text as _sql_text
    db = SessionLocal()
    try:
        rows = db.execute(
            _sql_text(
                "SELECT id::text AS id, file_name FROM documents WHERE user_id = :tenant_id"
            ),
            {"tenant_id": str(tenant_id)},
        ).mappings().all()
    finally:
        db.close()
    matches: list[str] = []
    for row in rows:
        file_name = str(row["file_name"] or "").strip().lower()
        if not file_name:
            continue
        if file_name in normalized_query:
            matches.append(str(row["id"]))
    return matches


def _is_underspecified_query(query: str) -> bool:
    # Short or ambiguous questions where deterministic expansion alone leaves
    # retrieval blind — needs LLM rewrite/HyDE even if global expansion is off.
    # We deliberately do NOT use _query_section_targets as a specificity signal:
    # its fallback branch returns the raw token set for virtually any short
    # query, so it can't distinguish "what is X language & interest" (vague)
    # from "what is the abstract of the paper" (specific).
    normalized = str(query or "").strip().lower()
    if not normalized:
        return False
    if _is_document_name_query(normalized):
        return False
    tokens = re.findall(r"\w+", normalized)
    token_count = len(tokens)
    if token_count <= 8:
        return True
    if re.search(r"\w+\s*(?:&|\band\b)\s*\w+", normalized) and token_count <= 12:
        return True
    return False


def _bounded_text(text: str, limit: int) -> str:
    if len(text) <= limit:
        return text
    return text[:limit]


# Same shape as _LIST_ENTRY_BOUNDARY_RE in worker/indexing.py: numbered
# entries like "[1]", "(1)", "1.", "1)". Used by _looks_like_numbered_list
# below to gate the "send full doc" passthrough so list-shaped sections
# (references, bibliography, FAQ, numbered procedure) never get clipped
# mid-list by the per-doc char excerpt limit.
_NUMBERED_LIST_LINE_RE = re.compile(r"^\s*(?:\[\d{1,4}\]|\(\d{1,4}\)|\d{1,4}[\.\)])\s+", re.MULTILINE)


def _looks_like_numbered_list(text: str, min_entries: int = 5) -> bool:
    """True when `text` is structured as a numbered list (5+ entries).

    Purely structural — counts line-leading "[1]/1./1)/(1)" markers. No
    keyword matching, so this fires on references, bibliography, FAQ
    entries, numbered procedures, etc., across any document family. The
    5-entry threshold is conservative enough that prose containing a
    single "1." footnote won't trip it.
    """
    if not text:
        return False
    matches = _NUMBERED_LIST_LINE_RE.findall(text)
    return len(matches) >= int(min_entries)


_UUID_LIKE_RE = re.compile(r"^[0-9a-f]{16,}$|^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$", re.IGNORECASE)


def _clean_filename_for_header(name: str) -> str:
    cleaned = str(name or "").strip()
    if not cleaned:
        return ""
    cleaned = cleaned.rsplit("/", 1)[-1].rsplit("\\", 1)[-1]
    cleaned = re.sub(r"\.(pdf|docx?|txt|md|csv|xlsx?|pptx?|html?|rtf)$", "", cleaned, flags=re.IGNORECASE)
    cleaned = cleaned.replace("_", " ").replace("-", " ").strip()
    compact = cleaned.replace(" ", "")
    if _UUID_LIKE_RE.match(compact):
        # Storage-layer blob names (UUIDs/hashes) carry no semantic signal;
        # dropping them avoids polluting the reranker input with noise.
        return ""
    return cleaned


def _document_context_header(metadata: dict) -> str:
    # Build a short header from metadata so the reranker can see what the
    # chunk is *about*, not just its raw text. Without this, chunks whose
    # subject is established elsewhere in the document (e.g. a resume's name in
    # the header, referenced by sections further down) get scored too low.
    if not isinstance(metadata, dict):
        return ""

    # Try multiple fallback keys; indexing pipelines vary in where they store
    # the human-readable document label.
    raw_names = [
        metadata.get("document_title"),
        metadata.get("document_name"),
        metadata.get("original_filename"),
        metadata.get("source_name"),
        metadata.get("file_name"),
        metadata.get("filename"),
        metadata.get("source"),
    ]
    file_name = ""
    for candidate in raw_names:
        cleaned = _clean_filename_for_header(candidate)
        if cleaned:
            file_name = cleaned
            break

    title_raw = str(
        metadata.get("title")
        or metadata.get("parent_title")
        or ""
    ).strip()
    title = title_raw if title_raw.lower() not in {"untitled", "main", ""} else ""

    section_path = str(
        metadata.get("section_path")
        or metadata.get("hierarchy_section_path")
        or metadata.get("section")
        or ""
    ).strip()
    if section_path.lower() in {"main", "untitled"}:
        section_path = ""

    parts = [p for p in (file_name, title, section_path) if p]
    seen: set[str] = set()
    deduped: list[str] = []
    for p in parts:
        key = p.lower()
        if key in seen:
            continue
        seen.add(key)
        deduped.append(p)
    if not deduped:
        return ""
    return " · ".join(deduped)




_LIST_SHAPE_SINGLE_TOKENS = (
    "all", "every", "each", "list", "lists", "listing",
    "compare", "comparison", "differences", "difference",
    "timeline", "history", "everything", "entire",
)
_LIST_SHAPE_MULTI_TOKENS = (
    "step by step", "give me all", "show me all", "tell me all",
    "complete list", "full list", "entire list", "summary of all",
    "summarize all", "name all", "all of the", "all the",
)


def _is_list_shape_query(query: str) -> bool:
    """True when the query asks for an exhaustive enumeration.

    List-shape queries ("give me all X", "list every Y", "compare A and B")
    need to surface multiple items from one or more sections. The default
    context budget (~4 docs x ~2000 chars per doc) truncates the tail of
    long lists even when retrieval correctly surfaces the right parent —
    the user sees only the first few items because the rest fall off the
    char-cap of `_query_focused_excerpt`. We boost the budget for the
    single generation call when the query shape signals enumerative intent.
    Detection is purely lexical and language-agnostic to the corpus —
    no per-document or per-section heuristics.
    """
    normalized = str(query or "").strip().lower()
    if not normalized:
        return False
    for token in _LIST_SHAPE_MULTI_TOKENS:
        if token in normalized:
            return True
    for token in _LIST_SHAPE_SINGLE_TOKENS:
        if re.search(rf"\b{re.escape(token)}\b", normalized):
            return True
    return False


def _query_focused_excerpt(text: str, query: str, limit: int) -> str:
    raw_text = str(text or "")
    if len(raw_text) <= limit:
        return raw_text
    # Numbered-list passthrough: clipping a list mid-entry destroys the
    # answer for any "list all X" query. When the content is structured
    # as a numbered list, return the whole thing up to a generous cap.
    # Detection is structural (line-leading "[N]/N./N)/(N)" markers), so
    # this covers references, bibliography, FAQ, numbered procedure,
    # etc., across any document family — no keyword matching.
    if _looks_like_numbered_list(raw_text):
        return raw_text[: min(len(raw_text), max(limit, 12000))]
    normalized_query = str(query or "").strip().lower()
    citation_refs = retrieval._extract_citation_references(normalized_query)
    if citation_refs:
        citation_anchor = -1
        for ref in citation_refs:
            exact_pattern = re.compile(rf"\[{re.escape(ref)}\]")
            match = exact_pattern.search(raw_text)
            if match:
                citation_anchor = match.start()
                break
        if citation_anchor >= 0:
            best_start = max(0, citation_anchor - max(120, limit // 4))
            best_end = min(len(raw_text), best_start + int(limit * 1.4))
            return raw_text[best_start:best_end].strip()
    anchors: list[str] = []
    if normalized_query:
        section_targets = retrieval._query_section_targets(normalized_query)
        anchors.extend([str(item).strip().lower() for item in section_targets if str(item).strip()])
        anchors.extend([token for token in re.findall(r"[a-z0-9_]+", normalized_query) if len(token) >= 4][:6])
    
    lowered_text = raw_text.lower()
    best_start = 0
    best_end = limit
    
    # For section-oriented questions, we should prefer true section-body anchors over
    # table-of-contents mentions that often appear earlier in documents.
    is_section_query = any(target in lowered_text for target in anchors)
    
    if is_section_query:
        # Prefer heading-style matches and bias toward later matches (real section body),
        # because TOC anchors are usually earlier than the actual section content.
        best_anchor_pos = -1
        for anchor in anchors:
            if not anchor:
                continue
            heading_pattern = re.compile(
                rf"(^|\n)\s*(?:\d+(?:\.\d+)*)?\s*[\-.:)]?\s*{re.escape(anchor)}\b",
                flags=re.IGNORECASE,
            )
            heading_matches = list(heading_pattern.finditer(raw_text))
            if heading_matches:
                pos = heading_matches[-1].start()
            else:
                pos = lowered_text.rfind(anchor)
            if pos > best_anchor_pos:
                best_anchor_pos = pos
        if best_anchor_pos >= 0:
            best_start = max(0, best_anchor_pos - 20)
            best_end = min(len(raw_text), best_start + int(limit * 1.5))
    else:
        for anchor in anchors:
            pos = lowered_text.find(anchor)
            if pos >= 0:
                best_start = max(0, pos - max(120, limit // 6))
                best_end = min(len(raw_text), best_start + limit)
                break

    # Adjust best_start to the nearest previous space
    if best_start > 0:
        space_pos = raw_text.rfind(" ", 0, best_start)
        if space_pos != -1:
            best_start = space_pos + 1
            
    # Adjust best_end to the nearest next space or punctuation
    if best_end < len(raw_text):
        space_pos = raw_text.find(" ", best_end)
        if space_pos != -1:
            # Don't extend too much, max 50 chars to finish the word
            if space_pos - best_end < 50:
                best_end = space_pos
            else:
                # If no space nearby, just cut
                pass

    return raw_text[best_start:best_end].strip()


def _clean_extracted_text(text: str) -> str:
    value = str(text or "")
    if not value.strip():
        return ""
    # Remove common PDF/HTML footer noise and normalize spacing.
    value = re.sub(r"[A-Za-z]*https?://\S+", " ", value, flags=re.IGNORECASE)
    value = re.sub(r"\b\d+\s+of\s+\d+\b", " ", value, flags=re.IGNORECASE)
    value = re.sub(r"\b\d{1,2}/\d{1,2}/\d{4},?\s+\d{1,2}:\d{2}\s*(?:AM|PM)?\b", " ", value, flags=re.IGNORECASE)
    value = re.sub(r"[ \t]{2,}", " ", value)
    value = re.sub(r"\n{3,}", "\n\n", value)
    return value.strip()


def _is_noise_heavy_text(text: str) -> bool:
    value = str(text or "").strip()
    if not value:
        return True
    lowered = value.lower()
    noise_hits = 0
    if re.search(r"[A-Za-z]*https?://\S+", lowered):
        noise_hits += 1
    if re.search(r"\b\d+\s+of\s+\d+\b", lowered):
        noise_hits += 1
    if re.search(r"\b\d{1,2}/\d{1,2}/\d{4}", lowered):
        noise_hits += 1
    alpha_count = len(re.findall(r"[A-Za-z]", value))
    return noise_hits >= 2 or alpha_count < 25


def _extract_section_block(text: str, query: str, max_chars: int = 1200) -> str:
    raw = _clean_extracted_text(text)
    if not raw:
        return ""
    targets = [t for t in retrieval._query_section_targets(query) if t]
    if not targets:
        return _query_focused_excerpt(raw, query, max_chars).strip()
    lines = raw.splitlines()
    if not lines:
        return _query_focused_excerpt(raw, query, max_chars).strip()
    best_idx = -1
    best_score = 0.0
    for idx, line in enumerate(lines):
        normalized = retrieval._normalize_section_label(line)
        if not normalized:
            continue
        score = retrieval._section_target_match_score(normalized, set(targets))
        if score > best_score:
            best_score = score
            best_idx = idx
    if best_idx < 0:
        return _query_focused_excerpt(raw, query, max_chars).strip()
    end_idx = len(lines)
    for idx in range(best_idx + 1, len(lines)):
        normalized = retrieval._normalize_section_label(lines[idx])
        if not normalized:
            continue
        # Stop at next likely heading to keep section-focused content only.
        if len(normalized.split()) <= 8 and retrieval._section_target_match_score(normalized, {normalized}) >= 0.9:
            end_idx = idx
            break
    block = "\n".join(lines[best_idx:end_idx]).strip()
    if len(block) > max_chars:
        block = block[:max_chars].rsplit(" ", 1)[0].strip()
    return block


def _query_focus_tokens(query: str) -> set[str]:
    q = str(query or "").lower()
    base = set(re.findall(r"[a-z0-9_]+", q))
    stop = {
        "what", "is", "the", "of", "from", "in", "to", "for", "please", "can", "you", "give", "me",
        "details", "about",
    }
    tokens = {t for t in base if len(t) >= 3 and t not in stop}
    section_targets = retrieval._query_section_targets(query)
    for target in section_targets:
        tokens.update(re.findall(r"[a-z0-9_]+", str(target).lower()))
    return tokens


def _answer_meets_query_focus(question: str, answer_text: str) -> bool:
    answer = str(answer_text or "").strip()
    if not answer:
        return False
    refs = retrieval._extract_citation_references(question)
    if refs and not any(re.search(rf"\[{re.escape(ref)}\]", answer) for ref in refs):
        return False
    focus_tokens = _query_focus_tokens(question)
    if not focus_tokens:
        return True
    answer_tokens = set(re.findall(r"[a-z0-9_]+", answer.lower()))
    overlap = len(focus_tokens.intersection(answer_tokens))
    min_required = 1 if len(focus_tokens) <= 3 else 2
    return overlap >= min_required


def _generic_focused_fallback_answer(question: str, docs: list[Document]) -> str | None:
    if not docs:
        return None
    focus_tokens = _query_focus_tokens(question)
    scored: list[tuple[float, int, Document]] = []
    for idx, doc in enumerate(docs, start=1):
        text = str(doc.page_content or "")
        if not text.strip() or _is_noise_heavy_text(text):
            continue
        score = 0.0
        score += retrieval._section_overlap_score(question, doc)
        score += retrieval._citation_overlap_score(question, doc)
        if focus_tokens:
            content_tokens = set(re.findall(r"[a-z0-9_]+", text.lower()))
            score += 0.25 * float(len(focus_tokens.intersection(content_tokens)))
        scored.append((score, idx, doc))
    if not scored:
        return None
    scored.sort(key=lambda item: item[0], reverse=True)
    best_score, best_idx, best_doc = scored[0]
    if best_score <= 0:
        return None
    section_block = _extract_section_block(str(best_doc.page_content or ""), question, max_chars=1200)
    snippet = section_block or _query_focused_excerpt(str(best_doc.page_content or ""), question, 800).strip()
    snippet = _clean_extracted_text(snippet)
    if not snippet or _is_noise_heavy_text(snippet):
        return None
    return f"{snippet} [Document {best_idx}]"


def _generic_db_focused_fallback_answer(question: str, config: RunnableConfig) -> str | None:
    focus_tokens = list(_query_focus_tokens(question))
    if not focus_tokens:
        return None
    config_obj = Configuration.from_runnable_config(config)
    tenant_id = str(config_obj.user_id or "").strip()
    if not tenant_id:
        return None
    db = SessionLocal()
    try:
        token_subset = focus_tokens[:6]
        token_filters = []
        for token in token_subset:
            pattern = f"%{token}%"
            token_filters.extend([
                ChildNode.section_path.ilike(pattern),
                ChildNode.title.ilike(pattern),
                ChildNode.keyword_text.ilike(pattern),
            ])
        if not token_filters:
            return None
        candidates = (
            db.query(ChildNode)
            .join(DocumentVersion, ChildNode.document_version_id == DocumentVersion.id)
            .filter(
                ChildNode.tenant_id == tenant_id,
                DocumentVersion.validation_passed.is_(True),
                DocumentVersion.soft_deleted.is_(False),
                or_(*token_filters),
            )
            .limit(240)
            .all()
        )
        best_node = None
        best_score = -1.0
        section_targets = retrieval._query_section_targets(question)
        for node in candidates:
            text = str(node.keyword_text or "")
            if not text.strip() or _is_noise_heavy_text(text):
                continue
            lowered = text.lower()
            content_tokens = set(re.findall(r"[a-z0-9_]+", lowered))
            overlap = len(set(focus_tokens).intersection(content_tokens))
            if overlap == 0:
                continue
            score = 0.9 * float(overlap)
            score += 1.2 * retrieval._section_target_match_score(str(node.section_path or ""), section_targets)
            score += 0.8 * retrieval._section_target_match_score(str(node.title or ""), section_targets)
            if re.search(r"[A-Za-z]*https?://\S+", lowered):
                score -= 1.0
            if re.search(r"\b\d+\s+of\s+\d+\b", lowered):
                score -= 0.7
            if score > best_score:
                best_score = score
                best_node = node
        if best_node is None:
            return None
        block_source = str(best_node.keyword_text or "")
        block = _extract_section_block(block_source, question, max_chars=1200)
        snippet = _clean_extracted_text(block or str(best_node.keyword_text or ""))
        if not snippet or _is_noise_heavy_text(snippet):
            return None
        return snippet
    finally:
        db.close()


# _direct_section_answer removed to allow the LLM to formulate complete sentences


def _normalize_rerank_score(value: float) -> float:
    if value < 0:
        normalized = (value + 10.0) / 20.0
    elif value > 1:
        normalized = value / 10.0
    else:
        normalized = value
    return max(0.0, min(1.0, normalized))

def _extract_usage_tokens(response):
    if isinstance(response, dict) and response.get("raw") is not None:
        return _extract_usage_tokens(response.get("raw"))
    usage = getattr(response, "usage_metadata", None)
    if isinstance(usage, dict):
        prompt_tokens = int(usage.get("input_tokens") or usage.get("prompt_tokens") or 0)
        completion_tokens = int(
            usage.get("output_tokens") or usage.get("completion_tokens") or 0
        )
        total_tokens = int(usage.get("total_tokens") or (prompt_tokens + completion_tokens))
        return prompt_tokens, completion_tokens, total_tokens
    metadata = getattr(response, "response_metadata", None)
    if isinstance(metadata, dict):
        usage = metadata.get("token_usage") or metadata.get("usage")
        if isinstance(usage, dict):
            prompt_tokens = int(
                usage.get("prompt_tokens") or usage.get("input_tokens") or 0
            )
            completion_tokens = int(
                usage.get("completion_tokens") or usage.get("output_tokens") or 0
            )
            total_tokens = int(
                usage.get("total_tokens") or (prompt_tokens + completion_tokens)
            )
            return prompt_tokens, completion_tokens, total_tokens
    return 0, 0, 0


def _score_to_int(value: object) -> int | None:
    if value is None:
        return None
    if isinstance(value, (int, float)):
        return max(0, min(10, int(float(value))))
    text = str(value).strip()
    if not text:
        return None
    match = re.search(r"-?\d+(\.\d+)?", text)
    if not match:
        return None
    return max(0, min(10, int(float(match.group(0)))))


def _fallback_relevance_score(question: str, content: str) -> int:
    question_tokens = set(re.findall(r"[a-z0-9_]+", question.lower()))
    if not question_tokens:
        return 0
    content_tokens = set(re.findall(r"[a-z0-9_]+", content.lower()))
    if not content_tokens:
        return 0
    overlap = len(question_tokens.intersection(content_tokens))
    ratio = overlap / max(1, len(question_tokens))
    return max(0, min(10, int(round(ratio * 10))))


def _cpu_rank_documents(question: str, docs: list[Document]) -> tuple[list[Document], list[int]]:
    question_tokens = set(re.findall(r"[a-z0-9_]+", str(question or "").lower()))
    section_targets = retrieval._query_section_targets(question)
    scored: list[tuple[Document, float]] = []
    for index, doc in enumerate(docs):
        metadata = doc.metadata if isinstance(doc.metadata, dict) else {}
        section_text = str(metadata.get("section") or metadata.get("section_path") or "")
        title_text = str(metadata.get("title") or metadata.get("file_name") or "")
        meta_text = f"{section_text} {title_text}".strip().lower()
        meta_tokens = set(re.findall(r"[a-z0-9_]+", meta_text))
        content_score = float(_fallback_relevance_score(question, _bounded_text(doc.page_content, 1200)))
        meta_overlap = float(len(question_tokens.intersection(meta_tokens)))
        section_bonus = 0.0
        if section_targets:
            normalized_section = retrieval._normalize_section_label(section_text)
            section_bonus = 6.0 * retrieval._section_target_match_score(normalized_section, section_targets)
        score = content_score + (2.0 * meta_overlap) + section_bonus - (0.01 * float(index))
        scored.append((doc, score))
    scored.sort(key=lambda item: item[1], reverse=True)
    ranked_docs = [doc for doc, _ in scored[:RERANKED_DOCS]]
    ranked_scores = [max(0, min(10, int(round(score)))) for _, score in scored[:RERANKED_DOCS]]
    return ranked_docs, ranked_scores


def _remote_rerank_documents(
    question: str,
    docs: list[Document],
    policy: dict[str, Any],
) -> tuple[list[Document], list[float]]:
    service_url = str(policy.get("service_url") or "").strip()
    if not service_url:
        raise RuntimeError("rerank service url is not configured")
    timeout_seconds = max(0.1, float(policy.get("service_timeout_ms", 1200)) / 1000.0)
    payload_docs = []
    for index, doc in enumerate(docs):
        metadata = doc.metadata if isinstance(doc.metadata, dict) else {}
        payload_docs.append(
            {
                "idx": index,
                "text": _bounded_text(str(doc.page_content or ""), 1200),
                "metadata": {
                    "document_id": str(metadata.get("document_id") or ""),
                    "document_version_id": str(metadata.get("document_version_id") or ""),
                    "section": str(metadata.get("section") or ""),
                    "title": str(metadata.get("title") or metadata.get("file_name") or ""),
                    "content_family": str(metadata.get("content_family") or ""),
                },
            }
        )
    body = json.dumps(
        {"query": str(question or ""), "documents": payload_docs, "top_k": int(policy.get("result_docs") or RERANKED_DOCS)},
        ensure_ascii=True,
    ).encode("utf-8")
    request = urllib.request.Request(
        service_url,
        data=body,
        headers={"Content-Type": "application/json"},
        method="POST",
    )
    with urllib.request.urlopen(request, timeout=timeout_seconds) as response:
        raw = response.read()
    payload = json.loads(raw.decode("utf-8"))
    ranked_items = payload.get("ranked") if isinstance(payload, dict) else None
    if not isinstance(ranked_items, list):
        raise RuntimeError("rerank service response missing 'ranked' list")
    ranked_docs: list[Document] = []
    scores: list[float] = []
    used = set()
    for item in ranked_items:
        if not isinstance(item, dict):
            continue
        try:
            idx = int(item.get("idx"))
        except (TypeError, ValueError):
            continue
        if idx < 0 or idx >= len(docs) or idx in used:
            continue
        used.add(idx)
        ranked_docs.append(docs[idx])
        try:
            score = float(item.get("score", 0.0))
        except (TypeError, ValueError):
            score = 0.0
        scores.append(max(0.0, min(1.0, _normalize_rerank_score(score))))
    if not ranked_docs:
        raise RuntimeError("rerank service returned no usable ranked items")
    return ranked_docs, scores


def _pack_context_blocks(
    retrieved_docs: list[Document],
    context_query: str,
    policy: dict[str, Any],
) -> tuple[str, dict[str, Any]]:
    strategy = str(policy.get("strategy", "section_stitch") or "section_stitch")
    context_docs_limit = int(policy.get("max_docs", CONTEXT_DOCS) or CONTEXT_DOCS)
    max_doc_chars = int(policy.get("max_doc_chars", MAX_CONTEXT_DOC_CHARS) or MAX_CONTEXT_DOC_CHARS)
    context_docs_limit = max(1, min(context_docs_limit, 12))
    max_doc_chars = max(256, min(max_doc_chars, 12000))
    # Dynamic context boost: the default ~2000-char per-doc budget runs
    # `_query_focused_excerpt` and keeps a 2000-char window around an
    # anchor token. That truncates the tail of long lists and slices off
    # the back half of any section the user explicitly asks about.
    # Boost the per-doc char cap (so the full parent body fits) and the
    # doc count (so multi-section enumerations stay together) when the
    # query shape calls for it:
    #   - list-shape: "give me all X", "list every Y", "compare A and B"
    #   - section-target: query maps to a specific section name (the
    #     user is asking ABOUT that section, so send its full body)
    # Request-scoped only — affects this one generation call, not the
    # global config. No file-specific or section-name hardcoding.
    list_shape_boost = _is_list_shape_query(context_query)
    section_target_boost = bool(retrieval._query_section_targets(context_query))
    if list_shape_boost or section_target_boost:
        context_docs_limit = max(context_docs_limit, 8)
        max_doc_chars = max(max_doc_chars, 6000)
    # Numbered-list passthrough: when ANY retrieved parent is a numbered
    # list (references, bibliography, FAQ, numbered procedure...), the
    # 6000-char per-doc cap can still clip the tail. Bump the per-doc cap
    # to fit the largest such parent so the LLM sees every entry. Detected
    # purely from the doc content shape — no section-name or filename
    # heuristic — so it generalizes to any list-structured section.
    list_doc_lengths = [
        len(str(d.page_content or ""))
        for d in retrieved_docs[: max(context_docs_limit, 1)]
        if _looks_like_numbered_list(str(d.page_content or ""))
    ]
    if list_doc_lengths:
        max_doc_chars = max(max_doc_chars, min(max(list_doc_lengths) + 256, 12000))
    docs = list(retrieved_docs[:context_docs_limit])
    if not docs:
        return "", {"strategy": strategy, "selected_docs": 0, "char_count": 0, "source_composition": {}}
    source_comp: dict[str, int] = {}
    for doc in docs:
        metadata = doc.metadata if isinstance(doc.metadata, dict) else {}
        family = str(metadata.get("content_family") or "unknown").strip().lower() or "unknown"
        source_comp[family] = int(source_comp.get(family, 0)) + 1

    formatted_contexts: list[str] = []
    if strategy == "flat_topk":
        for i, doc in enumerate(docs, start=1):
            metadata = doc.metadata if isinstance(doc.metadata, dict) else {}
            snippet = _query_focused_excerpt(doc.page_content, context_query, max_doc_chars)
            if not snippet:
                continue
            title = str(metadata.get("title") or "Unknown document")
            section_name = str(metadata.get("section") or "main")
            formatted_contexts.append(f"[Document {i}] (Title: {title} | Section: {section_name}):\n{snippet}")
    else:
        stitched_blocks: dict[str, list[tuple[int, Document]]] = {}
        for index, doc in enumerate(docs):
            metadata = doc.metadata if isinstance(doc.metadata, dict) else {}
            doc_version_id = metadata.get("document_version_id") or metadata.get("document_id") or "unknown"
            section = metadata.get("section", "main")
            group_key = f"{doc_version_id}|{section}"
            stitched_blocks.setdefault(group_key, []).append((index + 1, doc))
        for _group_key, items in stitched_blocks.items():
            items.sort(key=lambda x: x[1].metadata.get("parent_index", 0))
            block_parts = []
            doc_refs = []
            for orig_idx, doc in items:
                excerpt = _query_focused_excerpt(doc.page_content, context_query, max_doc_chars)
                if excerpt:
                    block_parts.append(excerpt)
                    doc_refs.append(str(orig_idx))
            if not block_parts:
                continue
            source_title = str(items[0][1].metadata.get("title", "Unknown document"))
            section_name = str(items[0][1].metadata.get("section", "main"))
            formatted_contexts.append(
                f"[Document {', '.join(doc_refs)}] (Title: {source_title} | Section: {section_name}):\n"
                + "\n...\n".join(block_parts)
            )
    context = "\n\n".join(formatted_contexts)
    if not context:
        fallback_blocks = []
        for i, doc in enumerate(docs, start=1):
            snippet = _bounded_text(str(doc.page_content or ""), max_doc_chars).strip()
            if snippet:
                fallback_blocks.append(f"[Document {i}]:\n{snippet}")
        context = "\n\n".join(fallback_blocks)
    return context, {
        "strategy": strategy,
        "selected_docs": len(docs),
        "char_count": len(context),
        "source_composition": source_comp,
        "list_shape_boost": bool(list_shape_boost),
        "section_target_boost": bool(section_target_boost),
        "max_doc_chars": int(max_doc_chars),
        "context_docs_limit": int(context_docs_limit),
    }


def _recall_at_k(ranked_ids: list[str], relevant_ids: set[str], k: int) -> float:
    if not relevant_ids or k <= 0:
        return 0.0
    top = ranked_ids[:k]
    hits = len([item for item in top if item in relevant_ids])
    return float(hits) / float(len(relevant_ids))


def _ndcg_at_k(ranked_ids: list[str], relevant_ids: set[str], k: int) -> float:
    if not relevant_ids or k <= 0:
        return 0.0
    import math
    dcg = 0.0
    for idx, item in enumerate(ranked_ids[:k], start=1):
        rel = 1.0 if item in relevant_ids else 0.0
        if rel > 0:
            dcg += rel / math.log2(float(idx + 1))
    ideal_hits = min(k, len(relevant_ids))
    idcg = sum((1.0 / math.log2(float(i + 1))) for i in range(1, ideal_hits + 1))
    if idcg <= 0:
        return 0.0
    return dcg / idcg


def run_rerank_quality_benchmark(cases: list[dict], k: int = 5) -> dict[str, Any]:
    k = max(1, min(int(k or 5), 20))
    thresholds = {
        "min_recall_at_k_delta": 0.0,
        "min_ndcg_at_k_delta": 0.0,
        "min_groundedness_delta": -0.05,
        "min_citation_accuracy_delta": 0.0,
    }
    enabled_metrics = {"recall_at_k": 0.0, "ndcg_at_k": 0.0, "groundedness": 0.0, "citation_accuracy": 0.0}
    disabled_metrics = {"recall_at_k": 0.0, "ndcg_at_k": 0.0, "groundedness": 0.0, "citation_accuracy": 0.0}
    total = 0
    for item in cases:
        if not isinstance(item, dict):
            continue
        relevant_ids = {str(x) for x in (item.get("relevant_ids") or []) if str(x)}
        if not relevant_ids:
            continue
        enabled_ranked = [str(x) for x in (item.get("enabled_ranked_ids") or []) if str(x)]
        disabled_ranked = [str(x) for x in (item.get("disabled_ranked_ids") or []) if str(x)]
        enabled_metrics["recall_at_k"] += _recall_at_k(enabled_ranked, relevant_ids, k)
        enabled_metrics["ndcg_at_k"] += _ndcg_at_k(enabled_ranked, relevant_ids, k)
        disabled_metrics["recall_at_k"] += _recall_at_k(disabled_ranked, relevant_ids, k)
        disabled_metrics["ndcg_at_k"] += _ndcg_at_k(disabled_ranked, relevant_ids, k)
        enabled_metrics["groundedness"] += float(item.get("enabled_groundedness", 0.0) or 0.0)
        disabled_metrics["groundedness"] += float(item.get("disabled_groundedness", 0.0) or 0.0)
        enabled_metrics["citation_accuracy"] += float(item.get("enabled_citation_accuracy", 0.0) or 0.0)
        disabled_metrics["citation_accuracy"] += float(item.get("disabled_citation_accuracy", 0.0) or 0.0)
        total += 1
    if total <= 0:
        return {"total_cases": 0, "thresholds": thresholds, "release_gate_passed": False, "errors": ["no_valid_cases"]}
    for key in enabled_metrics:
        enabled_metrics[key] = round(float(enabled_metrics[key]) / float(total), 4)
        disabled_metrics[key] = round(float(disabled_metrics[key]) / float(total), 4)
    deltas = {
        "recall_at_k_delta": round(enabled_metrics["recall_at_k"] - disabled_metrics["recall_at_k"], 4),
        "ndcg_at_k_delta": round(enabled_metrics["ndcg_at_k"] - disabled_metrics["ndcg_at_k"], 4),
        "groundedness_delta": round(enabled_metrics["groundedness"] - disabled_metrics["groundedness"], 4),
        "citation_accuracy_delta": round(
            enabled_metrics["citation_accuracy"] - disabled_metrics["citation_accuracy"],
            4,
        ),
    }
    release_gate_passed = (
        deltas["recall_at_k_delta"] >= thresholds["min_recall_at_k_delta"]
        and deltas["ndcg_at_k_delta"] >= thresholds["min_ndcg_at_k_delta"]
        and deltas["groundedness_delta"] >= thresholds["min_groundedness_delta"]
        and deltas["citation_accuracy_delta"] >= thresholds["min_citation_accuracy_delta"]
    )
    return {
        "total_cases": total,
        "k": k,
        "enabled": enabled_metrics,
        "disabled": disabled_metrics,
        "deltas": deltas,
        "thresholds": thresholds,
        "release_gate_passed": bool(release_gate_passed),
    }


def _message_text(response: Any) -> str:
    content = getattr(response, "content", "")
    if isinstance(content, str):
        return content.strip()
    return str(content).strip()


def _is_generic_privacy_refusal(text: str) -> bool:
    normalized = str(text or "").strip().lower()
    if not normalized:
        return False
    return any(re.search(pattern, normalized) for pattern in _GENERIC_PRIVACY_REFUSAL_PATTERNS)


def _extract_run_metadata(config: RunnableConfig):
    if not isinstance(config, dict):
        return None, None
    configurable = config.get("configurable") or {}
    metadata = config.get("metadata") or {}
    thread_id = (
        configurable.get("thread_id")
        or metadata.get("thread_id")
        or config.get("thread_id")
    )
    run_id = (
        config.get("run_id")
        or configurable.get("run_id")
        or metadata.get("run_id")
    )
    if not isinstance(thread_id, str) or not thread_id.strip():
        thread_id = None
    if not isinstance(run_id, str) or not run_id.strip():
        run_id = None
    return thread_id, run_id

def _grounded_fallback_answer(question: str, docs: list[Document]) -> str | None:
    if not docs:
        return None
    scored: list[tuple[int, int, Document]] = []
    for idx, doc in enumerate(docs, start=1):
        text = _bounded_text(str(doc.page_content or ""), MAX_CONTEXT_DOC_CHARS * 2)
        score = _fallback_relevance_score(question, text)
        scored.append((score, idx, doc))
    scored.sort(key=lambda item: item[0], reverse=True)
    best_score, best_idx, best_doc = scored[0]
    if best_score <= 0:
        return None
    snippet = _query_focused_excerpt(str(best_doc.page_content or ""), question, 700).strip()
    if not snippet:
        return None
    return f"{snippet} [Document {best_idx}]"


def _answer_covers_requested_citations(question: str, answer_text: str) -> bool:
    refs = retrieval._extract_citation_references(question)
    if not refs:
        return True
    answer = str(answer_text or "")
    if not answer.strip():
        return False
    for ref in refs:
        if re.search(rf"\[{re.escape(ref)}\]", answer):
            continue
        return False
    return True


def _citation_targeted_fallback_answer(question: str, docs: list[Document]) -> str | None:
    refs = retrieval._extract_citation_references(question)
    if not refs or not docs:
        return None
    for idx, doc in enumerate(docs, start=1):
        text = str(doc.page_content or "")
        if not text.strip():
            continue
        for ref in refs:
            if not re.search(rf"\[{re.escape(ref)}\]", text):
                continue
            snippet = _query_focused_excerpt(text, f"[{ref}]", 800).strip()
            if snippet:
                return f"{snippet} [Document {idx}]"
    return None


def _citation_db_fallback_answer(question: str, config: RunnableConfig) -> str | None:
    refs = retrieval._extract_citation_references(question)
    if not refs:
        return None
    config_obj = Configuration.from_runnable_config(config)
    asks_reference_details = "reference" in str(question or "").lower()
    db = SessionLocal()
    try:
        for ref in refs:
            pattern = f"%[{ref}]%"
            query = (
                db.query(ChildNode)
                .join(DocumentVersion, ChildNode.document_version_id == DocumentVersion.id)
                .filter(
                    ChildNode.tenant_id == str(config_obj.user_id or ""),
                    DocumentVersion.validation_passed.is_(True),
                    DocumentVersion.soft_deleted.is_(False),
                    ChildNode.keyword_text.ilike(pattern),
                )
            )
            candidates = query.limit(20).all()
            if not candidates:
                continue
            best_node = None
            best_score = -1.0
            for node in candidates:
                text = str(node.keyword_text or "")
                if not text.strip():
                    continue
                score = 0.0
                citation_match = re.search(rf"\[{re.escape(ref)}\]", text)
                citation_pos = citation_match.start() if citation_match else -1
                citation_window = text[citation_pos:citation_pos + 220] if citation_pos >= 0 else ""
                if re.search(rf"(?im)^\s*\[{re.escape(ref)}\]\s+", text):
                    score += 3.0
                if citation_match:
                    score += 2.0
                    score += max(0.0, 1.0 - (citation_pos / 500.0))
                if "references" in text.lower():
                    score += 0.5
                if asks_reference_details:
                    if re.search(rf"\[{re.escape(ref)}\]\s+[A-Z][^,]+,\s+[A-Z]\.", citation_window):
                        score += 2.5
                    if "et al." in citation_window.lower():
                        score += 1.0
                    if re.search(r"\((19|20)\d{2}\)", citation_window):
                        score += 0.8
                    if any(token in text.lower() for token in ("datasets", "benchmarks", "story cloze", "task", "mmlu", "glue")):
                        score -= 1.6
                if score > best_score:
                    best_score = score
                    best_node = node
            if best_node is None:
                continue
            snippet = _query_focused_excerpt(str(best_node.keyword_text or ""), f"[{ref}]", 900).strip()
            if snippet:
                return snippet
    finally:
        db.close()
    return None


def _recover_answer_for_query(
    question: str,
    current_answer: str,
    retrieved_docs: list[Document],
    config: RunnableConfig,
) -> str | None:
    if not _answer_covers_requested_citations(question, current_answer):
        citation_grounded = _citation_targeted_fallback_answer(question, retrieved_docs)
        if citation_grounded:
            return citation_grounded
        citation_db_grounded = _citation_db_fallback_answer(question, config)
        if citation_db_grounded:
            return citation_db_grounded
    if not _answer_meets_query_focus(question, current_answer):
        focused_grounded = _generic_db_focused_fallback_answer(question, config)
        if focused_grounded:
            return focused_grounded
        focused_doc_grounded = _generic_focused_fallback_answer(question, retrieved_docs)
        if focused_doc_grounded:
            return focused_doc_grounded
    return None


def _extract_answer_citations(answer_text: str) -> list[str]:
    text = str(answer_text or "").strip()
    if not text:
        return []
    refs = re.findall(r"\[Document\s+\d+(?:\s*,\s*\d+)*\]", text, flags=re.IGNORECASE)
    return refs


def _token_overlap_count(left: str, right: str) -> int:
    left_tokens = set(re.findall(r"[a-z0-9_]+", str(left or "").lower()))
    right_tokens = set(re.findall(r"[a-z0-9_]+", str(right or "").lower()))
    if not left_tokens or not right_tokens:
        return 0
    return len(left_tokens.intersection(right_tokens))


def _answer_meets_grounding_policy(answer_text: str, context_text: str, settings) -> bool:
    normalized_answer = str(answer_text or "").strip()
    if not normalized_answer:
        return False
    # Allow explicit uncertainty responses without forcing citation checks.
    if "i could not find the answer in the provided documents" in normalized_answer.lower():
        return True
    require_citations = bool(getattr(settings, "ENTERPRISE_REQUIRE_CITATIONS", True))
    min_citations = int(getattr(settings, "ENTERPRISE_MIN_CITATIONS", 1) or 1)
    min_overlap = int(getattr(settings, "ENTERPRISE_GROUNDEDNESS_MIN_TOKEN_OVERLAP", 2) or 2)
    citations = _extract_answer_citations(normalized_answer)
    if require_citations and len(citations) < max(1, min_citations):
        return False
    if _token_overlap_count(normalized_answer, context_text) < max(1, min_overlap):
        return False
    return True

def _resolve_usage_model(db):
    setting = (
        db.execute(select(Setting).order_by(desc(Setting.created_at)).limit(1))
        .scalars()
        .first()
    )
    if not setting or not isinstance(setting.model_config, dict):
        return None, None
    model_id = setting.model_config.get("chat_model_id")
    provider_id = setting.model_config.get("chat_provider_id")
    if not isinstance(model_id, str) or not model_id.strip():
        return None, None
    if not isinstance(provider_id, str) or not provider_id.strip():
        return None, None
    model = (
        db.execute(select(LLMModel).where(LLMModel.id == model_id))
        .scalars()
        .first()
    )
    if not model:
        return None, None
    return model, provider_id

def _log_usage(request_type: str, response, config: RunnableConfig):
    config_obj = Configuration.from_runnable_config(config)
    db = SessionLocal()
    try:
        model, provider_id = _resolve_usage_model(db)
        if not model or not provider_id:
            return
        prompt_tokens, completion_tokens, total_tokens = _extract_usage_tokens(response)
        thread_id, run_id = _extract_run_metadata(config)
        cost = None
        if model.input_cost is not None and model.output_cost is not None:
            cost = (
                (prompt_tokens * model.input_cost)
                + (completion_tokens * model.output_cost)
            ) / 1_000_000
        entry = UsageLog(
            user_id=config_obj.user_id,
            thread_id=thread_id,
            run_id=run_id,
            provider_id=provider_id,
            model_id=model.id,
            request_type=request_type,
            prompt_tokens=prompt_tokens,
            completion_tokens=completion_tokens,
            total_tokens=total_tokens,
            cost=cost,
        )
        db.add(entry)
        db.commit()
    except Exception:
        db.rollback()
        logger.warning("Usage logging failed for request_type=%s", request_type, exc_info=True)
    finally:
        db.close()

async def _astream_collect_response(chain, inputs, config: RunnableConfig):
    response = None
    usage_response = None
    async for chunk in chain.astream(inputs, config):
        response = chunk if response is None else response + chunk
        prompt_tokens, completion_tokens, total_tokens = _extract_usage_tokens(chunk)
        if prompt_tokens or completion_tokens or total_tokens:
            usage_response = chunk
    if response is None:
        response = await chain.ainvoke(inputs, config)
    raw_response = response
    response = _finalize_stream_message(response)
    usage_response = usage_response or raw_response
    return response, usage_response


# ============================================================
# ORCHESTRATION LAYERS
# ============================================================

async def context_layer(state: GraphState, config: RunnableConfig):
    stream_writer = get_stream_writer()
    question = _latest_question_text(state)
    config_obj = Configuration.from_runnable_config(config)
    _emit_progress(stream_writer, {
        "event": "pipeline_progress",
        "active_node": "context_layer",
    })
    return {
        "user_query": question,
        "active_node": "context_layer",
        "queries": [],
        "rewritten_question": "",
        "retrieved_docs": [],
        "doc_scores": [],
        "retrieved_count": 0,
        "reranked_count": 0,
        "rerank_metadata": {},
        "context_packing_metadata": {},
        "stage_metrics": {},
        "validation_status": "pending",
        "validation_notes": [],
        "response_mode": "chat",
        "execution_path": "chat",
        "tool_registry_snapshot": {},
        "selected_tool_categories": [],
        "selected_tool_category": "",
        "task_plan": [],
        "intent": "chat",
        "entities": [],
        "should_continue": "retrieve" if _needs_retrieval_by_heuristic(question, config_obj) else "chat",
    }


async def llm_understanding(state: GraphState, config: RunnableConfig):
    stream_writer = get_stream_writer()
    question = state.get("user_query") or _latest_question_text(state)
    _emit_progress(stream_writer, {
        "event": "pipeline_progress",
        "active_node": "llm_understanding",
    })

    route_state = await route_query(state, config)

    entities: List[str] = []
    seen = set()
    for token in re.findall(r"\b[A-Z][a-zA-Z0-9_\-]{1,}\b", question or ""):
        key = token.lower()
        if key in seen:
            continue
        seen.add(key)
        entities.append(token)
        if len(entities) >= 8:
            break

    intent = "retrieval" if route_state.get("should_continue") == "retrieve" else "chat"
    return {
        **route_state,
        "intent": intent,
        "entities": entities,
        "user_query": question,
        "active_node": "llm_understanding",
    }


async def dynamic_task_planner(state: GraphState, config: RunnableConfig):
    stream_writer = get_stream_writer()
    _emit_progress(stream_writer, {
        "event": "pipeline_progress",
        "active_node": "dynamic_task_planner",
    })

    retrieve_mode = state.get("should_continue") == "retrieve"
    if retrieve_mode:
        task_plan = [
            "retrieval_tools_rag",
            "validate_safety",
            "compose_response",
        ]
        categories = ["retrieval"]
    else:
        task_plan = ["compose_chat_response"]
        categories = []

    return {
        "task_plan": task_plan,
        "selected_tool_categories": categories,
        "selected_tool_category": "",
        "active_node": "dynamic_task_planner",
    }


async def tool_registry_layer(state: GraphState, config: RunnableConfig):
    stream_writer = get_stream_writer()
    _emit_progress(stream_writer, {
        "event": "pipeline_progress",
        "active_node": "tool_registry",
    })

    registry = {
        # Existing full RAG stack sits in the retrieval category.
        "retrieval": [
            "rewrite_question",
            "query_generation",
            "hybrid_vector_bm25",
            "acl_filtering",
            "dedupe",
            "reranker",
            "context_packing",
            "grounded_answering",
        ],
        # Basic placeholders for future implementation.
        "action": ["future_action_tool_stub"],
        "computation": ["future_computation_tool_stub"],
        "transformation": ["future_transformation_tool_stub"],
    }
    selected = [
        category for category in state.get("selected_tool_categories", [])
        if category in registry
    ]
    return {
        "tool_registry_snapshot": registry,
        "selected_tool_categories": selected,
        "active_node": "tool_registry",
    }


async def execution_engine(state: GraphState, config: RunnableConfig):
    stream_writer = get_stream_writer()
    execution_path = "tool_layer" if state.get("should_continue") == "retrieve" else "chat_direct"
    _emit_progress(stream_writer, {
        "event": "pipeline_progress",
        "active_node": "execution_engine",
        "execution_path": execution_path,
    })
    return {
        "execution_path": execution_path,
        "active_node": "execution_engine",
    }


def execution_router(state: GraphState):
    return state.get("execution_path", "chat_direct")


async def tool_layer_dispatch(state: GraphState, config: RunnableConfig):
    stream_writer = get_stream_writer()
    selected = state.get("selected_tool_categories") or []
    if "retrieval" in selected:
        category = "retrieval"
    elif "action" in selected:
        category = "action"
    elif "computation" in selected:
        category = "computation"
    elif "transformation" in selected:
        category = "transformation"
    else:
        category = "retrieval"
    _emit_progress(stream_writer, {
        "event": "pipeline_progress",
        "active_node": "tool_layer_dispatch",
        "selected_tool_category": category,
    })
    return {
        "selected_tool_category": category,
        "active_node": "tool_layer_dispatch",
    }


def tool_layer_router(state: GraphState):
    category = state.get("selected_tool_category") or "retrieval"
    if category not in {"retrieval", "action", "computation", "transformation"}:
        return "retrieval"
    return category


async def retrieval_tools_rag(state: GraphState, config: RunnableConfig):
    stream_writer = get_stream_writer()
    _emit_progress(stream_writer, {
        "event": "pipeline_progress",
        "active_node": "retrieval_tools_rag",
        "tool_category": "retrieval",
    })
    return {
        "active_node": "retrieval_tools_rag",
    }


async def action_tools_basic(state: GraphState, config: RunnableConfig):
    stream_writer = get_stream_writer()
    _emit_progress(stream_writer, {
        "event": "pipeline_progress",
        "active_node": "action_tools_basic",
        "tool_category": "action",
        "status": "placeholder",
    })
    return {
        "active_node": "action_tools_basic",
    }


async def computation_tools_basic(state: GraphState, config: RunnableConfig):
    stream_writer = get_stream_writer()
    _emit_progress(stream_writer, {
        "event": "pipeline_progress",
        "active_node": "computation_tools_basic",
        "tool_category": "computation",
        "status": "placeholder",
    })
    return {
        "active_node": "computation_tools_basic",
    }


async def transformation_tools_basic(state: GraphState, config: RunnableConfig):
    stream_writer = get_stream_writer()
    _emit_progress(stream_writer, {
        "event": "pipeline_progress",
        "active_node": "transformation_tools_basic",
        "tool_category": "transformation",
        "status": "placeholder",
    })
    return {
        "active_node": "transformation_tools_basic",
    }


async def validation_safety_layer(state: GraphState, config: RunnableConfig):
    stream_writer = get_stream_writer()
    _emit_progress(stream_writer, {
        "event": "pipeline_progress",
        "active_node": "validation_safety",
    })

    notes: List[str] = []
    if state.get("execution_path") == "chat_direct":
        response_mode = "chat"
        status = "passed"
        notes.append("Chat-only request; tool validation skipped.")
    else:
        docs = state.get("retrieved_docs") or []
        scores = state.get("doc_scores") or []
        avg_score = sum(scores) / len(scores) if scores else 0
        if docs:
            response_mode = "generate"
            status = "passed"
            notes.append(f"Validated {len(docs)} retrieved documents.")
            notes.append(f"Average relevance score: {avg_score:.1f}/10.")
        else:
            response_mode = "fallback"
            status = "degraded"
            notes.append("No validated documents after retrieval/rerank.")

    return {
        "response_mode": response_mode,
        "validation_status": status,
        "validation_notes": notes,
        "active_node": "validation_safety",
    }


def response_mode_router(state: GraphState):
    return state.get("response_mode", "chat")


# ============================================================
# ROUTER
# ============================================================

async def route_query(state: GraphState, config: RunnableConfig):

    settings = get_settings()
    config_obj = Configuration.from_runnable_config(config)
    question = _latest_question_text(state)
    heuristic_retrieve = _needs_retrieval_by_heuristic(question, config_obj)

    optimizer_enabled = bool(getattr(settings, "ENTERPRISE_ENABLE_QUERY_OPTIMIZER", True))
    llm_router_enabled = bool(getattr(settings, "ENTERPRISE_ENABLE_LLM_ROUTER", False))
    aux_timeout_seconds = float(getattr(settings, "ENTERPRISE_AUX_LLM_TIMEOUT_SECONDS", 8) or 8)
    
    # Enterprise fast path: avoid auxiliary LLM routing unless explicitly enabled.
    if not optimizer_enabled or not llm_router_enabled or _is_document_name_query(question):
        decision = "retrieve" if heuristic_retrieve else "chat"
    else:
        prompt = ChatPromptTemplate.from_messages([
            ("system",
             "Decide if the question needs retrieval.\n"
             "Return only: retrieve OR chat"),
            ("human", "{question}")
        ])

        model = load_chat_model(config_obj.query_model)
        parser = StrOutputParser()

        try:
            response = await _ainvoke_with_timeout(
                prompt | model,
                {"question": question},
                config,
                aux_timeout_seconds,
            )
            _log_usage(REQUEST_TYPE_ROUTE_QUERY, response, config)
            decision = parser.invoke(response).strip().lower()
        except Exception:
            logger.warning("Route decision failed, using heuristic fallback", exc_info=True)
            decision = "retrieve" if heuristic_retrieve else "chat"

        if decision not in ["retrieve", "chat"]:
            decision = "retrieve" if heuristic_retrieve else "chat"
        if decision == "chat" and heuristic_retrieve:
            decision = "retrieve"

    return {
        "should_continue": decision,
        "active_node": "route_query",
        "queries": [],
        "rewritten_question": "",
        "retrieved_docs": [],
        "doc_scores": [],
        "retrieved_count": 0,
        "reranked_count": 0,
        "rerank_metadata": {},
        "context_packing_metadata": {},
        "stage_metrics": {},
    }


# ============================================================
# MULTI QUERY GENERATION
# ============================================================

async def generate_queries(state: GraphState, config: RunnableConfig):
    stage_started_at = _stage_start()
    settings = get_settings()
    config_obj = Configuration.from_runnable_config(config)
    stream_writer = get_stream_writer()
    user_query = str(state.get("user_query") or _latest_question_text(state) or "").strip()
    retrieval_question = _question_for_retrieval(state)
    question = retrieval_question or user_query
    planning_policy = _query_planning_policy(config, settings)
    total_query_count = _effective_query_count(question, QUERY_COUNT, settings)
    if planning_policy["max_queries"] is not None:
        total_query_count = min(total_query_count, int(planning_policy["max_queries"]))
    _emit_progress(stream_writer, {
        "event": "pipeline_progress",
        "active_node": "generate_queries",
        "generated_query_count": 0,
        "query_generation_total": total_query_count
    })

    queries: List[str] = []
    seen_queries = set()

    if not question:
        return {
            "queries": [],
            "stage_metrics": _stage_metric_payload(
                state,
                "query_generation",
                stage_started_at,
                outcome="empty_query",
                generated_count=0,
            ),
            "active_node": "generate_queries"
        }

    optimizer_enabled = bool(getattr(settings, "ENTERPRISE_ENABLE_QUERY_OPTIMIZER", True))
    llm_query_expansion_enabled = bool(getattr(settings, "ENTERPRISE_ENABLE_LLM_QUERY_EXPANSION", False))
    auto_rewrite_underspecified = bool(
        getattr(settings, "ENTERPRISE_AUTO_LLM_REWRITE_UNDERSPECIFIED", True)
    )
    aux_timeout_seconds = float(getattr(settings, "ENTERPRISE_AUX_LLM_TIMEOUT_SECONDS", 8) or 8)
    if not planning_policy["enabled"]:
        single_query = _normalize_query(question) or question
        generated = [single_query] if single_query else []
        return {
            "queries": generated,
            "stage_metrics": _stage_metric_payload(
                state,
                "query_generation",
                stage_started_at,
                outcome="policy_disabled",
                generated_count=len(generated),
            ),
            "active_node": "generate_queries"
        }
    # Underspecified queries (e.g. "what is amin sharif language & interest") lose
    # most recall to the AND-tsquery in BM25 — trigger LLM rewrite even when the
    # global expansion flag is off, unless the operator explicitly opted out.
    underspecified = auto_rewrite_underspecified and _is_underspecified_query(question)
    use_llm_expansion = (
        optimizer_enabled
        and not planning_policy["deterministic_only"]
        and (llm_query_expansion_enabled or underspecified)
    )
    if not use_llm_expansion:
        generated = _build_deterministic_queries(question, total_query_count)
        return {
            "queries": generated,
            "stage_metrics": _stage_metric_payload(
                state,
                "query_generation",
                stage_started_at,
                outcome="deterministic",
                generated_count=len(generated),
            ),
            "active_node": "generate_queries"
        }

    prompt = ChatPromptTemplate.from_messages([
        ("system",
         "Rewrite the user's question into exactly {query_count} short retrieval queries "
         "for a hybrid keyword+vector search over an internal document corpus.\n\n"
         "Guidelines:\n"
         "- Preserve all proper nouns (people, products, projects) exactly as written.\n"
         "- If the question is short or ambiguous, infer likely subjects and expand "
         "domain synonyms (for example 'language' -> 'spoken language, programming language'; "
         "'interest' -> 'interests, hobbies, areas of focus').\n"
         "- Produce diverse angles: one keyword-dense variant, one natural-language variant, "
         "and at least one hypothetical factual sentence that would plausibly appear in a "
         "relevant document (HyDE-style).\n"
         "- Do not invent facts, dates, or entity attributes that were not in the question.\n"
         "- Return exactly one query per line. No numbering, no quotes, no markup."),
        ("human", "Question: {question}")
    ])
    model = load_chat_model(config_obj.query_model)
    parser = StrOutputParser()

    normalized_human_query = _normalize_query(user_query or question)
    if normalized_human_query:
        seen_queries.add(normalized_human_query.lower())
        queries.append(normalized_human_query)

    try:
        response = await _ainvoke_with_timeout(
            prompt | model,
            {
                "question": question,
                "query_count": total_query_count
            },
            config,
            aux_timeout_seconds,
        )
        _log_usage(REQUEST_TYPE_GENERATE_QUERIES, response, config)
        parsed_queries_text = parser.invoke(response)
        candidate_queries = [
            line.strip()
            for line in parsed_queries_text.splitlines()
            if line.strip()
        ]
    except Exception:
        logger.warning("Query generation failed, using original question", exc_info=True)
        candidate_queries = [question]

    for candidate in candidate_queries:
        normalized_query = _normalize_query(candidate)
        if not normalized_query:
            continue
        dedupe_key = normalized_query.lower()
        if dedupe_key in seen_queries:
            continue
        seen_queries.add(dedupe_key)
        queries.append(normalized_query)
        _emit_progress(stream_writer, {
            "event": "pipeline_progress",
            "active_node": "generate_queries",
            "generated_query_count": max(len(queries) - 1, 0),
            "query_generation_total": total_query_count
        })
        if len(queries) >= total_query_count + 1:
            break

    if not queries:
        queries = [_normalize_query(user_query or question) or question]

    return {
        "queries": queries,
        "stage_metrics": _stage_metric_payload(
            state,
            "query_generation",
            stage_started_at,
            outcome="success",
            generated_count=len(queries),
        ),
        "active_node": "generate_queries"
    }


# ============================================================
# RETRIEVAL
# ============================================================

async def retrieve_documents(state: GraphState, config: RunnableConfig):

    all_docs: List[Document] = []
    all_vector_docs: List[Document] = []
    all_bm25_docs: List[Document] = []
    retrieval_started_at = time.perf_counter()
    settings = get_settings()
    planning_policy = _query_planning_policy(config, settings)
    latency_budget_ms = int(getattr(settings, "ENTERPRISE_RETRIEVAL_LATENCY_BUDGET_MS", 15000) or 15000)
    if planning_policy["latency_budget_ms"] is not None:
        latency_budget_ms = int(planning_policy["latency_budget_ms"])
    base_retrieval_max_concurrency = int(getattr(settings, "ENTERPRISE_RETRIEVAL_MAX_CONCURRENCY", 8) or 8)
    retrieval_query_timeout_seconds = float(
        getattr(settings, "ENTERPRISE_RETRIEVAL_QUERY_TIMEOUT_SECONDS", 8.0) or 8.0
    )
    retrieval_degraded = False
    stream_writer = get_stream_writer()
    queries = _queries(state)
    query_total = len(queries)
    _emit_progress(stream_writer, {
        "event": "pipeline_progress",
        "active_node": "retrieve",
        "retrieved_count": 0,
        "retrieval_phase": "preparing",
        "retrieval_query_index": 0,
        "retrieval_query_total": query_total
    })

    if not queries:
        fallback_query = _question_for_retrieval(state)
        queries = [fallback_query] if fallback_query else []
        query_total = len(queries)
    base_query = _question_for_retrieval(state)
    section_targets = list(retrieval._query_section_targets(base_query))
    if section_targets and planning_policy["section_expansion_enabled"]:
        expanded_queries: list[str] = []
        for target in section_targets:
            cleaned = str(target or "").strip()
            if not cleaned:
                continue
            expanded_queries.append(cleaned)
            expanded_queries.append(f"section {cleaned}")
        expanded_queries.extend(queries)
        deduped_queries: list[str] = []
        seen_queries: set[str] = set()
        for query_text in expanded_queries:
            normalized = str(query_text or "").strip()
            if not normalized:
                continue
            key = normalized.lower()
            if key in seen_queries:
                continue
            seen_queries.add(key)
            deduped_queries.append(normalized)
        queries = deduped_queries
        query_total = len(queries)
    base_max_queries = int(getattr(settings, "ENTERPRISE_MAX_QUERIES_PER_REQUEST", 6) or 6)
    base_max_queries = max(1, min(base_max_queries, 10))
    if planning_policy["max_queries"] is not None:
        base_max_queries = min(base_max_queries, int(planning_policy["max_queries"]))
    if queries:
        queries = queries[:base_max_queries]
        query_total = len(queries)
    optimized_query = base_query or ""
    optimizer_enabled = bool(getattr(settings, "ENTERPRISE_ENABLE_QUERY_OPTIMIZER", True))
    routing_enabled = bool(getattr(settings, "ENTERPRISE_QUERY_OPTIMIZER_ROUTING", True))
    query_intent = await _classify_query_intent_llm(state, config, optimized_query) if optimizer_enabled else "mixed"
    cache_enabled = bool(getattr(settings, "ENTERPRISE_QUERY_CACHE_ENABLED", True))
    cache_ttl = int(getattr(settings, "ENTERPRISE_QUERY_CACHE_TTL_SECONDS", 120) or 120)
    retrieval_mode = retrieval._resolve_retrieval_mode(config)
    runtime_config = _config_with_retrieval_overrides(config, optimized_query, retrieval_mode)
    apply_post_filters = retrieval.should_apply_post_retrieval_filters(runtime_config)
    config_obj_quota = Configuration.from_runnable_config(config)
    load_profile = _tenant_load_profile(str(config_obj_quota.user_id or ""), settings)
    load_scale = float(load_profile.get("scale_factor", 1.0) or 1.0)
    dynamic_max_queries = max(1, min(base_max_queries, int(round(base_max_queries * load_scale))))
    dynamic_retrieval_max_concurrency = max(
        2,
        min(base_retrieval_max_concurrency, int(round(base_retrieval_max_concurrency * load_scale))),
    )
    base_fanout_cap = int(getattr(settings, "ENTERPRISE_MAX_RETRIEVAL_FANOUT", 64) or 64)
    dynamic_fanout_cap = max(8, min(base_fanout_cap, int(round(base_fanout_cap * load_scale))))
    if queries:
        queries = queries[:dynamic_max_queries]
        query_total = len(queries)
    logger.info(
        "retrieval.query_plan tenant_id=%s enabled=%s deterministic_only=%s rewrite_enabled=%s section_expansion_enabled=%s max_queries=%s effective_query_total=%s latency_budget_ms=%s",
        str(config_obj_quota.user_id or ""),
        planning_policy["enabled"],
        planning_policy["deterministic_only"],
        planning_policy["rewrite_enabled"],
        planning_policy["section_expansion_enabled"],
        planning_policy["max_queries"],
        query_total,
        latency_budget_ms,
    )
    if routing_enabled and str(retrieval_mode) == "hybrid":
        if query_intent == "keyword":
            retrieval_mode = "sparse_only"
        elif query_intent == "semantic":
            retrieval_mode = "dense_only"

    # Inline filename scoping: if the question names a specific file (e.g.
    # "what is the conclusion of llm.pdf") and the user did NOT explicitly
    # pick files from the UI, resolve the mention(s) to document_ids and
    # inject them as selected_document_ids. Every retriever (dense + BM25)
    # and the post-filter already honor selected_document_ids, so this one
    # injection gives us inline scoping for free.
    #
    # We skip resolution when the UI already has an explicit selection —
    # that's the user's stated intent and inline mentions shouldn't silently
    # override or expand it. If the mentioned filename doesn't match any
    # document this tenant owns, we leave selection empty and let retrieval
    # fall back to the full corpus rather than returning nothing.
    cfg_for_selection = Configuration.from_runnable_config(runtime_config)
    if not cfg_for_selection.selected_document_ids:
        tenant_id_for_selection = str(cfg_for_selection.user_id or "").strip()
        resolved_doc_ids = _resolve_filename_selection(base_query, tenant_id_for_selection)
        if resolved_doc_ids:
            runtime_config = dict(runtime_config)
            configurable = dict(runtime_config.get("configurable") or {})
            configurable["selected_document_ids"] = resolved_doc_ids
            runtime_config["configurable"] = configurable
            logger.info(
                "retrieval.inline_filename_scope user_id=%s resolved_docs=%s query=%r",
                tenant_id_for_selection,
                resolved_doc_ids,
                base_query[:120],
            )

    cache_key = (
        f"ns={_cache_namespace(config)}"
        f"|pf={_cache_policy_fingerprint(config)}"
        f"|q={_latest_question_text(state)}"
        f"|mode={retrieval_mode}"
        f"|queries={','.join(sorted(queries))}"
    )
    citation_refs = retrieval._extract_citation_references(base_query)
    if citation_refs:
        runtime_cfg_obj = Configuration.from_runnable_config(runtime_config)
        if runtime_cfg_obj.selected_document_ids:
            runtime_config = dict(runtime_config)
            configurable = dict(runtime_config.get("configurable") or {})
            configurable["selected_document_ids"] = []
            runtime_config["configurable"] = configurable
            logger.info(
                "retrieval.citation_query_relaxed_selection user_id=%s refs=%s selected_docs=%s",
                str(config_obj_quota.user_id or ""),
                ",".join(citation_refs),
                len(runtime_cfg_obj.selected_document_ids),
            )
    daily_limit = int(getattr(settings, "ENTERPRISE_TENANT_MAX_DAILY_QUERIES", 0) or 0)
    if daily_limit > 0 and str(config_obj_quota.user_id or "").strip():
        quota_db = SessionLocal()
        try:
            today = datetime.now(timezone.utc).replace(hour=0, minute=0, second=0, microsecond=0)
            daily_count = (
                quota_db.execute(
                    select(func.count(RetrievalLog.id)).where(
                        RetrievalLog.tenant_id == config_obj_quota.user_id,
                        RetrievalLog.created_at >= today,
                    )
                ).scalar_one()
                or 0
            )
            if int(daily_count) >= daily_limit:
                return {
                    "retrieved_docs": [],
                    "retrieved_count": 0,
                    "stage_metrics": _stage_metric_payload(
                        state,
                        "retrieval",
                        retrieval_started_at,
                        outcome="quota_exceeded",
                    ),
                    "active_node": "retrieve_documents"
                }
        finally:
            quota_db.close()
    if cache_enabled and cache_ttl > 0:
        cached_docs = runtime_state_store.get_query_cache(cache_key)
        if cached_docs:
            return {
                "retrieved_docs": cached_docs[:MERGED_DOCS],
                "retrieved_count": min(len(cached_docs), MERGED_DOCS),
                "stage_metrics": _stage_metric_payload(
                    state,
                    "retrieval",
                    retrieval_started_at,
                    outcome="cache_hit",
                ),
                "active_node": "retrieve_documents"
            }
    # Instead of querying versions here, we'll get them from the context inside the retriever block
    with retrieval.make_hybrid_retrievers(runtime_config) as (vector_retriever, bm25_retriever, query_context):
        # Only block if truly no access AND no document selection AND not an explicit document-name query
        is_doc_selection = bool(query_context.selected_document_ids)
        is_doc_name_query = _is_document_name_query(base_query)
        if (not query_context.allowed_document_ids and not query_context.allowed_version_ids
                and not is_doc_selection and not is_doc_name_query):
            return {
                "retrieved_docs": [],
                "retrieved_count": 0,
                "stage_metrics": _stage_metric_payload(
                    state,
                    "retrieval",
                    retrieval_started_at,
                    outcome="no_eligible_documents",
                ),
                "active_node": "retrieve_documents"
            }

        _emit_progress(stream_writer, {
            "event": "pipeline_progress",
            "active_node": "retrieve",
            "retrieved_count": len(all_docs),
            "retrieval_phase": "searching_parallel",
            "retrieval_query_index": 0,
            "retrieval_query_total": query_total
        })

        vector_results_list = []
        dense_latency_ms = 0
        sparse_latency_ms = 0
        elapsed_ms = int((time.perf_counter() - retrieval_started_at) * 1000)
        if elapsed_ms > latency_budget_ms:
            # SLA guard: collapse to the strongest single query under budget pressure.
            queries = queries[:1] if queries else []
            query_total = len(queries)
            retrieval_degraded = True
        if retrieval_mode != "sparse_only":
            dense_started_at = time.perf_counter()
            vector_results_list = await _bounded_retriever_fanout(
                retriever=vector_retriever,
                queries=queries,
                config=config,
                max_concurrency=dynamic_retrieval_max_concurrency,
                per_query_timeout_seconds=retrieval_query_timeout_seconds,
            )
            dense_latency_ms = int((time.perf_counter() - dense_started_at) * 1000)

        bm25_results_list = []
        if bm25_retriever is not None and retrieval_mode != "dense_only":
            sparse_started_at = time.perf_counter()
            bm25_results_list = await _bounded_retriever_fanout(
                retriever=bm25_retriever,
                queries=queries,
                config=config,
                    max_concurrency=dynamic_retrieval_max_concurrency,
                per_query_timeout_seconds=retrieval_query_timeout_seconds,
            )
            sparse_latency_ms = int((time.perf_counter() - sparse_started_at) * 1000)

        for index, query in enumerate(queries):
            top_k = min(_adaptive_top_k(query), dynamic_fanout_cap)
            if retrieval_mode == "sparse_only":
                vector_docs = []
            else:
                v_res = vector_results_list[index]
                if isinstance(v_res, Exception):
                    if isinstance(v_res, (asyncio.TimeoutError, TimeoutError)):
                        logger.warning("Vector retrieval TIMED OUT for query index=%s. This can happen if the embedding model needs to be downloaded or if the vector store is under heavy load.", index)
                    else:
                        logger.warning("Vector retrieval failed for query index=%s", index, exc_info=v_res)
                    vector_docs = []
                    retrieval_degraded = True
                else:
                    vector_docs = v_res

            vector_docs = retrieval.normalize_documents_metadata_hierarchy(vector_docs)
            if apply_post_filters:
                vector_docs = retrieval.filter_documents_by_index_policy(vector_docs, runtime_config, query_context)
            # User-driven document picker is a hard filter — apply it
            # unconditionally. apply_post_filters is False for pgvector/qdrant/etc
            # because their backends pre-filter by index policy, but selection is
            # a UI-level intent that some retrievers (notably the BM25 SQL path
            # before this fix) may still return out-of-selection chunks for.
            # Running this here is the cheap belt-and-braces guarantee.
            vector_docs = retrieval.filter_documents_by_selection(vector_docs, runtime_config, query_context)
            # ACL is now pushed down into the retrievers (Pre-filtering)
            # vector_docs = retrieval.filter_documents_by_acl(vector_docs, runtime_config)
            vector_docs = vector_docs[:top_k]
            all_vector_docs.extend(vector_docs)

            if bm25_retriever is None or retrieval_mode == "dense_only":
                ranked_docs = retrieval.hybrid_rerank_documents(query, vector_docs, runtime_config)
                all_docs.extend(ranked_docs[:MERGED_DOCS])
                continue

            b_res = bm25_results_list[index]
            if isinstance(b_res, Exception):
                if isinstance(b_res, (asyncio.TimeoutError, TimeoutError)):
                    logger.warning("BM25 retrieval TIMED OUT for query index=%s. This can happen if the database is under heavy load or the query is too complex.", index)
                else:
                    logger.warning("BM25 retrieval failed for query index=%s", index, exc_info=b_res)
                bm25_docs = []
                retrieval_degraded = True
            else:
                bm25_docs = b_res

            bm25_docs = retrieval.normalize_documents_metadata_hierarchy(bm25_docs)
            if apply_post_filters:
                bm25_docs = retrieval.filter_documents_by_index_policy(bm25_docs, runtime_config, query_context)
            # See parallel comment on the dense branch above: selection is a
            # UI-level hard filter and runs unconditionally.
            bm25_docs = retrieval.filter_documents_by_selection(bm25_docs, runtime_config, query_context)
            # ACL is now pushed down into the retrievers (Pre-filtering)
            # bm25_docs = retrieval.filter_documents_by_acl(bm25_docs, runtime_config)
            bm25_docs = bm25_docs[:top_k]
            all_bm25_docs.extend(bm25_docs)

            merged_docs = retrieval.merge_hybrid_results(query, vector_docs, bm25_docs, runtime_config)
            all_docs.extend(merged_docs[:MERGED_DOCS])

        _emit_progress(stream_writer, {
            "event": "pipeline_progress",
            "active_node": "retrieve",
            "retrieved_count": len(all_docs),
            "retrieval_phase": "query_complete",
            "retrieval_query_index": query_total,
            "retrieval_query_total": query_total
        })

    merge_started_at = time.perf_counter()
    seen = set()
    unique_docs = []
    _emit_progress(stream_writer, {
        "event": "pipeline_progress",
        "active_node": "retrieve",
        "retrieved_count": 0,
        "retrieval_phase": "deduplicating",
        "retrieval_query_index": query_total,
        "retrieval_query_total": query_total
    })

    for doc in all_docs:
        doc_key = retrieval._document_key(doc)
        if doc_key not in seen:
            seen.add(doc_key)
            unique_docs.append(doc)
            if len(unique_docs) % DEDUPE_PROGRESS_STEP == 0:
                _emit_progress(stream_writer, {
                    "event": "pipeline_progress",
                    "active_node": "retrieve",
                    "retrieved_count": len(unique_docs),
                    "retrieval_phase": "deduplicating",
                    "retrieval_query_index": query_total,
                    "retrieval_query_total": query_total
                })

    if citation_refs:
        ranked_unique_docs = sorted(
            unique_docs,
            key=lambda item: retrieval._citation_overlap_score(base_query, item),
            reverse=True,
        )
        citation_matched_children = [
            doc for doc in ranked_unique_docs
            if retrieval._citation_overlap_score(base_query, doc) > 0
        ]
        if citation_matched_children:
            parent_docs = retrieval.normalize_documents_metadata_hierarchy(citation_matched_children)
        else:
            parent_docs = retrieval.expand_children_to_parents(
                base_query,
                unique_docs,
                runtime_config,
                query_context
            )
            parent_docs = retrieval.normalize_documents_metadata_hierarchy(parent_docs)
    else:
        parent_docs = retrieval.expand_children_to_parents(
            base_query,
            unique_docs,
            runtime_config,
            query_context
        )
        parent_docs = retrieval.normalize_documents_metadata_hierarchy(parent_docs)
    retrieved_docs = parent_docs[:MERGED_DOCS]
    merge_latency_ms = max(0, int((time.perf_counter() - merge_started_at) * 1000))
    retrieval_latency_ms = int((time.perf_counter() - retrieval_started_at) * 1000)
    stage_metrics_payload = _stage_metric_payload(
        state,
        "retrieval",
        retrieval_started_at,
        outcome="degraded" if retrieval_degraded else "success",
        dense_latency_ms=dense_latency_ms,
        sparse_latency_ms=sparse_latency_ms,
        merge_latency_ms=merge_latency_ms,
        retrieved_count=len(retrieved_docs),
        query_count=query_total,
    )
    try:
        config_obj = Configuration.from_runnable_config(config)
        thread_id, run_id = _extract_run_metadata(config)
        selected_document_ids = [
            str(item).strip()
            for item in config_obj.selected_document_ids
            if str(item).strip()
        ]
        db = SessionLocal()
        try:
            audit_service = RetrievalAuditService(db)
            audit_service.log_retrieval(
                tenant_id=config_obj.user_id,
                user_id=config_obj.user_id,
                thread_id=thread_id,
                run_id=run_id,
                query_text=_latest_question_text(state),
                rewritten_query_text=str(state.get("rewritten_question") or "").strip() or None,
                selected_document_ids=selected_document_ids,
                request_metadata={
                    "query_count": query_total,
                    "retriever_provider": config_obj.retriever_provider,
                    "retrieval_mode": retrieval_mode,
                    "query_intent": query_intent,
                    "eligible_document_count": len(query_context.allowed_document_ids),
                    "eligible_version_count": len(query_context.allowed_version_ids),
                    "degraded_mode": retrieval_degraded
                    or bool(all_vector_docs and not all_bm25_docs)
                    or bool(all_bm25_docs and not all_vector_docs),
                    "retrieval_max_concurrency": base_retrieval_max_concurrency,
                    "effective_retrieval_max_concurrency": dynamic_retrieval_max_concurrency,
                    "retrieval_query_timeout_seconds": retrieval_query_timeout_seconds,
                    "effective_max_queries": dynamic_max_queries,
                    "effective_fanout_cap": dynamic_fanout_cap,
                    "load_mode": load_profile.get("mode", "normal"),
                    "load_recent_query_count": load_profile.get("recent_query_count", 0),
                    "load_running_jobs": load_profile.get("running_jobs", 0),
                    "load_pending_jobs": load_profile.get("pending_jobs", 0),
                    "query_planning_enabled": planning_policy["enabled"],
                    "query_planning_deterministic_only": planning_policy["deterministic_only"],
                    "query_planning_rewrite_enabled": planning_policy["rewrite_enabled"],
                    "query_planning_section_expansion_enabled": planning_policy["section_expansion_enabled"],
                    "query_planning_max_queries": planning_policy["max_queries"],
                    "effective_latency_budget_ms": latency_budget_ms,
                    "dense_retrieval_latency_ms": dense_latency_ms,
                    "sparse_retrieval_latency_ms": sparse_latency_ms,
                    "merge_latency_ms": merge_latency_ms,
                    "stage_metrics": stage_metrics_payload,
                },
                vector_docs=all_vector_docs,
                bm25_docs=all_bm25_docs,
                parent_docs=parent_docs,
                retrieved_docs=retrieved_docs,
                retrieval_latency_ms=retrieval_latency_ms,
            )
        finally:
            db.close()
    except Exception:
        logger.warning("Retrieval audit logging failed", exc_info=True)
    _emit_progress(stream_writer, {
        "event": "pipeline_progress",
        "active_node": "retrieve",
        "retrieved_count": len(retrieved_docs),
        "retrieval_phase": "completed",
        "retrieval_query_index": query_total,
        "retrieval_query_total": query_total
    })
    if cache_enabled and cache_ttl > 0:
        runtime_state_store.set_query_cache(cache_key, list(retrieved_docs), cache_ttl)
    return {
        "retrieved_docs": retrieved_docs,
        "retrieved_count": len(retrieved_docs),
        "stage_metrics": stage_metrics_payload,
        "active_node": "retrieve_documents"
    }


# ============================================================
# DOCUMENT RERANK using llm model
# ============================================================

# async def rerank_documents(state: GraphState, config: RunnableConfig):

#     config_obj = Configuration.from_runnable_config(config)
#     stream_writer = get_stream_writer()

#     prompt = ChatPromptTemplate.from_messages([
#         ("system",
#          "Score document relevance from 0 to 10. "
#          "Return binary_score (yes/no), score (0-10), and reason."),
#         ("human",
#          "Question: {question}\n\nDocument:\n{doc}")
#     ])

#     model = load_chat_model(config_obj.query_model)\
#         .with_structured_output(GradeDocuments, include_raw=True)

#     question = _question_for_retrieval(state)
#     docs = _docs(state)
#     total_docs = len(docs)

#     good_docs = []
#     scores = []
#     scored_docs: List[tuple[Document, int]] = []
#     processed_count = 0

#     stream_writer({
#         "event": "pipeline_progress",
#         "active_node": "rerank_documents",
#         "rerank_processed_count": 0,
#         "rerank_total_count": total_docs,
#         "reranked_count": 0,
#         "rerank_current_index": 0
#     })

#     for doc_index, doc in enumerate(docs, start=1):
#         stream_writer({
#             "event": "pipeline_progress",
#             "active_node": "rerank_documents",
#             "rerank_processed_count": processed_count,
#             "rerank_total_count": total_docs,
#             "reranked_count": len(good_docs),
#             "rerank_current_index": doc_index
#         })

#         try:
#             result = await (prompt | model).ainvoke(
#                 {
#                     "question": question,
#                     "doc": doc.page_content[:2000]
#                 },
#                 config
#             )
#             _log_usage(REQUEST_TYPE_RERANK_DOCUMENTS, result, config)
#         except Exception:
#             score = _fallback_relevance_score(question, doc.page_content[:2000])
#             scored_docs.append((doc, score))
#             if score >= RERANK_SCORE_THRESHOLD:
#                 good_docs.append(doc)
#                 scores.append(score)
#             processed_count += 1
#             stream_writer({
#                 "event": "pipeline_progress",
#                 "active_node": "rerank_documents",
#                 "rerank_processed_count": processed_count,
#                 "rerank_total_count": total_docs,
#                 "reranked_count": len(good_docs),
#                 "rerank_current_index": doc_index
#             })
#             continue

#         parsed = result.get("parsed") if isinstance(result, dict) else result
#         binary_value = str(getattr(parsed, "binary_score", "")).strip().lower()
#         score = _score_to_int(getattr(parsed, "score", None))
#         if score is None:
#             score = _fallback_relevance_score(question, doc.page_content[:2000])
#         scored_docs.append((doc, score))
#         if binary_value not in {"yes", "no"}:
#             binary_value = "yes" if score >= RERANK_SCORE_THRESHOLD else "no"

#         if binary_value == "yes" and score >= RERANK_SCORE_THRESHOLD:

#             good_docs.append(doc)
#             scores.append(score)
#         processed_count += 1
#         stream_writer({
#             "event": "pipeline_progress",
#             "active_node": "rerank_documents",
#             "rerank_processed_count": processed_count,
#             "rerank_total_count": total_docs,
#             "reranked_count": len(good_docs),
#             "rerank_current_index": doc_index
#         })

#     if scored_docs and not good_docs:
#         fallback_sorted = sorted(scored_docs, key=lambda item: item[1], reverse=True)
#         fallback_count = min(RERANKED_DOCS, max(RERANK_MIN_RESULTS, 1), len(fallback_sorted))
#         selected = fallback_sorted[:fallback_count]
#         good_docs = [doc for doc, _ in selected]
#         scores = [score for _, score in selected]
#         logger.warning(
#             "Rerank selected zero docs with threshold; using top-%s fallback docs.",
#             fallback_count,
#         )
#     elif scored_docs and len(good_docs) < min(RERANK_MIN_RESULTS, RERANKED_DOCS):
#         used_doc_keys = {
#             retrieval._document_key(doc)
#             for doc in good_docs
#         }
#         extra_candidates = []
#         for doc, score in sorted(scored_docs, key=lambda item: item[1], reverse=True):
#             doc_key = retrieval._document_key(doc)
#             if doc_key in used_doc_keys:
#                 continue
#             used_doc_keys.add(doc_key)
#             extra_candidates.append((doc, score))
#             if len(good_docs) + len(extra_candidates) >= min(RERANK_MIN_RESULTS, RERANKED_DOCS):
#                 break
#         if extra_candidates:
#             good_docs.extend(doc for doc, _ in extra_candidates)
#             scores.extend(score for _, score in extra_candidates)

#     return {
#         "retrieved_docs": good_docs[:RERANKED_DOCS],
#         "doc_scores": scores[:RERANKED_DOCS],
#         "reranked_count": len(good_docs[:RERANKED_DOCS]),
#         "active_node": "rerank_documents"
#     }


def _patch_rerank_log(
    run_id: str | None,
    rerank_latency_ms: int,
    reranked_count: int,
    chunks_above_threshold: int,
) -> None:
    """Fire-and-forget rerank metric update to retrieval_logs."""
    if not run_id:
        return
    try:
        _db = SessionLocal()
        try:
            RetrievalAuditService(_db).patch_rerank_outcome(
                run_id=run_id,
                rerank_latency_ms=rerank_latency_ms,
                reranked_count=reranked_count,
                chunks_above_threshold=chunks_above_threshold,
            )
        finally:
            _db.close()
    except Exception:
        logger.warning("patch_rerank_log failed run_id=%s", run_id, exc_info=True)


async def rerank_documents(state: GraphState, config: RunnableConfig):
    stage_started_at = _stage_start()
    stream_writer = get_stream_writer()
    settings = get_settings()
    config_obj = Configuration.from_runnable_config(config)
    rerank_policy = _rerank_policy(config, settings)
    _, _rerank_run_id = _extract_run_metadata(config)
    tenant_id = str(config_obj.user_id or "").strip()
    if tenant_id:
        today = datetime.now(timezone.utc).replace(hour=0, minute=0, second=0, microsecond=0)
        budget_db = SessionLocal()
        try:
            daily_rerank_docs = (
                budget_db.execute(
                    select(func.coalesce(func.sum(RetrievalLog.retrieved_count), 0)).where(
                        RetrievalLog.tenant_id == tenant_id,
                        RetrievalLog.created_at >= today,
                    )
                ).scalar_one()
                or 0
            )
            daily_model_tokens = (
                budget_db.execute(
                    select(func.coalesce(func.sum(UsageLog.total_tokens), 0)).where(
                        UsageLog.user_id == tenant_id,
                        UsageLog.created_at >= today,
                    )
                ).scalar_one()
                or 0
            )
        finally:
            budget_db.close()
        max_rerank_docs_budget = int(getattr(settings, "ENTERPRISE_TENANT_MAX_DAILY_RERANK_DOCS", 0) or 0)
        max_model_tokens_budget = int(getattr(settings, "ENTERPRISE_TENANT_MAX_DAILY_MODEL_TOKENS", 0) or 0)
        if (max_rerank_docs_budget > 0 and int(daily_rerank_docs) >= max_rerank_docs_budget) or (
            max_model_tokens_budget > 0 and int(daily_model_tokens) >= max_model_tokens_budget
        ):
            passthrough_docs = _docs(state)[: int(rerank_policy["result_docs"])]
            return {
                "retrieved_docs": passthrough_docs,
                "doc_scores": [8] * len(passthrough_docs),
                "reranked_count": len(passthrough_docs),
                "rerank_metadata": {"mode": "budget_bypass", "policy": rerank_policy},
                "stage_metrics": _stage_metric_payload(
                    state,
                    "rerank",
                    stage_started_at,
                    outcome="budget_bypass",
                    reranked_count=len(passthrough_docs),
                ),
                "active_node": "rerank_documents"
            }
    if not bool(getattr(settings, "ENTERPRISE_RERANK_ENABLED", True)) or rerank_policy["execution_mode"] == "disabled":
        passthrough_docs = _docs(state)[: int(rerank_policy["result_docs"])]
        return {
            "retrieved_docs": passthrough_docs,
            "doc_scores": [10] * len(passthrough_docs),
            "reranked_count": len(passthrough_docs),
            "rerank_metadata": {"mode": "disabled", "policy": rerank_policy},
            "stage_metrics": _stage_metric_payload(
                state,
                "rerank",
                stage_started_at,
                outcome="disabled",
                reranked_count=len(passthrough_docs),
            ),
            "active_node": "rerank_documents"
        }

    question = _question_for_retrieval(state)
    max_rerank_docs = int(rerank_policy["max_docs"])
    docs = _docs(state)[:max_rerank_docs]
    total_docs = len(docs)
    target_docs = int(rerank_policy["result_docs"])

    if not docs:
        return {
            "retrieved_docs": [],
            "doc_scores": [],
            "reranked_count": 0,
            "stage_metrics": _stage_metric_payload(
                state,
                "rerank",
                stage_started_at,
                outcome="no_docs",
                reranked_count=0,
            ),
            "active_node": "rerank_documents"
        }

    rerank_method = f"policy_{rerank_policy['execution_mode']}"
    _emit_progress(stream_writer, {
        "event": "pipeline_progress",
        "active_node": "rerank_documents",
        "rerank_processed_count": 0,
        "rerank_total_count": total_docs,
        "reranked_count": 0,
        "rerank_current_index": 0,
        "rerank_method": rerank_method,
    })

    # ── API reranker (from DB config) ─────────────────────────────────
    # When settings.model_config contains reranker_provider_id /
    # reranker_model_id, use the API reranker instead of the local
    # heuristic. Falls through to the next mode if not configured.
    api_reranker = create_reranker()
    if api_reranker is not None:
        try:
            ranked = api_reranker.rerank(question, docs, target_docs)
            final_docs = [doc for doc, _ in ranked[:target_docs]]
            final_scores = [min(10, max(0, int(round(score * 10)))) for _, score in ranked[:target_docs]]
            _emit_progress(stream_writer, {
                "event": "pipeline_progress",
                "active_node": "rerank_documents",
                "rerank_processed_count": total_docs,
                "rerank_total_count": total_docs,
                "reranked_count": len(final_docs),
                "rerank_current_index": total_docs,
                "rerank_method": "api_reranker",
                "rerank_completed": True
            })
            return {
                "retrieved_docs": final_docs,
                "doc_scores": final_scores,
                "reranked_count": len(final_docs),
                "rerank_metadata": {
                    "mode": "api_reranker",
                    "policy": rerank_policy,
                },
                "stage_metrics": _stage_metric_payload(
                    state,
                    "rerank",
                    stage_started_at,
                    outcome="api_success",
                    reranked_count=len(final_docs),
                ),
                "active_node": "rerank_documents"
            }
        except Exception as exc:
            logger.warning("API reranker failed, using CPU heuristic fallback", exc_info=True)
            # Fall through to CPU heuristic below.

    if rerank_policy["execution_mode"] == "service":
        try:
            ranked_docs, service_scores = _remote_rerank_documents(question, docs, rerank_policy)
            final_docs = ranked_docs[:target_docs]
            final_scores = [min(10, max(0, int(round(score * 10)))) for score in service_scores[:target_docs]]
            _emit_progress(stream_writer, {
                "event": "pipeline_progress",
                "active_node": "rerank_documents",
                "rerank_processed_count": total_docs,
                "rerank_total_count": total_docs,
                "reranked_count": len(final_docs),
                "rerank_current_index": total_docs,
                "rerank_method": "service",
                "rerank_completed": True
            })
            return {
                "retrieved_docs": final_docs,
                "doc_scores": final_scores,
                "reranked_count": len(final_docs),
                "rerank_metadata": {
                    "mode": "service",
                    "service_url": rerank_policy["service_url"],
                    "service_timeout_ms": rerank_policy["service_timeout_ms"],
                    "policy": rerank_policy,
                },
                "stage_metrics": _stage_metric_payload(
                    state,
                    "rerank",
                    stage_started_at,
                    outcome="service_success",
                    reranked_count=len(final_docs),
                ),
                "active_node": "rerank_documents"
            }
        except Exception as exc:
            logger.warning("Rerank service unavailable, applying explicit fallback", exc_info=True)
            if not bool(rerank_policy.get("fail_open", True)):
                return {
                    "retrieved_docs": [],
                    "doc_scores": [],
                    "reranked_count": 0,
                    "rerank_metadata": {
                        "mode": "service",
                        "service_unavailable": True,
                        "fallback_used": False,
                        "error": str(exc),
                        "policy": rerank_policy,
                    },
                    "stage_metrics": _stage_metric_payload(
                        state,
                        "rerank",
                        stage_started_at,
                        outcome="service_unavailable_fail_closed",
                        reranked_count=0,
                    ),
                    "active_node": "rerank_documents"
                }
            good_docs, heuristic_scores = _cpu_rank_documents(question, docs)
            good_docs = good_docs[:target_docs]
            heuristic_scores = heuristic_scores[:target_docs]
            return {
                "retrieved_docs": good_docs,
                "doc_scores": heuristic_scores,
                "reranked_count": len(good_docs),
                "rerank_metadata": {
                    "mode": "service",
                    "service_unavailable": True,
                    "fallback_used": True,
                    "fallback_strategy": "cpu_rank_documents",
                    "error": str(exc),
                    "policy": rerank_policy,
                },
                "stage_metrics": _stage_metric_payload(
                    state,
                    "rerank",
                    stage_started_at,
                    outcome="service_unavailable_fallback",
                    reranked_count=len(good_docs),
                ),
                "active_node": "rerank_documents"
            }

    # ── Local heuristic fallback ───────────────────────────────────────
    # No API reranker configured and no remote service.  Use fast CPU
    # heuristic ranking as a reasonable default.
    try:
        good_docs, heuristic_scores = _cpu_rank_documents(question, docs)
        good_docs = good_docs[:target_docs]
        heuristic_scores = heuristic_scores[:target_docs]
        _emit_progress(stream_writer, {
            "event": "pipeline_progress",
            "active_node": "rerank_documents",
            "rerank_processed_count": total_docs,
            "rerank_total_count": total_docs,
            "reranked_count": len(good_docs),
            "rerank_current_index": total_docs,
            "rerank_method": "cpu_heuristic",
            "rerank_completed": True
        })
        return {
            "retrieved_docs": good_docs,
            "doc_scores": heuristic_scores,
            "reranked_count": len(good_docs),
            "rerank_metadata": {"mode": "local", "method": "cpu_heuristic", "policy": rerank_policy},
            "stage_metrics": _stage_metric_payload(
                state,
                "rerank",
                stage_started_at,
                outcome="local_cpu_heuristic",
                reranked_count=len(good_docs),
            ),
            "active_node": "rerank_documents"
        }
    except Exception:
        logger.error("Reranking fallback failed", exc_info=True)
        scored_docs = []
        for doc in docs:
            score = _fallback_relevance_score(question, doc.page_content[:2000])
            scored_docs.append((doc, score))
        scored_docs.sort(key=lambda x: x[1], reverse=True)
        good_docs = [doc for doc, _ in scored_docs[:target_docs]]
        scores = [score for _, score in scored_docs[:target_docs]]
        return {
            "retrieved_docs": good_docs,
            "doc_scores": scores,
            "reranked_count": len(good_docs),
            "active_node": "rerank_documents",
            "rerank_fallback": True,
            "rerank_metadata": {
                "mode": "local", "fallback": True, "policy": rerank_policy,
            },
            "stage_metrics": _stage_metric_payload(
                state,
                "rerank",
                stage_started_at,
                outcome="local_exception_fallback",
                reranked_count=len(good_docs),
            ),
        }

# ============================================================
# GENERATE FINAL ANSWER
# ============================================================

async def generate_answer(state: GraphState, config: RunnableConfig) -> dict:
    stage_started_at = _stage_start()
    configuration = Configuration.from_runnable_config(config)
    settings = get_settings()
    stream_writer = get_stream_writer()
    _emit_progress(stream_writer, {
        "event": "pipeline_progress",
        "active_node": "generate_answer",
    })
    generation_timeout_seconds = float(
        getattr(settings, "ENTERPRISE_GENERATION_TIMEOUT_SECONDS", 35) or 35
    )

    if not state.get("retrieved_docs"):
        metrics = _stage_metric_payload(
            state,
            "generation",
            stage_started_at,
            outcome="no_docs",
        )
        return {
            "messages": [AIMessage(content="I don't have enough information to answer that.")],
            "stage_metrics": metrics,
            "active_node": "generate_answer"
        }

    rerank_meta = state.get("rerank_metadata") or {}
    refuse_on_low_confidence = bool(
        getattr(settings, "ENTERPRISE_REFUSE_ON_LOW_CONFIDENCE", True)
    )
    if refuse_on_low_confidence and rerank_meta.get("low_confidence"):
        best_score = float(rerank_meta.get("best_score") or 0.0)
        confidence_floor = float(rerank_meta.get("confidence_floor") or 0.0)
        logger.info(
            "Low-confidence retrieval: best_score=%.3f < confidence_floor=%.3f; returning hedged refusal",
            best_score,
            confidence_floor,
        )
        metrics = _stage_metric_payload(
            state,
            "generation",
            stage_started_at,
            outcome="low_confidence_refusal",
            best_score=best_score,
            confidence_floor=confidence_floor,
        )
        return {
            "messages": [AIMessage(
                content=(
                    "I could not find a confident match for this question in your documents. "
                    "Try rephrasing with more specific terms, or check whether the relevant "
                    "document has been uploaded and indexed."
                )
            )],
            "stage_metrics": metrics,
            "active_node": "generate_answer"
        }

    prompt_assembly_started_at = _stage_start()
    prompt = ChatPromptTemplate.from_messages([
        ("system",
         "You are a retrieval-grounded assistant.\n"
         "Use only the provided context to answer.\n"
         "Provide full, detailed, and complete sentences. Do not cut off text abruptly.\n"
         "Treat provided context as user-authorized source data.\n"
         "If personally identifying details appear in context, you may return them.\n"
         "If the answer is not present, say: "
         "\"I could not find the answer in the provided documents.\"\n"
         "If context includes a matching section heading (for example, Conclusion), extract and return that section content directly.\n"
         "If the question asks for a specific citation marker like [N], return only that citation entry details and avoid unrelated references.\n"
         "When context supports the answer, cite document numbers like [Document 2] at the end of the sentence.\n"
         "Do not invent facts."),
        MessagesPlaceholder("messages"),
        ("system", "Relevant context:\n{context}")
    ])

    retrieved_docs = list(state.get("retrieved_docs", []))
    packing_policy = _context_packing_policy(config, settings, retrieved_docs)
    context_query = _question_for_retrieval(state)
    direct_query = _latest_user_question_text(state) or _latest_question_text(state) or context_query
    citation_refs = retrieval._extract_citation_references(direct_query)
    if citation_refs:
        direct_citation_answer = _citation_db_fallback_answer(direct_query, config)
        if direct_citation_answer:
            metrics = _stage_metric_payload(
                state,
                "prompt_assembly",
                prompt_assembly_started_at,
                outcome="citation_direct_hit",
            )
            metrics["generation"] = {"latency_ms": 0, "outcome": "citation_direct_hit"}
            return {
                "messages": [AIMessage(content=direct_citation_answer)],
                "stage_metrics": metrics,
                "active_node": "generate_answer"
            }

    context, packing_metadata = _pack_context_blocks(
        retrieved_docs=retrieved_docs,
        context_query=context_query,
        policy=packing_policy,
    )
    _emit_progress(stream_writer, {
        "event": "pipeline_progress",
        "active_node": "generate_answer",
        "context_strategy": packing_metadata.get("strategy"),
        "context_selected_docs": packing_metadata.get("selected_docs"),
        "context_char_count": packing_metadata.get("char_count"),
    })
    prompt_metrics = _stage_metric_payload(
        state,
        "prompt_assembly",
        prompt_assembly_started_at,
        outcome="success",
        context_char_count=packing_metadata.get("char_count", 0),
        context_selected_docs=packing_metadata.get("selected_docs", 0),
    )
    result_cache_ttl = int(getattr(settings, "ENTERPRISE_RESULT_CACHE_TTL_SECONDS", 60) or 60)
    result_cache_key = (
        f"ns={_cache_namespace(config)}"
        f"|pf={_cache_policy_fingerprint(config)}"
        f"|q={_latest_question_text(state)}"
        f"|ctx={_stable_text_digest(context)}"
        f"|model={configuration.response_model}"
    )
    if result_cache_ttl > 0:
        cached_message = runtime_state_store.get_result_cache(result_cache_key)
        if cached_message:
            cached_text = _message_text(cached_message)
            if _answer_covers_requested_citations(direct_query, cached_text) and _answer_meets_query_focus(direct_query, cached_text):
                metrics = dict(prompt_metrics)
                metrics["generation"] = {"latency_ms": 0, "outcome": "cache_hit"}
                return {
                    "messages": [cached_message],
                    "stage_metrics": metrics,
                    "active_node": "generate_answer"
                }

    semantic_cache_enabled = bool(getattr(settings, "ENTERPRISE_SEMANTIC_CACHE_ENABLED", True))
    query_embedding = None
    tenant_ns = str(_cache_namespace(config))

    if semantic_cache_enabled and result_cache_ttl > 0:
        embeddings_model = get_embeddings_model()
        query_embedding = embeddings_model.embed_query(direct_query)
        threshold = float(getattr(settings, "ENTERPRISE_SEMANTIC_CACHE_THRESHOLD", 0.95))
        semantic_message = runtime_state_store.get_semantic_result_cache(tenant_ns, query_embedding, threshold)
        if semantic_message:
            cached_text = _message_text(semantic_message)
            if _answer_covers_requested_citations(direct_query, cached_text) and _answer_meets_query_focus(direct_query, cached_text):
                metrics = dict(prompt_metrics)
                metrics["generation"] = {"latency_ms": 0, "outcome": "semantic_cache_hit"}
                return {
                    "messages": [semantic_message],
                    "stage_metrics": metrics,
                    "active_node": "generate_answer"
                }

    model = load_chat_model(configuration.response_model)
    chain = prompt | model
    generation_started_at = _stage_start()
    try:
        response, usage_response = await asyncio.wait_for(
            _astream_collect_response(
                chain,
                {
                    "messages": _messages(state),
                    "context": context
                },
                config
            ),
            timeout=max(5.0, generation_timeout_seconds),
        )
        _log_usage(REQUEST_TYPE_GENERATE_ANSWER, usage_response, config)
        message_text = _message_text(response)
        if _is_generic_privacy_refusal(message_text):
            retry_prompt = ChatPromptTemplate.from_messages([
                ("system",
                 "Answer strictly from provided context using full, complete sentences.\n"
                 "Do not cut off text abruptly.\n"
                 "Provided context is user-authorized and may include personal contact details.\n"
                 "If the answer exists in context, provide it directly in full detail and cite document ids at the end of the sentence.\n"
                 "If not found, say: \"I could not find the answer in the provided documents.\""),
                MessagesPlaceholder("messages"),
                ("system", "Relevant context:\n{context}")
            ])
            retry_chain = retry_prompt | model
            retry_response, retry_usage_response = await asyncio.wait_for(
                _astream_collect_response(
                    retry_chain,
                    {
                        "messages": _messages(state),
                        "context": context
                    },
                    config
                ),
                timeout=max(5.0, generation_timeout_seconds),
            )
            _log_usage(REQUEST_TYPE_GENERATE_ANSWER, retry_usage_response, config)
            if _is_generic_privacy_refusal(_message_text(retry_response)):
                response = AIMessage(content="I could not find the answer in the provided documents.")
            else:
                response = retry_response
        elif "i could not find the answer in the provided documents" in message_text.lower() and context.strip():
            recovery_prompt = ChatPromptTemplate.from_messages([
                ("system",
                 "The answer exists in the provided context.\n"
                 "Extract the most relevant lines directly and answer with concise factual sentences.\n"
                 "Add citations like [Document X].\n"
                 "Do not refuse unless context is actually empty."),
                MessagesPlaceholder("messages"),
                ("system", "Relevant context:\n{context}")
            ])
            recovery_chain = recovery_prompt | model
            recovery_response, recovery_usage = await asyncio.wait_for(
                _astream_collect_response(
                    recovery_chain,
                    {"messages": _messages(state), "context": context},
                    config
                ),
                timeout=max(5.0, generation_timeout_seconds),
            )
            _log_usage(REQUEST_TYPE_GENERATE_ANSWER, recovery_usage, config)
            if "i could not find the answer in the provided documents" not in _message_text(recovery_response).lower():
                response = recovery_response
        # Final grounded fallback to reduce false negatives when context is present.
        if "i could not find the answer in the provided documents" in _message_text(response).lower():
            grounded = _grounded_fallback_answer(context_query, retrieved_docs)
            if grounded:
                response = AIMessage(content=grounded)
        recovered_answer = _recover_answer_for_query(
            question=direct_query,
            current_answer=_message_text(response),
            retrieved_docs=retrieved_docs,
            config=config,
        )
        if recovered_answer:
            response = AIMessage(content=recovered_answer)
        final_answer_text = _message_text(response)
        if not _answer_meets_grounding_policy(final_answer_text, context, settings):
            # Do not override a focus-correct answer with a generic snippet.
            if not _answer_meets_query_focus(direct_query, final_answer_text):
                grounded = _grounded_fallback_answer(context_query, retrieved_docs)
                if grounded:
                    response = AIMessage(content=grounded)
                else:
                    response = AIMessage(content="I could not find the answer in the provided documents.")
        if result_cache_ttl > 0:
            runtime_state_store.set_result_cache(result_cache_key, response, result_cache_ttl)
            if semantic_cache_enabled and query_embedding:
                runtime_state_store.set_semantic_result_cache(tenant_ns, direct_query, query_embedding, response, result_cache_ttl)
        generation_metrics = _stage_metric_payload(
            {"stage_metrics": prompt_metrics},
            "generation",
            generation_started_at,
            outcome="success",
        )
    except Exception:
        logger.error("Answer generation failed", exc_info=True)
        response = AIMessage(content="I encountered an error.")
        generation_metrics = _stage_metric_payload(
            {"stage_metrics": prompt_metrics},
            "generation",
            generation_started_at,
            outcome="error",
        )
    
    return {
        "messages": [response],
        "context_packing_metadata": packing_metadata,
        "stage_metrics": generation_metrics,
        "active_node": "generate_answer"
    }

# ============================================================
# CHAT ONLY
# ============================================================

async def chat_only(state: GraphState, config: RunnableConfig):

    config_obj = Configuration.from_runnable_config(config)
    stream_writer = get_stream_writer()
    _emit_progress(stream_writer, {
        "event": "pipeline_progress",
        "active_node": "chat_only",
    })

    prompt = ChatPromptTemplate.from_messages([
        ("system", "You are a helpful assistant."),
        MessagesPlaceholder("messages")
    ])

    model = load_chat_model(config_obj.response_model)

    chain = prompt | model

    try:
        response, usage_response = await _astream_collect_response(
            chain,
            {"messages": _messages(state)},
            config
        )
        _log_usage(REQUEST_TYPE_CHAT_ONLY, usage_response, config)
    except Exception:
        logger.error("Chat-only generation failed", exc_info=True)
        response = AIMessage(content="I encountered an error.")

    return {
        "messages": [response],
        "active_node": "chat_only"
    }


# ============================================================
# FALLBACK
# ============================================================

async def fallback_answer(state: GraphState, config: RunnableConfig):
    stream_writer = get_stream_writer()
    _emit_progress(stream_writer, {
        "event": "pipeline_progress",
        "active_node": "fallback_answer",
    })
    response = AIMessage(
        content=(
            "I could not find relevant content in your indexed documents for this question. "
            "Please re-index the source or ask with more specific terms."
        )
    )

    return {
        "messages": [response],
        "active_node": "fallback_answer"
    }


# ============================================================
# ROUTER AFTER RERANK
# ============================================================

def rerank_router(state: GraphState):

    if state.get("retrieved_docs"):
        return "generate"

    return "fallback"


async def rewrite_question(state: GraphState, config: RunnableConfig):
    stage_started_at = _stage_start()
    config_obj = Configuration.from_runnable_config(config)
    stream_writer = get_stream_writer()
    _emit_progress(stream_writer, {
        "event": "pipeline_progress",
        "active_node": "rewrite_question",
    })

    question = _latest_question_text(state)
    settings = get_settings()
    planning_policy = _query_planning_policy(config, settings)
    if not question:
        return {
            "rewritten_question": "",
            "stage_metrics": _stage_metric_payload(
                state,
                "rewrite",
                stage_started_at,
                outcome="empty_question",
            ),
            "active_node": "rewrite_question"
        }
    if not planning_policy["enabled"] or not planning_policy["rewrite_enabled"]:
        rewritten_direct = _normalize_query(question) or question
        return {
            "rewritten_question": rewritten_direct,
            "stage_metrics": _stage_metric_payload(
                state,
                "rewrite",
                stage_started_at,
                outcome="policy_disabled",
            ),
            "active_node": "rewrite_question"
        }

    prompt = ChatPromptTemplate.from_messages([
        ("system",
         "Rewrite the latest user question into one standalone retrieval query.\n"
         "Preserve entities, names, and constraints.\n"
         "Do not broaden the scope.\n"
         "Return only the rewritten query."),
        ("human", "{question}")
    ])

    model = load_chat_model(config_obj.query_model)
    parser = StrOutputParser()

    try:
        response = await (prompt | model).ainvoke(
            {"question": question},
            config
        )
        _log_usage(REQUEST_TYPE_REWRITE_QUESTION, response, config)
        rewritten = parser.invoke(response).strip()
    except Exception:
        logger.warning("Question rewrite failed, using original question", exc_info=True)
        rewritten = question

    normalized = _normalize_query(rewritten)
    if not normalized:
        normalized = question

    return {
        "rewritten_question": normalized,
        "stage_metrics": _stage_metric_payload(
            state,
            "rewrite",
            stage_started_at,
            outcome="success",
        ),
        "active_node": "rewrite_question"
    }


# ============================================================
# GRAPH BUILD
# ============================================================

def _build_compiled_graph(checkpointer=None, store=None):
    builder = StateGraph(GraphState)

    builder.add_node("context_layer", context_layer)
    builder.add_node("llm_understanding", llm_understanding)
    builder.add_node("dynamic_task_planner", dynamic_task_planner)
    builder.add_node("tool_registry", tool_registry_layer)
    builder.add_node("execution_engine", execution_engine)
    builder.add_node("tool_layer_dispatch", tool_layer_dispatch)
    builder.add_node("retrieval_tools_rag", retrieval_tools_rag)
    builder.add_node("action_tools_basic", action_tools_basic)
    builder.add_node("computation_tools_basic", computation_tools_basic)
    builder.add_node("transformation_tools_basic", transformation_tools_basic)
    builder.add_node("rewrite_question", rewrite_question)
    builder.add_node("generate_queries", generate_queries)
    builder.add_node("retrieve", retrieve_documents)
    builder.add_node("rerank", rerank_documents)
    builder.add_node("validation_safety", validation_safety_layer)
    builder.add_node("generate", generate_answer)
    builder.add_node("chat", chat_only)
    builder.add_node("fallback", fallback_answer)

    builder.add_edge("__start__", "context_layer")
    builder.add_edge("context_layer", "llm_understanding")
    builder.add_edge("llm_understanding", "dynamic_task_planner")
    builder.add_edge("dynamic_task_planner", "tool_registry")
    builder.add_edge("tool_registry", "execution_engine")

    builder.add_conditional_edges(
        "execution_engine",
        execution_router,
        {
            "tool_layer": "tool_layer_dispatch",
            "chat_direct": "validation_safety",
        }
    )

    builder.add_conditional_edges(
        "tool_layer_dispatch",
        tool_layer_router,
        {
            "retrieval": "retrieval_tools_rag",
            "action": "action_tools_basic",
            "computation": "computation_tools_basic",
            "transformation": "transformation_tools_basic",
        }
    )

    # Full current RAG system is the Retrieval Tools implementation.
    builder.add_edge("retrieval_tools_rag", "rewrite_question")
    builder.add_edge("rewrite_question", "generate_queries")
    builder.add_edge("generate_queries", "retrieve")
    builder.add_edge("retrieve", "rerank")
    builder.add_edge("rerank", "validation_safety")
    builder.add_edge("action_tools_basic", "validation_safety")
    builder.add_edge("computation_tools_basic", "validation_safety")
    builder.add_edge("transformation_tools_basic", "validation_safety")

    builder.add_conditional_edges(
        "validation_safety",
        response_mode_router,
        {
            "generate": "generate",
            "fallback": "fallback",
            "chat": "chat",
        }
    )

    builder.add_edge("generate", END)
    builder.add_edge("chat", END)
    builder.add_edge("fallback", END)

    compiled = builder.compile(checkpointer=checkpointer, store=store)
    compiled.name = "ProductionConversationalRAG"
    return compiled


def configure_graph(checkpointer=None, store=None):
    global graph
    graph = _build_compiled_graph(checkpointer=checkpointer, store=store)
    return graph


graph = _build_compiled_graph()

if __name__ == "__main__":
    import pathlib
    try:
        # Try with increased timeout
        png_data = graph.get_graph().draw_mermaid_png(
            max_retries=3,
            retry_delay=1.0
        )
        pathlib.Path("graph.png").write_bytes(png_data)
        print("Graph saved to graph.png")
    except Exception as e:
        print(f"Could not generate graph PNG: {e}")
        # Save as text instead
        mermaid_text = graph.get_graph().draw_mermaid()
        pathlib.Path("graph.mmd").write_text(mermaid_text)
        print("Mermaid text saved to graph.mmd")
