from datetime import datetime
from uuid import uuid4

from sqlalchemy import Boolean, Column, DateTime, Index, String, Text

from app.core.database import Base


class BenchmarkSuite(Base):
    __tablename__ = "benchmark_suites"

    id = Column(String(36), primary_key=True, default=lambda: str(uuid4()))
    tenant_id = Column(String(36), nullable=False, index=True)
    suite_name = Column(String(120), nullable=False, index=True)
    suite_version = Column(String(40), nullable=False, default="v1", index=True)
    description = Column(Text, nullable=True)
    revision_under_test = Column(String(128), nullable=True, index=True)
    is_active = Column(Boolean, nullable=False, default=True)
    created_at = Column(DateTime, default=datetime.utcnow, nullable=False)

    __table_args__ = (
        Index("ix_benchmark_suites_tenant_name_version", "tenant_id", "suite_name", "suite_version", unique=True),
    )
