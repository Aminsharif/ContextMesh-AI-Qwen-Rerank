from langchain_core.language_models import BaseChatModel
from langchain_groq import ChatGroq

from app.agent.providers import default_llm_kwargs


class GroqProvider:
    def create(self, model: str, api_key: str | None = None) -> BaseChatModel:
        # ChatGroq supports `timeout` and `max_retries`. Without these the
        # client waits indefinitely on a slow Groq response — pinning the
        # FastAPI thread until the upstream gives up (could be minutes).
        kwargs: dict[str, object] = dict(default_llm_kwargs())
        if api_key:
            kwargs["api_key"] = api_key
        return ChatGroq(model=model, **kwargs)
