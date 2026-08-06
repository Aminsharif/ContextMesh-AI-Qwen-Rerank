"""Utility functions for the retrieval graph.

This module contains utility functions for handling messages, documents,
and other common operations in project.

Functions:
    get_message_text: Extract text content from various message formats.
    format_docs: Convert documents to an xml-formatted string.
"""


import importlib

from langchain_core.documents import Document
from langchain_core.language_models import BaseChatModel
from langchain_core.messages import AnyMessage
from sqlalchemy import desc, select
from sqlalchemy.orm import Session

from app.core.database import SessionLocal
from app.models.llm_model import LLMModel
from app.models.llm_provider import LLMProvider
from app.models.settings import Setting

DEFAULT_PROVIDER_REGISTRY = {
    "openai": "openai_provider.OpenAIProvider",
    "anthropic": "anthropic_provider.AnthropicProvider",
    "gemini": "gemini_provider.GeminiProvider",
    "huggingface": "huggingface_provider.HuggingfaceProvider",
    "ollama": "ollama_provider.OllamaProvider",
    "groq": "groq_provider.GroqProvider",
    "deepseek": "deepseek_provider.DeepSeekProvider",
}

def get_message_text(msg: AnyMessage) -> str:
    """Get the text content of a message.

    This function extracts the text content from various message formats.

    Args:
        msg (AnyMessage): The message object to extract text from.

    Returns:
        str: The extracted text content of the message.

    Examples:
        >>> from langchain_core.messages import HumanMessage
        >>> get_message_text(HumanMessage(content="Hello"))
        'Hello'
        >>> get_message_text(HumanMessage(content={"text": "World"}))
        'World'
        >>> get_message_text(HumanMessage(content=[{"text": "Hello"}, " ", {"text": "World"}]))
        'Hello World'
    """
    content = msg.content
    if isinstance(content, str):
        return content
    elif isinstance(content, dict):
        return content.get("text", "")
    else:
        txts = [c if isinstance(c, str) else (c.get("text") or "") for c in content]
        return "".join(txts).strip()


def _format_doc(doc: Document) -> str:
    """Format a single document as XML.

    Args:
        doc (Document): The document to format.

    Returns:
        str: The formatted document as an XML string.
    """
    metadata = doc.metadata or {}
    meta = "".join(f" {k}={v!r}" for k, v in metadata.items())
    if meta:
        meta = f" {meta}"

    return f"<document{meta}>\n{doc.page_content}\n</document>"


def format_docs(docs: list[Document] | None) -> str:
    """Format a list of documents as XML.

    This function takes a list of Document objects and formats them into a single XML string.

    Args:
        docs (Optional[list[Document]]): A list of Document objects to format, or None.

    Returns:
        str: A string containing the formatted documents in XML format.

    Examples:
        >>> docs = [Document(page_content="Hello"), Document(page_content="World")]
        >>> print(format_docs(docs))
        <documents>
        <document>
        Hello
        </document>
        <document>
        World
        </document>
        </documents>

        >>> print(format_docs(None))
        <documents></documents>
    """
    if not docs:
        return "<documents></documents>"
    formatted = "\n".join(_format_doc(doc) for doc in docs)
    return f"""<documents>
{formatted}
</documents>"""


def _load_provider_registry() -> dict[str, str]:
    return dict(DEFAULT_PROVIDER_REGISTRY)


def _resolve_provider_class(provider: str) -> type:
    registry = _load_provider_registry()
    class_path = registry.get(provider)
    if not class_path:
        raise ValueError(f"Unsupported provider: {provider}")
    if "." not in class_path:
        raise ValueError(f"Invalid provider class path: {class_path}")
    module_path, class_name = class_path.rsplit(".", maxsplit=1)
    if module_path.startswith("app."):
        module = importlib.import_module(module_path)
    else:
        module = importlib.import_module(f"app.agent.providers.{module_path}")
    return getattr(module, class_name)


def _resolve_chat_config_from_settings(
    db: Session,
) -> tuple[str, str, str | None, str | None]:
    setting = (
        db.execute(select(Setting).order_by(desc(Setting.created_at)).limit(1))
        .scalars()
        .first()
    )
    if not setting:
        raise ValueError("Chat settings not found.")
    model_config = setting.model_config
    if not isinstance(model_config, dict):
        raise ValueError("Chat model configuration is missing.")
    chat_provider_id = model_config.get("chat_provider_id")
    chat_model_id = model_config.get("chat_model_id")
    if not isinstance(chat_provider_id, str) or not chat_provider_id.strip():
        raise ValueError("Chat provider is not configured.")
    if not isinstance(chat_model_id, str) or not chat_model_id.strip():
        raise ValueError("Chat model is not configured.")
    model = (
        db.execute(select(LLMModel).where(LLMModel.id == chat_model_id))
        .scalars()
        .first()
    )
    if not model:
        raise ValueError("Chat model not found.")
    if model.model_type and model.model_type.lower() != "chat":
        raise ValueError("Selected model is not a chat model.")
    if model.provider_id != chat_provider_id:
        raise ValueError("Chat model provider mismatch.")
    provider = (
        db.execute(select(LLMProvider).where(LLMProvider.id == chat_provider_id))
        .scalars()
        .first()
    )
    if not provider:
        raise ValueError("Chat provider not found.")
    return (
        provider.name.strip().lower(),
        model.model,
        provider.get_api_key(),
        provider.base_url,
    )


def load_chat_model(_fully_specified_name: str) -> BaseChatModel:
    """Load a chat model from a fully specified name.

    Args:
        fully_specified_name (str): String in the format 'provider/model'.
    """
    # `with` form: an exception inside _resolve_chat_config_from_settings()
    # used to bypass db.close() because the previous try/finally only
    # closed the session — but if the close itself raised, the original
    # exception was masked. Context-manager form closes cleanly in all
    # paths and still re-raises the original error.
    with SessionLocal() as db:
        provider_key, model, api_key, base_url = _resolve_chat_config_from_settings(db)
    provider_class = _resolve_provider_class(provider_key)
    provider_kwargs: dict[str, str] = {}
    if provider_key in {"openai", "huggingface", "deepseek"}:
        if api_key:
            provider_kwargs["api_key"] = api_key
        # Ensure base_url includes /v1/ for OpenAI-compatible APIs
        if base_url:
            url = base_url.rstrip("/")
            if not url.endswith("/v1"):
                url += "/v1"
            provider_kwargs["base_url"] = url
        elif provider_key == "deepseek":
            provider_kwargs["base_url"] = "https://api.deepseek.com/v1"
        else:
            provider_kwargs["base_url"] = "https://api.openai.com/v1"
    elif provider_key in {"anthropic", "gemini", "groq"}:
        if api_key:
            provider_kwargs["api_key"] = api_key
    elif provider_key == "ollama":
        if base_url:
            provider_kwargs["base_url"] = base_url    
    llm = provider_class().create(model, **provider_kwargs)
    return llm


# ── Reranker config resolution ─────────────────────────────────────────
# Follows the exact same pattern as _resolve_chat_config_from_settings():
# reads model_config from the latest settings row, looks up provider + model
# from llm_providers / llm_models, and returns the resolved tuple.


def _resolve_reranker_config_from_settings(
    db: Session,
) -> tuple[str, str, str | None, str | None] | None:
    """Resolve the API reranker config from the latest settings row.

    Returns (provider_key, model, api_key, base_url) if configured,
    or None if no reranker is set (caller falls back to local BGE).
    """
    setting = (
        db.execute(select(Setting).order_by(desc(Setting.created_at)).limit(1))
        .scalars()
        .first()
    )
    if not setting:
        return None
    model_config = setting.model_config
    if not isinstance(model_config, dict):
        return None
    reranker_provider_id = model_config.get("reranker_provider_id")
    reranker_model_id = model_config.get("reranker_model_id")
    if not isinstance(reranker_provider_id, str) or not reranker_provider_id.strip():
        return None
    if not isinstance(reranker_model_id, str) or not reranker_model_id.strip():
        return None
    model = (
        db.execute(select(LLMModel).where(LLMModel.id == reranker_model_id))
        .scalars()
        .first()
    )
    if not model:
        return None
    if model.provider_id != reranker_provider_id:
        return None
    provider = (
        db.execute(select(LLMProvider).where(LLMProvider.id == reranker_provider_id))
        .scalars()
        .first()
    )
    if not provider:
        return None
    return (
        provider.name.strip().lower(),
        model.model,
        provider.get_api_key(),
        provider.base_url,
    )


def create_reranker() -> object | None:
    """Create an API reranker client from settings, or None for local BGE.

    Uses the same DB resolution pattern as load_chat_model(). If the
    settings row does not contain reranker_provider_id / reranker_model_id,
    returns None — the caller should fall back to local BGE.

    Returns:
        RerankClient instance, or None.
    """
    from app.agent.rerank import RerankClient

    with SessionLocal() as db:
        resolved = _resolve_reranker_config_from_settings(db)
    if resolved is None:
        return None
    provider_key, model, api_key, base_url = resolved
    return RerankClient(provider_key, model, api_key, base_url)
