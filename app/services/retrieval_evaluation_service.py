import logging
import re
from datetime import datetime, timezone
import json
import math
from collections import Counter

from sqlalchemy import and_, desc, func, select
from sqlalchemy.orm import Session

from app.core.exceptions import AppException
from app.models.benchmark_case import BenchmarkCase
from app.models.benchmark_run import BenchmarkRun
from app.models.benchmark_run_case_result import BenchmarkRunCaseResult
from app.models.benchmark_suite import BenchmarkSuite
from app.models.retrieval_log import RetrievalLog
from app.models.retrieval_log_hit import RetrievalLogHit
from app.models.thread import Thread
from app.schemas.evaluation import (
    BenchmarkCaseInput,
    BenchmarkCaseItem,
    BenchmarkSuiteCreateRequest,
    BenchmarkSuiteItem,
    RetrievalEvaluationCaseItem,
    RetrievalEvaluationReport,
    RetrievalEvaluationRequest,
    RetrievalEvaluationSummary,
)
from app.services import thread_state_storage


logger = logging.getLogger(__name__)

_STOPWORDS = {
    "a", "an", "and", "are", "as", "at", "be", "by", "for", "from",
    "has", "he", "in", "is", "it", "its", "of", "on", "that", "the",
    "to", "was", "were", "will", "with",
}


def _extract_citations(answer_text: str) -> list[str]:
    text = str(answer_text or "").strip()
    if not text:
        return []
    bracket_refs = re.findall(r"\[([^\]]+)\]", text)
    normalized = []
    for item in bracket_refs:
        value = str(item or "").strip()
        if value:
            normalized.append(value.lower())
    return normalized


def _tokenize(text: str) -> list[str]:
    raw = re.findall(r"[a-z0-9_]+", str(text or "").lower())
    return [tok for tok in raw if tok not in _STOPWORDS and len(tok) > 1]


def _extract_text_from_message(message: dict) -> str:
    if not isinstance(message, dict):
        return ""
    content = message.get("content")
    if isinstance(content, str):
        return content
    if isinstance(content, list):
        parts: list[str] = []
        for item in content:
            if isinstance(item, str):
                parts.append(item)
            elif isinstance(item, dict):
                text = item.get("text")
                if isinstance(text, str):
                    parts.append(text)
        return " ".join(part for part in parts if part).strip()
    data = message.get("data")
    if isinstance(data, dict):
        nested = data.get("content")
        if isinstance(nested, str):
            return nested
        if isinstance(nested, list):
            parts = []
            for item in nested:
                if isinstance(item, str):
                    parts.append(item)
                elif isinstance(item, dict):
                    text = item.get("text")
                    if isinstance(text, str):
                        parts.append(text)
            return " ".join(part for part in parts if part).strip()
    return ""


def _message_role(message: dict) -> str:
    if not isinstance(message, dict):
        return ""
    role = message.get("role") or message.get("type")
    if isinstance(role, str) and role:
        return role.lower()
    data = message.get("data")
    if isinstance(data, dict):
        role = data.get("role") or data.get("type")
        if isinstance(role, str):
            return role.lower()
    return ""


def _context_from_values(values: dict) -> str:
    docs = values.get("retrieved_docs")
    if not isinstance(docs, list):
        return ""
    chunks: list[str] = []
    for item in docs[:8]:
        if not isinstance(item, dict):
            continue
        text = item.get("page_content")
        if isinstance(text, str) and text.strip():
            chunks.append(text.strip())
    return "\n".join(chunks)


def _latest_ai_answer(values: dict) -> str:
    messages = values.get("messages")
    if not isinstance(messages, list):
        return ""
    for message in reversed(messages):
        if not isinstance(message, dict):
            continue
        role = _message_role(message)
        if role not in {"ai", "assistant"}:
            continue
        text = _extract_text_from_message(message).strip()
        if text:
            return text
    return ""


def _score_overlap(answer_text: str, context_text: str) -> float:
    answer_tokens = set(_tokenize(answer_text))
    context_tokens = set(_tokenize(context_text))
    if not answer_tokens or not context_tokens:
        return 0.0
    overlap = len(answer_tokens.intersection(context_tokens))
    denom = max(1, min(len(answer_tokens), 80))
    return max(0.0, min(1.0, float(overlap) / float(denom)))


def _cosine_similarity(left: Counter[str], right: Counter[str]) -> float:
    if not left or not right:
        return 0.0
    common = set(left.keys()).intersection(set(right.keys()))
    dot = sum(float(left[token]) * float(right[token]) for token in common)
    left_norm = math.sqrt(sum(float(value * value) for value in left.values()))
    right_norm = math.sqrt(sum(float(value * value) for value in right.values()))
    if left_norm <= 0 or right_norm <= 0:
        return 0.0
    return max(0.0, min(1.0, dot / (left_norm * right_norm)))


def _semantic_groundedness(answer_text: str, context_text: str) -> float:
    answer_tokens = _tokenize(answer_text)
    context_tokens = _tokenize(context_text)
    if not answer_tokens or not context_tokens:
        return 0.0
    answer_counter = Counter(answer_tokens)
    context_counter = Counter(context_tokens)
    token_cosine = _cosine_similarity(answer_counter, context_counter)
    answer_bigrams = Counter(
        [f"{answer_tokens[idx]}::{answer_tokens[idx + 1]}" for idx in range(0, max(0, len(answer_tokens) - 1))]
    )
    context_bigrams = Counter(
        [f"{context_tokens[idx]}::{context_tokens[idx + 1]}" for idx in range(0, max(0, len(context_tokens) - 1))]
    )
    bigram_cosine = _cosine_similarity(answer_bigrams, context_bigrams)
    return max(0.0, min(1.0, (0.7 * token_cosine) + (0.3 * bigram_cosine)))


def _retrieved_docs_from_values(values: dict) -> list[dict]:
    docs = values.get("retrieved_docs")
    if not isinstance(docs, list):
        return []
    normalized: list[dict] = []
    for item in docs[:24]:
        if not isinstance(item, dict):
            continue
        normalized.append(item)
    return normalized


def _citation_support_score(citations: list[str], retrieved_docs: list[dict], hits: list[RetrievalLogHit]) -> float:
    if not citations:
        return 0.0
    support_chunks: list[str] = []
    for item in retrieved_docs:
        text = str(item.get("page_content") or "").strip().lower()
        metadata = item.get("metadata")
        meta_text = json.dumps(metadata if isinstance(metadata, dict) else {}, ensure_ascii=True, default=str).lower()
        if text:
            support_chunks.append(text)
        if meta_text:
            support_chunks.append(meta_text)
    for hit in hits:
        content_uri = str(hit.content_uri or "").strip().lower()
        if content_uri:
            support_chunks.append(content_uri)
    if not support_chunks:
        return 0.0
    def _canonical(text: str) -> str:
        return re.sub(r"[^a-z0-9]+", "", str(text or "").lower())

    supported = 0
    for citation in citations:
        needle = str(citation or "").strip().lower()
        canonical_needle = _canonical(needle)
        if needle and any((needle in chunk) or (canonical_needle and canonical_needle in _canonical(chunk)) for chunk in support_chunks):
            supported += 1
    return max(0.0, min(1.0, float(supported) / float(max(1, len(citations)))))


def _recall_at_k(ranked_ids: list[str], relevant_ids: set[str], k: int) -> float:
    if not relevant_ids or k <= 0:
        return 0.0
    hit_count = len([item for item in ranked_ids[:k] if item in relevant_ids])
    return max(0.0, min(1.0, float(hit_count) / float(len(relevant_ids))))


def _mrr(ranked_ids: list[str], relevant_ids: set[str]) -> float:
    if not relevant_ids:
        return 0.0
    for idx, value in enumerate(ranked_ids, start=1):
        if value in relevant_ids:
            return 1.0 / float(idx)
    return 0.0


def _ndcg_at_k(ranked_ids: list[str], relevant_ids: set[str], k: int) -> float:
    if not relevant_ids or k <= 0:
        return 0.0
    dcg = 0.0
    for i, value in enumerate(ranked_ids[:k], start=1):
        if value in relevant_ids:
            dcg += 1.0 / math.log2(float(i + 1))
    ideal_hits = min(k, len(relevant_ids))
    if ideal_hits <= 0:
        return 0.0
    idcg = sum((1.0 / math.log2(float(i + 1))) for i in range(1, ideal_hits + 1))
    if idcg <= 0:
        return 0.0
    return max(0.0, min(1.0, dcg / idcg))


class RetrievalEvaluationService:
    def __init__(self, db: Session):
        self.db = db

    def create_benchmark_suite(self, tenant_id: str, payload: BenchmarkSuiteCreateRequest) -> BenchmarkSuiteItem:
        existing = (
            self.db.execute(
                select(BenchmarkSuite).where(
                    BenchmarkSuite.tenant_id == tenant_id,
                    BenchmarkSuite.suite_name == payload.suite_name.strip(),
                    BenchmarkSuite.suite_version == payload.suite_version.strip(),
                )
            )
            .scalars()
            .first()
        )
        if existing is not None:
            raise AppException("Benchmark suite version already exists", 409, "benchmark_suite_exists")
        row = BenchmarkSuite(
            tenant_id=tenant_id,
            suite_name=payload.suite_name.strip(),
            suite_version=payload.suite_version.strip(),
            description=payload.description,
            revision_under_test=payload.revision_under_test,
            is_active=True,
        )
        self.db.add(row)
        self.db.commit()
        self.db.refresh(row)
        return BenchmarkSuiteItem(
            id=row.id,
            tenant_id=row.tenant_id,
            suite_name=row.suite_name,
            suite_version=row.suite_version,
            description=row.description,
            revision_under_test=row.revision_under_test,
            is_active=bool(row.is_active),
            case_count=0,
            created_at=row.created_at,
        )

    def list_benchmark_suites(self, tenant_id: str) -> list[BenchmarkSuiteItem]:
        rows = (
            self.db.execute(
                select(BenchmarkSuite).where(BenchmarkSuite.tenant_id == tenant_id).order_by(desc(BenchmarkSuite.created_at))
            )
            .scalars()
            .all()
        )
        if not rows:
            return []
        suite_ids = [row.id for row in rows]
        counts = (
            self.db.execute(
                select(BenchmarkCase.suite_id, func.count(BenchmarkCase.id))
                .where(BenchmarkCase.suite_id.in_(suite_ids))
                .group_by(BenchmarkCase.suite_id)
            )
            .all()
        )
        count_map = {str(suite_id): int(count or 0) for suite_id, count in counts}
        return [
            BenchmarkSuiteItem(
                id=row.id,
                tenant_id=row.tenant_id,
                suite_name=row.suite_name,
                suite_version=row.suite_version,
                description=row.description,
                revision_under_test=row.revision_under_test,
                is_active=bool(row.is_active),
                case_count=int(count_map.get(row.id, 0)),
                created_at=row.created_at,
            )
            for row in rows
        ]

    def upsert_benchmark_cases(
        self,
        tenant_id: str,
        suite_id: str,
        cases: list[BenchmarkCaseInput],
    ) -> list[BenchmarkCaseItem]:
        suite = (
            self.db.execute(
                select(BenchmarkSuite).where(BenchmarkSuite.id == suite_id, BenchmarkSuite.tenant_id == tenant_id)
            )
            .scalars()
            .first()
        )
        if suite is None:
            raise AppException("Benchmark suite not found", 404, "benchmark_suite_not_found")
        if not cases:
            return []
        existing_rows = (
            self.db.execute(
                select(BenchmarkCase).where(BenchmarkCase.suite_id == suite_id)
            )
            .scalars()
            .all()
        )
        existing_map = {str(row.case_key): row for row in existing_rows}
        saved_rows: list[BenchmarkCase] = []
        for item in cases:
            key = str(item.case_key).strip()
            if not key:
                continue
            row = existing_map.get(key)
            if row is None:
                row = BenchmarkCase(
                    suite_id=suite_id,
                    tenant_id=tenant_id,
                    case_key=key,
                )
            row.scenario_type = str(item.scenario_type or "general").strip().lower() or "general"
            row.query_text = str(item.query_text or "").strip()
            row.expected_document_ids = [str(value) for value in item.expected_document_ids if str(value)]
            row.expected_citations = [str(value).lower() for value in item.expected_citations if str(value)]
            row.expected_sections = [str(value).lower() for value in item.expected_sections if str(value)]
            row.required_acl_tags = [str(value) for value in item.required_acl_tags if str(value)]
            row.target_answer_constraints = item.target_answer_constraints if isinstance(item.target_answer_constraints, dict) else {}
            row.content_family = str(item.content_family or "").strip().lower() or None
            row.retrieval_revision = str(item.retrieval_revision or "").strip() or None
            row.index_revision = str(item.index_revision or "").strip() or None
            row.is_enabled = bool(item.is_enabled)
            self.db.add(row)
            saved_rows.append(row)
        self.db.commit()
        for row in saved_rows:
            self.db.refresh(row)
        return [
            BenchmarkCaseItem(
                id=row.id,
                suite_id=row.suite_id,
                tenant_id=row.tenant_id,
                case_key=row.case_key,
                scenario_type=row.scenario_type,
                query_text=row.query_text,
                expected_document_ids=list(row.expected_document_ids or []),
                expected_citations=list(row.expected_citations or []),
                expected_sections=list(row.expected_sections or []),
                required_acl_tags=list(row.required_acl_tags or []),
                target_answer_constraints=row.target_answer_constraints if isinstance(row.target_answer_constraints, dict) else {},
                content_family=row.content_family,
                retrieval_revision=row.retrieval_revision,
                index_revision=row.index_revision,
                is_enabled=bool(row.is_enabled),
                created_at=row.created_at,
            )
            for row in saved_rows
        ]

    def _load_logs(self, tenant_id: str, request: RetrievalEvaluationRequest) -> list[RetrievalLog]:
        predicates = [RetrievalLog.tenant_id == tenant_id]
        ids = [str(item).strip() for item in request.retrieval_log_ids if str(item).strip()]
        if ids:
            predicates.append(RetrievalLog.id.in_(ids))
        if request.date_from is not None:
            predicates.append(RetrievalLog.created_at >= request.date_from)
        if request.date_to is not None:
            predicates.append(RetrievalLog.created_at <= request.date_to)
        query = (
            select(RetrievalLog)
            .where(and_(*predicates))
            .order_by(desc(RetrievalLog.created_at), desc(RetrievalLog.id))
            .limit(int(request.limit))
        )
        return list(self.db.execute(query).scalars().all())

    def _load_cases(self, tenant_id: str, request: RetrievalEvaluationRequest) -> tuple[BenchmarkSuite | None, list[BenchmarkCase]]:
        suite_id = str(request.benchmark_suite_id or "").strip()
        if not suite_id:
            return None, []
        suite_query = select(BenchmarkSuite).where(
            BenchmarkSuite.id == suite_id,
            BenchmarkSuite.tenant_id == tenant_id,
        )
        if request.benchmark_suite_version:
            suite_query = suite_query.where(BenchmarkSuite.suite_version == str(request.benchmark_suite_version))
        suite = self.db.execute(suite_query).scalars().first()
        if suite is None:
            raise AppException("Benchmark suite not found", 404, "benchmark_suite_not_found")
        rows = (
            self.db.execute(
                select(BenchmarkCase)
                .where(
                    BenchmarkCase.tenant_id == tenant_id,
                    BenchmarkCase.suite_id == suite.id,
                    BenchmarkCase.is_enabled.is_(True),
                )
                .order_by(BenchmarkCase.case_key)
            )
            .scalars()
            .all()
        )
        return suite, list(rows)

    def _hits_for_log(self, retrieval_log_id: str) -> list[RetrievalLogHit]:
        rows = (
            self.db.execute(
                select(RetrievalLogHit)
                .where(
                    RetrievalLogHit.retrieval_log_id == retrieval_log_id,
                    RetrievalLogHit.hit_stage == "final_context",
                )
                .order_by(RetrievalLogHit.rank_position)
            )
            .scalars()
            .all()
        )
        return list(rows)

    def _store_benchmark_run(
        self,
        tenant_id: str,
        suite: BenchmarkSuite | None,
        request: RetrievalEvaluationRequest,
        report: RetrievalEvaluationReport,
    ) -> str | None:
        if suite is None:
            return None
        run = BenchmarkRun(
            tenant_id=tenant_id,
            suite_id=suite.id,
            suite_version=suite.suite_version,
            retrieval_revision=request.retrieval_revision,
            index_revision=request.index_revision,
            run_status="completed",
            total_cases=int(report.summary.total_cases),
            passed_cases=int(report.summary.passed_cases),
            summary_json=report.summary.model_dump(mode="json"),
        )
        self.db.add(run)
        self.db.flush()
        results: list[BenchmarkRunCaseResult] = []
        for case in report.cases:
            if not case.benchmark_case_id:
                continue
            results.append(
                BenchmarkRunCaseResult(
                    run_id=run.id,
                    case_id=case.benchmark_case_id,
                    retrieval_log_id=case.retrieval_log_id,
                    recall_at_k=float(case.recall_at_k),
                    mrr=float(case.mrr),
                    ndcg=float(case.ndcg),
                    groundedness=float(case.groundedness_score),
                    citation_precision=float(case.citation_precision),
                    passed=bool(case.passed),
                    failure_categories=list(case.failure_reasons),
                    details_json={
                        "scenario_type": case.scenario_type,
                        "revision_under_test": case.revision_under_test,
                        "semantic_groundedness_score": case.semantic_groundedness_score,
                        "citation_support_score": case.citation_support_score,
                    },
                )
            )
        if results:
            self.db.add_all(results)
        self.db.commit()
        return run.id

    def _values_for_run(self, thread_id: str | None, run_id: str | None) -> dict:
        if not thread_id:
            return {}
        thread = (
            self.db.execute(select(Thread).where(Thread.thread_id == thread_id))
            .scalars()
            .first()
        )
        if thread is None:
            return {}
        history: list[dict] = []
        if isinstance(getattr(thread, "state_manifest_uri", None), str) and thread.state_manifest_uri:
            payload = thread_state_storage.load_manifest_by_uri(thread.state_manifest_uri, db=self.db)
            manifest_history = payload.get("history") if isinstance(payload, dict) else None
            if isinstance(manifest_history, list):
                history = manifest_history
        if run_id:
            for entry in history:
                if not isinstance(entry, dict):
                    continue
                metadata = entry.get("metadata")
                if not isinstance(metadata, dict):
                    continue
                if str(metadata.get("run_id") or "") != str(run_id):
                    continue
                values = entry.get("values")
                if isinstance(values, dict):
                    return values
        if isinstance(getattr(thread, "state_manifest_uri", None), str) and thread.state_manifest_uri:
            payload = thread_state_storage.load_manifest_by_uri(thread.state_manifest_uri, db=self.db)
            latest_values = payload.get("latest_values") if isinstance(payload, dict) else None
            if isinstance(latest_values, dict):
                return latest_values
        return {}

    def run_evaluation(self, tenant_id: str, request: RetrievalEvaluationRequest) -> RetrievalEvaluationReport:
        logs = self._load_logs(tenant_id=tenant_id, request=request)
        suite, benchmark_cases = self._load_cases(tenant_id=tenant_id, request=request)
        rank_k = max(1, int(request.rank_k or 5))
        min_recall_at_k = float(request.min_recall_at_k if request.min_recall_at_k is not None else 0.5)
        min_mrr = float(request.min_mrr if request.min_mrr is not None else 0.3)
        min_ndcg = float(request.min_ndcg if request.min_ndcg is not None else 0.45)
        min_groundedness = float(request.min_groundedness_score if request.min_groundedness_score is not None else 0.35)
        min_semantic_groundedness = float(
            request.min_semantic_groundedness_score if request.min_semantic_groundedness_score is not None else 0.45
        )
        min_citation_precision = float(
            request.min_citation_precision if request.min_citation_precision is not None else 0.6
        )
        min_citation_support = float(
            request.min_citation_support_score if request.min_citation_support_score is not None else 0.6
        )
        min_pass_rate = float(request.min_pass_rate if request.min_pass_rate is not None else 0.85)
        thresholds = {
            "rank_k": rank_k,
            "min_recall_at_k": min_recall_at_k,
            "min_mrr": min_mrr,
            "min_ndcg": min_ndcg,
            "min_groundedness_score": min_groundedness,
            "min_semantic_groundedness_score": min_semantic_groundedness,
            "min_citation_precision": min_citation_precision,
            "min_citation_support_score": min_citation_support,
            "min_pass_rate": min_pass_rate,
            "require_nonzero_retrieval": bool(request.require_nonzero_retrieval),
        }
        cases: list[RetrievalEvaluationCaseItem] = []
        log_by_query: dict[str, list[RetrievalLog]] = {}
        for row in logs:
            key = str(row.query_text or "").strip().lower()
            log_by_query.setdefault(key, []).append(row)

        if benchmark_cases:
            evaluation_inputs: list[tuple[BenchmarkCase | None, RetrievalLog | None]] = []
            for case in benchmark_cases:
                query_key = str(case.query_text or "").strip().lower()
                candidates = log_by_query.get(query_key, [])
                selected_log = None
                for candidate in candidates:
                    selected_log = candidate
                    break
                evaluation_inputs.append((case, selected_log))
        else:
            evaluation_inputs = [(None, row) for row in logs]

        for benchmark_case, row in evaluation_inputs:
            if row is None:
                failures = ["missing_execution"]
                cases.append(
                    RetrievalEvaluationCaseItem(
                        benchmark_case_id=benchmark_case.id if benchmark_case else None,
                        benchmark_case_key=benchmark_case.case_key if benchmark_case else None,
                        scenario_type=benchmark_case.scenario_type if benchmark_case else None,
                        retrieval_log_id=None,
                        thread_id=None,
                        run_id=None,
                        query_text=str(benchmark_case.query_text or "") if benchmark_case else "",
                        retrieved_count=0,
                        answer_found=False,
                        answer_citation_count=0,
                        citation_precision=0.0,
                        citation_coverage_score=0.0,
                        answer_context_overlap_score=0.0,
                        semantic_groundedness_score=0.0,
                        citation_support_score=0.0,
                        recall_at_k=0.0,
                        mrr=0.0,
                        ndcg=0.0,
                        groundedness_score=0.0,
                        passed=False,
                        failure_reasons=failures,
                        revision_under_test={
                            "retrieval_revision": request.retrieval_revision or (benchmark_case.retrieval_revision if benchmark_case else None),
                            "index_revision": request.index_revision or (benchmark_case.index_revision if benchmark_case else None),
                        },
                        expected_document_ids=list(benchmark_case.expected_document_ids or []) if benchmark_case else [],
                    )
                )
                continue
            values = self._values_for_run(thread_id=row.thread_id, run_id=row.run_id)
            answer_text = _latest_ai_answer(values)
            context_text = _context_from_values(values)
            retrieved_docs_payload = _retrieved_docs_from_values(values)
            citations = _extract_citations(answer_text)
            citation_count = len(citations)
            expected_citations = (
                [str(item).lower() for item in (benchmark_case.expected_citations or []) if str(item).strip()]
                if benchmark_case is not None
                else []
            )
            if expected_citations:
                citation_hits = len([item for item in citations if item in set(expected_citations)])
                citation_precision = float(citation_hits) / float(max(1, len(citations)))
            else:
                citation_precision = 1.0 if citation_count > 0 else 0.0

            hits = self._hits_for_log(row.id)
            citation_support = _citation_support_score(citations, retrieved_docs_payload, hits)
            ranked_doc_ids: list[str] = []
            for hit in hits:
                value = str(hit.document_id or hit.document_version_id or "").strip()
                if value:
                    ranked_doc_ids.append(value)
            expected_doc_ids = (
                [str(item) for item in (benchmark_case.expected_document_ids or []) if str(item).strip()]
                if benchmark_case is not None
                else []
            )
            relevant_ids = set(expected_doc_ids)
            recall_at_k = _recall_at_k(ranked_doc_ids, relevant_ids, rank_k) if relevant_ids else 0.0
            mrr = _mrr(ranked_doc_ids, relevant_ids) if relevant_ids else 0.0
            ndcg = _ndcg_at_k(ranked_doc_ids, relevant_ids, rank_k) if relevant_ids else 0.0
            overlap_score = _score_overlap(answer_text, context_text)
            semantic_score = _semantic_groundedness(answer_text, context_text)
            groundedness = (
                (0.45 * semantic_score)
                + (0.25 * overlap_score)
                + (0.15 * citation_support)
                + (0.15 * (1.0 if recall_at_k > 0 else 0.0))
            )
            failures: list[str] = []
            if request.require_nonzero_retrieval and int(row.retrieved_count or 0) <= 0:
                failures.append("no_retrieved_docs")
            if not answer_text.strip():
                failures.append("answer_missing")
            if expected_doc_ids and recall_at_k < min_recall_at_k:
                failures.append("recall_at_k_below_threshold")
            if expected_doc_ids and mrr < min_mrr:
                failures.append("mrr_below_threshold")
            if expected_doc_ids and ndcg < min_ndcg:
                failures.append("ndcg_below_threshold")
            if citation_precision < min_citation_precision:
                failures.append("citation_precision_below_threshold")
            if citation_support < min_citation_support:
                failures.append("citation_support_below_threshold")
            if semantic_score < min_semantic_groundedness:
                failures.append("semantic_groundedness_below_threshold")
            if groundedness < min_groundedness:
                failures.append("groundedness_below_threshold")
            if benchmark_case is not None and benchmark_case.scenario_type == "acl":
                flags = row.request_flags if isinstance(row.request_flags, dict) else {}
                if not flags:
                    failures.append("acl_validation_unavailable")
            if benchmark_case is not None and benchmark_case.scenario_type == "section":
                expected_sections = [str(item).lower() for item in (benchmark_case.expected_sections or []) if str(item).strip()]
                if expected_sections:
                    section_hit = False
                    for hit in hits:
                        uri = str(hit.content_uri or "").lower()
                        if any(section in uri for section in expected_sections):
                            section_hit = True
                            break
                    if not section_hit:
                        failures.append("section_target_not_retrieved")
            if benchmark_case is not None and benchmark_case.scenario_type == "tabular":
                flags = row.request_flags if isinstance(row.request_flags, dict) else {}
                query_intent = str(flags.get("query_intent") or "").strip().lower()
                if query_intent == "document_name":
                    failures.append("tabular_query_misclassified")
            passed = len(failures) == 0
            cases.append(
                RetrievalEvaluationCaseItem(
                    benchmark_case_id=benchmark_case.id if benchmark_case else None,
                    benchmark_case_key=benchmark_case.case_key if benchmark_case else None,
                    scenario_type=benchmark_case.scenario_type if benchmark_case else None,
                    retrieval_log_id=row.id,
                    thread_id=row.thread_id,
                    run_id=row.run_id,
                    query_text=row.query_text,
                    retrieved_count=int(row.retrieved_count or 0),
                    answer_found=bool(answer_text.strip()),
                    answer_citation_count=citation_count,
                    citation_precision=round(citation_precision, 4),
                    citation_coverage_score=round(citation_precision, 4),
                    answer_context_overlap_score=round(overlap_score, 4),
                    semantic_groundedness_score=round(semantic_score, 4),
                    citation_support_score=round(citation_support, 4),
                    recall_at_k=round(recall_at_k, 4),
                    mrr=round(mrr, 4),
                    ndcg=round(ndcg, 4),
                    groundedness_score=round(groundedness, 4),
                    passed=passed,
                    failure_reasons=failures,
                    revision_under_test={
                        "retrieval_revision": request.retrieval_revision
                        or (benchmark_case.retrieval_revision if benchmark_case is not None else None),
                        "index_revision": request.index_revision
                        or (benchmark_case.index_revision if benchmark_case is not None else None),
                    },
                    expected_document_ids=expected_doc_ids,
                )
            )
        total_cases = len(cases)
        passed_cases = len([item for item in cases if item.passed])
        failed_cases = total_cases - passed_cases
        pass_rate = (float(passed_cases) / float(total_cases)) if total_cases else 0.0
        avg_recall = (sum(item.recall_at_k for item in cases) / float(total_cases)) if total_cases else 0.0
        avg_mrr = (sum(item.mrr for item in cases) / float(total_cases)) if total_cases else 0.0
        avg_ndcg = (sum(item.ndcg for item in cases) / float(total_cases)) if total_cases else 0.0
        avg_groundedness = (
            sum(item.groundedness_score for item in cases) / float(total_cases)
            if total_cases
            else 0.0
        )
        avg_semantic_groundedness = (
            sum(item.semantic_groundedness_score for item in cases) / float(total_cases)
            if total_cases
            else 0.0
        )
        avg_citation_precision = (
            sum(item.citation_precision for item in cases) / float(total_cases)
            if total_cases
            else 0.0
        )
        avg_citation_support = (
            sum(item.citation_support_score for item in cases) / float(total_cases)
            if total_cases
            else 0.0
        )
        failure_counts: dict[str, int] = {}
        for item in cases:
            for reason in item.failure_reasons:
                failure_counts[str(reason)] = int(failure_counts.get(str(reason), 0)) + 1
        benchmark_case_count = len(benchmark_cases)
        evaluated_benchmark_cases = len([item for item in cases if item.benchmark_case_id])
        benchmark_coverage_rate = (
            float(evaluated_benchmark_cases) / float(benchmark_case_count)
            if benchmark_case_count > 0
            else 1.0
        )
        passed_gate = total_cases > 0 and pass_rate >= min_pass_rate
        if benchmark_case_count > 0 and benchmark_coverage_rate < 1.0:
            passed_gate = False
        summary = RetrievalEvaluationSummary(
            total_cases=total_cases,
            passed_cases=passed_cases,
            failed_cases=failed_cases,
            pass_rate=round(pass_rate, 4),
            avg_recall_at_k=round(avg_recall, 4),
            avg_mrr=round(avg_mrr, 4),
            avg_ndcg=round(avg_ndcg, 4),
            avg_groundedness_score=round(avg_groundedness, 4),
            avg_semantic_groundedness_score=round(avg_semantic_groundedness, 4),
            avg_citation_precision=round(avg_citation_precision, 4),
            avg_citation_support_score=round(avg_citation_support, 4),
            failure_category_counts=failure_counts,
            thresholds=thresholds,
            passed_gate=passed_gate,
            benchmark_coverage_rate=round(benchmark_coverage_rate, 4),
        )
        logger.info(
            "retrieval.evaluation.completed tenant_id=%s total=%s pass_rate=%.4f gate=%s",
            tenant_id,
            total_cases,
            pass_rate,
            passed_gate,
        )
        report = RetrievalEvaluationReport(
            tenant_id=tenant_id,
            generated_at=datetime.now(timezone.utc),
            benchmark_suite_id=suite.id if suite else None,
            benchmark_suite_version=suite.suite_version if suite else None,
            revision_under_test={
                "retrieval_revision": request.retrieval_revision or (suite.revision_under_test if suite else None),
                "index_revision": request.index_revision,
            },
            summary=summary,
            cases=cases,
        )
        run_id = self._store_benchmark_run(
            tenant_id=tenant_id,
            suite=suite,
            request=request,
            report=report,
        )
        if run_id:
            report.benchmark_run_id = run_id
        return report
