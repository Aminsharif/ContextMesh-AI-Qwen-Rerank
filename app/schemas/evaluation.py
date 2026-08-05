from datetime import datetime

from pydantic import BaseModel, ConfigDict, Field

_STRICT = ConfigDict(extra="forbid")


class BenchmarkSuiteCreateRequest(BaseModel):
    model_config = _STRICT

    suite_name: str = Field(min_length=1, max_length=120)
    suite_version: str = Field(default="v1", min_length=1, max_length=40)
    description: str | None = None
    revision_under_test: str | None = Field(default=None, max_length=128)


class BenchmarkCaseInput(BaseModel):
    model_config = _STRICT

    case_key: str = Field(min_length=1, max_length=120)
    scenario_type: str = Field(default="general", min_length=1, max_length=40)
    query_text: str = Field(min_length=1)
    expected_document_ids: list[str] = Field(default_factory=list)
    expected_citations: list[str] = Field(default_factory=list)
    expected_sections: list[str] = Field(default_factory=list)
    required_acl_tags: list[str] = Field(default_factory=list)
    target_answer_constraints: dict = Field(default_factory=dict)
    content_family: str | None = Field(default=None, max_length=40)
    retrieval_revision: str | None = Field(default=None, max_length=128)
    index_revision: str | None = Field(default=None, max_length=128)
    is_enabled: bool = True


class BenchmarkSuiteItem(BaseModel):
    id: str
    tenant_id: str
    suite_name: str
    suite_version: str
    description: str | None
    revision_under_test: str | None
    is_active: bool
    case_count: int = 0
    created_at: datetime


class BenchmarkCaseItem(BaseModel):
    id: str
    suite_id: str
    tenant_id: str
    case_key: str
    scenario_type: str
    query_text: str
    expected_document_ids: list[str] = Field(default_factory=list)
    expected_citations: list[str] = Field(default_factory=list)
    expected_sections: list[str] = Field(default_factory=list)
    required_acl_tags: list[str] = Field(default_factory=list)
    target_answer_constraints: dict = Field(default_factory=dict)
    content_family: str | None = None
    retrieval_revision: str | None = None
    index_revision: str | None = None
    is_enabled: bool = True
    created_at: datetime


class RetrievalEvaluationRequest(BaseModel):
    model_config = _STRICT

    tenant_id: str | None = None
    retrieval_log_ids: list[str] = Field(default_factory=list)
    benchmark_suite_id: str | None = None
    benchmark_suite_version: str | None = None
    retrieval_revision: str | None = None
    index_revision: str | None = None
    date_from: datetime | None = None
    date_to: datetime | None = None
    limit: int = Field(default=200, ge=1, le=5000)
    rank_k: int = Field(default=5, ge=1, le=50)
    min_recall_at_k: float | None = Field(default=None, ge=0.0, le=1.0)
    min_mrr: float | None = Field(default=None, ge=0.0, le=1.0)
    min_ndcg: float | None = Field(default=None, ge=0.0, le=1.0)
    min_groundedness_score: float | None = Field(default=None, ge=0.0, le=1.0)
    min_semantic_groundedness_score: float | None = Field(default=None, ge=0.0, le=1.0)
    min_citation_precision: float | None = Field(default=None, ge=0.0, le=1.0)
    min_citation_support_score: float | None = Field(default=None, ge=0.0, le=1.0)
    min_pass_rate: float | None = Field(default=None, ge=0.0, le=1.0)
    require_nonzero_retrieval: bool = True


class RetrievalEvaluationCaseItem(BaseModel):
    benchmark_case_id: str | None = None
    benchmark_case_key: str | None = None
    scenario_type: str | None = None
    retrieval_log_id: str | None = None
    thread_id: str | None
    run_id: str | None
    query_text: str
    retrieved_count: int
    answer_found: bool
    answer_citation_count: int = 0
    citation_precision: float
    citation_coverage_score: float = 0.0
    answer_context_overlap_score: float = 0.0
    semantic_groundedness_score: float = 0.0
    citation_support_score: float = 0.0
    recall_at_k: float
    mrr: float
    ndcg: float
    groundedness_score: float
    passed: bool
    failure_reasons: list[str] = Field(default_factory=list)
    revision_under_test: dict = Field(default_factory=dict)
    expected_document_ids: list[str] = Field(default_factory=list)


class RetrievalEvaluationSummary(BaseModel):
    total_cases: int
    passed_cases: int
    failed_cases: int
    pass_rate: float
    avg_recall_at_k: float
    avg_mrr: float
    avg_ndcg: float
    avg_groundedness_score: float
    avg_semantic_groundedness_score: float
    avg_citation_precision: float
    avg_citation_support_score: float
    failure_category_counts: dict = Field(default_factory=dict)
    thresholds: dict
    passed_gate: bool
    benchmark_coverage_rate: float = 0.0


class RetrievalEvaluationReport(BaseModel):
    tenant_id: str
    generated_at: datetime
    benchmark_run_id: str | None = None
    benchmark_suite_id: str | None = None
    benchmark_suite_version: str | None = None
    revision_under_test: dict = Field(default_factory=dict)
    summary: RetrievalEvaluationSummary
    cases: list[RetrievalEvaluationCaseItem] = Field(default_factory=list)
