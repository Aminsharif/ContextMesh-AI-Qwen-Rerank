from datetime import datetime
from pydantic import BaseModel, Field


class RetrievalLogItem(BaseModel):
    id: str
    tenant_id: str
    user_id: str
    thread_id: str | None
    run_id: str | None
    request_id: str | None
    query_text: str
    rewritten_query_text: str | None
    vector_hit_count: int
    bm25_hit_count: int
    parent_hit_count: int
    retrieved_count: int
    retrieval_latency_ms: int
    created_at: datetime


class RetrievalLogHitItem(BaseModel):
    id: str
    retrieval_log_id: str
    hit_stage: str
    rank_position: int
    document_id: str | None
    document_version_id: str | None
    parent_id: str | None
    child_id: str | None
    score: float | None
    content_uri: str | None
    metadata_digest: str | None
    metadata_json: dict = Field(default_factory=dict)
    created_at: datetime
