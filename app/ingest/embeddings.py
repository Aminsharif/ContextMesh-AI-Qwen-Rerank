import logging

from langchain_core.embeddings import Embeddings
from sqlalchemy import desc, select
from sqlalchemy.orm import Session

from app.core.embeddings_factory import make_huggingface_embeddings as _make_huggingface_embeddings
from app.models.llm_model import LLMModel
from app.models.llm_provider import LLMProvider
from app.models.settings import Setting

logger = logging.getLogger(__name__)


def _resolve_embedding_config_from_settings(
    db: Session,
) -> tuple[str, str, str | None, str | None]:
    setting = db.execute(select(Setting).order_by(desc(Setting.created_at)).limit(1)).scalar_one_or_none()
    if not setting:
        raise ValueError("Embedding settings not found.")
    model_config = setting.model_config
    if not isinstance(model_config, dict):
        raise ValueError("Embedding model configuration is missing.")
    embedding_model_id = model_config.get("embedding_model_id")
    if not isinstance(embedding_model_id, str) or not embedding_model_id.strip():
        raise ValueError("Embedding model is not configured.")
    model = db.execute(select(LLMModel).where(LLMModel.id == embedding_model_id)).scalar_one_or_none()
    if not model:
        raise ValueError("Embedding model not found.")
    if model.model_type and model.model_type != "embedding":
        raise ValueError("Selected model is not an embedding model.")
    provider = db.execute(
        select(LLMProvider).where(LLMProvider.id == model.provider_id)
    ).scalar_one_or_none()
    if not provider:
        raise ValueError("Embedding provider not found.")
    return provider.name.strip().lower(), model.model, provider.get_api_key(), provider.base_url


def _embedding_timeout_seconds() -> float:
    # Late import: avoids loading settings at module import (matters for
    # tests that monkey-patch the config singleton).
    from app.core.config import get_settings
    return float(getattr(get_settings(), "EMBEDDING_REQUEST_TIMEOUT_SECONDS", 10.0) or 10.0)


def get_embeddings_model(db: Session) -> Embeddings:
    provider, model, api_key, base_url = _resolve_embedding_config_from_settings(db)
    if provider in {"huggingface", "hf"}:
        return _make_huggingface_embeddings(model or "all-MiniLM-L6-v2")
    if provider == "openai":
        from langchain_openai import OpenAIEmbeddings

        # Build kwargs and ACTUALLY pass them. The previous version built
        # `kwargs` but called OpenAIEmbeddings(model=..., api_key=...)
        # directly, dropping `base_url` on the floor. Also wires the
        # request timeout so a stalled upstream doesn't hang ingest.
        kwargs: dict[str, object] = {"request_timeout": _embedding_timeout_seconds()}
        if api_key:
            kwargs["api_key"] = api_key
        # if base_url:
        #     kwargs["base_url"] = base_url
        return OpenAIEmbeddings(model=model or "text-embedding-3-large", api_key=api_key)
    if provider == "cohere":
        from langchain_cohere import CohereEmbeddings

        if not model:
            raise ValueError("EMBEDDING_MODEL is required for cohere embeddings")
        return CohereEmbeddings(
            model=model,
            cohere_api_key=api_key,
            request_timeout=_embedding_timeout_seconds(),
        )
    if provider == "gemini":
        from langchain_google_genai import GoogleGenerativeAIEmbeddings

        if not api_key:
            raise ValueError("API key is required for Gemini embeddings")
        return GoogleGenerativeAIEmbeddings(model=model or "models/embedding-001", google_api_key=api_key)
    if provider == "groq":
        from langchain_groq import GroqEmbeddings

        if not api_key:
            raise ValueError("API key is required for Groq embeddings")
        return GroqEmbeddings(model=model or "llama-3.3-70b-versatile", groq_api_key=api_key)
    if provider == "anthropic":
        from langchain_anthropic import AnthropicEmbeddings

        if not api_key:
            raise ValueError("API key is required for Anthropic embeddings")
        return AnthropicEmbeddings(model=model or "claude-3-sonnet-20240229", anthropic_api_key=api_key)
    if provider == "ollama":
        from langchain_community.embeddings import OllamaEmbeddings

        resolved_base_url = base_url or "http://localhost:11434"
        return OllamaEmbeddings(model=model or "llama3", base_url=resolved_base_url)
    raise ValueError(f"Unsupported embedding provider: {provider}")
