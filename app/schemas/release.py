from datetime import datetime

from pydantic import BaseModel, ConfigDict, Field


class ReleaseReadinessRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    tenant_id: str | None = None
    benchmark_suite_id: str | None = None
    benchmark_suite_version: str | None = None
    retrieval_revision: str | None = None
    index_revision: str | None = None
    min_benchmark_coverage_rate: float = Field(default=0.9, ge=0.0, le=1.0)
    window_minutes: int = Field(default=1440, ge=1, le=10080)
    evaluation_limit: int = Field(default=300, ge=1, le=5000)
    min_groundedness_score: float | None = Field(default=None, ge=0.0, le=1.0)
    min_semantic_groundedness_score: float | None = Field(default=None, ge=0.0, le=1.0)
    min_citation_precision: float | None = Field(default=None, ge=0.0, le=1.0)
    min_citation_support_score: float | None = Field(default=None, ge=0.0, le=1.0)
    min_recall_at_k: float | None = Field(default=None, ge=0.0, le=1.0)
    min_mrr: float | None = Field(default=None, ge=0.0, le=1.0)
    min_ndcg: float | None = Field(default=None, ge=0.0, le=1.0)
    min_pass_rate: float | None = Field(default=None, ge=0.0, le=1.0)


class ReleaseReadinessReport(BaseModel):
    tenant_id: str
    generated_at: datetime
    status: str
    release_ready: bool
    blockers: list[str] = Field(default_factory=list)
    checklist: dict = Field(default_factory=dict)
    evidence: dict = Field(default_factory=dict)
