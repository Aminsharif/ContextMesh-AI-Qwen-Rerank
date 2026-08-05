from datetime import datetime
from uuid import uuid4

from sqlalchemy import Column, DateTime, ForeignKey, Index, Integer, JSON, String

from app.core.database import Base


class BenchmarkRun(Base):
    __tablename__ = "benchmark_runs"

    id = Column(String(36), primary_key=True, default=lambda: str(uuid4()))
    tenant_id = Column(String(36), nullable=False, index=True)
    suite_id = Column(String(36), ForeignKey("benchmark_suites.id"), nullable=False, index=True)
    suite_version = Column(String(40), nullable=False, default="v1")
    retrieval_revision = Column(String(128), nullable=True, index=True)
    index_revision = Column(String(128), nullable=True, index=True)
    run_status = Column(String(30), nullable=False, default="completed", index=True)
    total_cases = Column(Integer, nullable=False, default=0)
    passed_cases = Column(Integer, nullable=False, default=0)
    summary_json = Column(JSON, nullable=False, default=dict)
    created_at = Column(DateTime, default=datetime.utcnow, nullable=False)

    __table_args__ = (
        Index("ix_benchmark_runs_tenant_suite_created", "tenant_id", "suite_id", "created_at"),
    )
