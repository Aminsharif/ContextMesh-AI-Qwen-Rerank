import logging

from sqlalchemy.orm import Session

from app.core.exceptions import AppException
from app.models.llm_model import LLMModel
from app.repositories.llm_model_repository import LLMModelRepository
from app.repositories.llm_provider_repository import LLMProviderRepository


class LLMModelService:
    def __init__(self, db: Session):
        self.db = db
        self.repo = LLMModelRepository(db)
        self.provider_repo = LLMProviderRepository(db)
        self.logger = logging.getLogger(__name__)

    def get_model(self, model_id: str) -> LLMModel:
        self.logger.info("llm_model.get model_id=%s", model_id)
        model = self.repo.get_by_id(model_id)
        if not model:
            raise AppException("LLM model not found", 404, "llm_model_not_found")
        return model

    def list_models(
        self,
        search: str | None,
        provider_id: str | None,
        model_type: str | None,
        is_active: bool | None,
        limit: int,
        offset: int,
    ) -> tuple[list[LLMModel], int]:
        self.logger.info("llm_model.list")
        return self.repo.list(search, provider_id, model_type, is_active, limit, offset)

    def create_model(
        self,
        provider_id: str,
        name: str,
        model_name: str,
        model_type: str,
        context_size: int,
        input_cost: float,
        output_cost: float,
        embedding_dimension: int | None,
        is_active: bool,
    ) -> LLMModel:
        if not self.provider_repo.get_by_id(provider_id):
            raise AppException("LLM provider not found", 404, "llm_provider_not_found")
        self.logger.info("llm_model.create provider_id=%s name=%s", provider_id, name)
        model = LLMModel(
            provider_id=provider_id,
            name=name,
            model=model_name,
            model_type=model_type,
            context_size=context_size,
            input_cost=input_cost,
            output_cost=output_cost,
            embedding_dimension=embedding_dimension,
            is_active=is_active,
        )
        return self.repo.create(model)

    def update_model(
        self,
        model_id: str,
        provider_id: str | None,
        name: str | None,
        model_name: str | None,
        model_type: str | None,
        context_size: int | None,
        input_cost: float | None,
        output_cost: float | None,
        embedding_dimension: int | None,
        is_active: bool | None,
    ) -> LLMModel:
        model = self.get_model(model_id)
        if provider_id is not None:
            if not self.provider_repo.get_by_id(provider_id):
                raise AppException("LLM provider not found", 404, "llm_provider_not_found")
            model.provider_id = provider_id
        if name is not None:
            model.name = name
        if model_name is not None:
            model.model = model_name
        if model_type is not None:
            model.model_type = model_type
        if context_size is not None:
            model.context_size = context_size
        if input_cost is not None:
            model.input_cost = input_cost
        if output_cost is not None:
            model.output_cost = output_cost
        if embedding_dimension is not None:
            model.embedding_dimension = embedding_dimension
        if is_active is not None:
            model.is_active = is_active
        self.logger.info("llm_model.update model_id=%s", model_id)
        return self.repo.update(model)

    def delete_model(self, model_id: str) -> None:
        model = self.get_model(model_id)
        self.logger.info("llm_model.delete model_id=%s", model_id)
        self.repo.delete(model)
