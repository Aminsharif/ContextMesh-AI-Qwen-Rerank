import logging
from datetime import datetime
from typing import Optional

from sqlalchemy import desc, func, or_, select
from sqlalchemy.orm import Session

from app.models.llm_model import LLMModel
from app.schemas.common import PAGE_LIMIT_MAX
from app.utils.validators import safe_search_pattern


class LLMModelRepository:
    def __init__(self, db: Session):
        self.db = db
        self.logger = logging.getLogger(__name__)

    def get_by_id(self, model_id: str) -> Optional[LLMModel]:
        self.logger.debug("repo.llm_model.get_by_id model_id=%s", model_id)
        return self.db.execute(
            select(LLMModel).where(LLMModel.id == model_id)
        ).scalar_one_or_none()

    def create(self, model: LLMModel) -> LLMModel:
        self.db.add(model)
        self.db.commit()
        self.db.refresh(model)
        self.logger.info("repo.llm_model.create model_id=%s", model.id)
        return model

    def update(self, model: LLMModel) -> LLMModel:
        model.updated_at = datetime.utcnow()
        self.db.add(model)
        self.db.commit()
        self.db.refresh(model)
        self.logger.info("repo.llm_model.update model_id=%s", model.id)
        return model

    def delete(self, model: LLMModel) -> None:
        self.db.delete(model)
        self.db.commit()
        self.logger.info("repo.llm_model.delete model_id=%s", model.id)

    def list(
        self,
        search: Optional[str],
        provider_id: Optional[str],
        model_type: Optional[str],
        is_active: Optional[bool],
        limit: int,
        offset: int,
    ) -> tuple[list[LLMModel], int]:
        query = select(LLMModel)
        search_pattern = safe_search_pattern(search)
        if search_pattern:
            query = query.where(
                or_(
                    LLMModel.name.ilike(f"%{search_pattern}%", escape="\\"),
                    LLMModel.model.ilike(f"%{search_pattern}%", escape="\\"),
                )
            )
        if provider_id:
            query = query.where(LLMModel.provider_id == provider_id)
        if model_type:
            query = query.where(LLMModel.model_type == model_type)
        if is_active is not None:
            query = query.where(LLMModel.is_active == is_active)

        count_query = select(func.count()).select_from(query.subquery())
        total = self.db.execute(count_query).scalar_one()

        # R12: defense-in-depth clamp; see ingest_repository.list_documents.
        safe_limit = max(1, min(int(limit or 1), PAGE_LIMIT_MAX))
        safe_offset = max(0, int(offset or 0))

        items = list(
            self.db.execute(
                query.order_by(desc(LLMModel.created_at)).limit(safe_limit).offset(safe_offset)
            )
            .scalars()
            .all()
        )
        self.logger.info("repo.llm_model.list count=%s", total)
        return items, total
