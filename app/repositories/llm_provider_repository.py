import logging
from datetime import datetime
from typing import Optional

from sqlalchemy import desc, func, or_, select
from sqlalchemy.orm import Session

from app.models.llm_provider import LLMProvider
from app.schemas.common import PAGE_LIMIT_MAX
from app.utils.validators import safe_search_pattern


class LLMProviderRepository:
    def __init__(self, db: Session):
        self.db = db
        self.logger = logging.getLogger(__name__)

    def get_by_id(self, provider_id: str) -> Optional[LLMProvider]:
        self.logger.debug("repo.llm_provider.get_by_id provider_id=%s", provider_id)
        return self.db.execute(
            select(LLMProvider).where(LLMProvider.id == provider_id)
        ).scalar_one_or_none()

    def create(self, provider: LLMProvider) -> LLMProvider:
        self.db.add(provider)
        self.db.commit()
        self.db.refresh(provider)
        self.logger.info("repo.llm_provider.create provider_id=%s", provider.id)
        return provider

    def update(self, provider: LLMProvider) -> LLMProvider:
        provider.updated_at = datetime.utcnow()
        self.db.add(provider)
        self.db.commit()
        self.db.refresh(provider)
        self.logger.info("repo.llm_provider.update provider_id=%s", provider.id)
        return provider

    def delete(self, provider: LLMProvider) -> None:
        self.db.delete(provider)
        self.db.commit()
        self.logger.info("repo.llm_provider.delete provider_id=%s", provider.id)

    def list(
        self,
        search: Optional[str],
        is_active: Optional[bool],
        limit: int,
        offset: int,
    ) -> tuple[list[LLMProvider], int]:
        query = select(LLMProvider)
        search_pattern = safe_search_pattern(search)
        if search_pattern:
            query = query.where(
                or_(
                    LLMProvider.name.ilike(f"%{search_pattern}%", escape="\\"),
                    LLMProvider.type.ilike(f"%{search_pattern}%", escape="\\"),
                )
            )
        if is_active is not None:
            query = query.where(LLMProvider.is_active == is_active)

        count_query = select(func.count()).select_from(query.subquery())
        total = self.db.execute(count_query).scalar_one()

        # R12: defense-in-depth clamp; see ingest_repository.list_documents.
        safe_limit = max(1, min(int(limit or 1), PAGE_LIMIT_MAX))
        safe_offset = max(0, int(offset or 0))

        items = list(
            self.db.execute(
                query.order_by(desc(LLMProvider.created_at)).limit(safe_limit).offset(safe_offset)
            )
            .scalars()
            .all()
        )
        self.logger.info("repo.llm_provider.list count=%s", total)
        return items, total
