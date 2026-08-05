from datetime import datetime
from uuid import uuid4

from sqlalchemy import Boolean, Column, DateTime, ForeignKey, Index, JSON, String, Text

from app.core.database import Base


class BenchmarkCase(Base):
    __tablename__ = "benchmark_cases"

    id = Column(String(36), primary_key=True, default=lambda: str(uuid4()))
    suite_id = Column(String(36), ForeignKey("benchmark_suites.id"), nullable=False, index=True)
    tenant_id = Column(String(36), nullable=False, index=True)
    case_key = Column(String(120), nullable=False, index=True)
    scenario_type = Column(String(40), nullable=False, default="general", index=True)
    query_text = Column(Text, nullable=False)
    expected_document_ids = Column(JSON, nullable=False, default=list)
    expected_citations = Column(JSON, nullable=False, default=list)
    expected_sections = Column(JSON, nullable=False, default=list)
    required_acl_tags = Column(JSON, nullable=False, default=list)
    target_answer_constraints = Column(JSON, nullable=False, default=dict)
    content_family = Column(String(40), nullable=True, index=True)
    retrieval_revision = Column(String(128), nullable=True, index=True)
    index_revision = Column(String(128), nullable=True, index=True)
    is_enabled = Column(Boolean, nullable=False, default=True)
    created_at = Column(DateTime, default=datetime.utcnow, nullable=False)

    __table_args__ = (
        Index("ix_benchmark_cases_suite_case_key", "suite_id", "case_key", unique=True),
    )
