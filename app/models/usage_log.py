from datetime import datetime
from uuid import uuid4

from sqlalchemy import Column, DateTime, Float, ForeignKey, Integer, String

from app.core.database import Base

REQUEST_TYPE_ROUTE_QUERY = "route_query"
REQUEST_TYPE_REWRITE_QUESTION = "rewrite_question"
REQUEST_TYPE_GENERATE_QUERIES = "generate_queries"
REQUEST_TYPE_RERANK_DOCUMENTS = "rerank_documents"
REQUEST_TYPE_GENERATE_ANSWER = "generate_answer"
REQUEST_TYPE_CHAT_ONLY = "chat_only"
REQUEST_TYPE_FALLBACK_ANSWER = "fallback_answer"
REQUEST_TYPE_EMBEDDING = "embedding"

USAGE_REQUEST_TYPES = (
    REQUEST_TYPE_ROUTE_QUERY,
    REQUEST_TYPE_REWRITE_QUESTION,
    REQUEST_TYPE_GENERATE_QUERIES,
    REQUEST_TYPE_RERANK_DOCUMENTS,
    REQUEST_TYPE_GENERATE_ANSWER,
    REQUEST_TYPE_CHAT_ONLY,
    REQUEST_TYPE_FALLBACK_ANSWER,
    REQUEST_TYPE_EMBEDDING,
)


class UsageLog(Base):
    __tablename__ = "usage_logs"

    id = Column(String(36), primary_key=True, default=lambda: str(uuid4()))
    user_id = Column(String(36), nullable=True, index=True)
    thread_id = Column(String(36), nullable=True, index=True)
    run_id = Column(String(36), nullable=True, index=True)
    provider_id = Column(String(36), ForeignKey("llm_providers.id"), nullable=True, index=True)
    model_id = Column(String(36), ForeignKey("llm_models.id"), nullable=True, index=True)
    request_type = Column(String(50), nullable=False)
    prompt_tokens = Column(Integer, nullable=False, default=0)
    completion_tokens = Column(Integer, nullable=False, default=0)
    total_tokens = Column(Integer, nullable=False, default=0)
    cost = Column(Float, nullable=True)
    created_at = Column(DateTime, default=datetime.utcnow, nullable=False)
