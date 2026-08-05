from datetime import datetime
from uuid import uuid4

from sqlalchemy import Boolean, Column, DateTime, Float, ForeignKey, Index, JSON, String

from app.core.database import Base


class BenchmarkRunCaseResult(Base):
    __tablename__ = "benchmark_run_case_results"

    id = Column(String(36), primary_key=True, default=lambda: str(uuid4()))
    run_id = Column(String(36), ForeignKey("benchmark_runs.id"), nullable=False, index=True)
    case_id = Column(String(36), ForeignKey("benchmark_cases.id"), nullable=False, index=True)
    retrieval_log_id = Column(String(36), ForeignKey("retrieval_logs.id"), nullable=True, index=True)
    recall_at_k = Column(Float, nullable=False, default=0.0)
    mrr = Column(Float, nullable=False, default=0.0)
    ndcg = Column(Float, nullable=False, default=0.0)
    groundedness = Column(Float, nullable=False, default=0.0)
    citation_precision = Column(Float, nullable=False, default=0.0)
    passed = Column(Boolean, nullable=False, default=False)
    failure_categories = Column(JSON, nullable=False, default=list)
    details_json = Column(JSON, nullable=False, default=dict)
    created_at = Column(DateTime, default=datetime.utcnow, nullable=False)

    __table_args__ = (
        Index("ix_benchmark_run_case_results_run_case", "run_id", "case_id", unique=True),
    )
