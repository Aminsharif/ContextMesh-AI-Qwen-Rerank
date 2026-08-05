from datetime import datetime
from uuid import uuid4

from sqlalchemy import Boolean, Column, DateTime, Float, ForeignKey, Integer, String

from app.core.database import Base


class LLMModel(Base):
    __tablename__ = "llm_models"

    id = Column(String(36), primary_key=True, default=lambda: str(uuid4()))
    provider_id = Column(String(36), ForeignKey("llm_providers.id"), nullable=False, index=True)
    name = Column(String(255), nullable=False)
    model = Column(String(255), nullable=False)
    model_type = Column(String(20), nullable=True)
    context_size = Column(Integer, nullable=True)
    input_cost = Column(Float, nullable=True)
    output_cost = Column(Float, nullable=True)
    embedding_dimension = Column(Integer, nullable=True)
    is_active = Column(Boolean, default=True, nullable=False)
    created_at = Column(DateTime, default=datetime.utcnow, nullable=False)
    updated_at = Column(DateTime, default=datetime.utcnow, onupdate=datetime.utcnow, nullable=False)
