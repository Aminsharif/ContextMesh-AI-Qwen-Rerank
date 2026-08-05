import logging

from sqlalchemy.orm import Session

from app.core.exceptions import AppException
from app.models.llm_provider import LLMProvider
from app.repositories.llm_provider_repository import LLMProviderRepository


class LLMProviderService:
    def __init__(self, db: Session):
        self.db = db
        self.repo = LLMProviderRepository(db)
        self.logger = logging.getLogger(__name__)

    def get_provider(self, provider_id: str) -> LLMProvider:
        self.logger.info("llm_provider.get provider_id=%s", provider_id)
        provider = self.repo.get_by_id(provider_id)
        if not provider:
            raise AppException("LLM provider not found", 404, "llm_provider_not_found")
        return provider

    def list_providers(
        self,
        search: str | None,
        is_active: bool | None,
        limit: int,
        offset: int,
    ) -> tuple[list[LLMProvider], int]:
        self.logger.info("llm_provider.list")
        return self.repo.list(search, is_active, limit, offset)

    def create_provider(
        self,
        name: str,
        provider_type: str,
        base_url: str | None,
        api_key: str | None,
        is_active: bool,
    ) -> LLMProvider:
        self.logger.info("llm_provider.create name=%s", name)
        provider = LLMProvider(
            name=name,
            type=provider_type,
            base_url=base_url,
            is_active=is_active,
        )
        # Use the encrypted API key method
        provider.set_api_key(api_key)
        return self.repo.create(provider)

    def update_provider(
        self,
        provider_id: str,
        name: str | None,
        provider_type: str | None,
        base_url: str | None,
        api_key: str | None,
        is_active: bool | None,
    ) -> LLMProvider:
        provider = self.get_provider(provider_id)
        if name is not None:
            provider.name = name
        if provider_type is not None:
            provider.type = provider_type
        if base_url is not None:
            provider.base_url = base_url
        if api_key is not None:
            provider.set_api_key(api_key)
        if is_active is not None:
            provider.is_active = is_active
        self.logger.info("llm_provider.update provider_id=%s", provider_id)
        return self.repo.update(provider)

    def delete_provider(self, provider_id: str) -> None:
        provider = self.get_provider(provider_id)
        self.logger.info("llm_provider.delete provider_id=%s", provider_id)
        self.repo.delete(provider)
