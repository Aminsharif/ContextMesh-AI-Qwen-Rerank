from langchain_core.language_models import BaseChatModel
from langchain_openai import ChatOpenAI

from app.agent.providers import default_llm_kwargs


class OpenAIProvider:
    def create(
        self, model: str, api_key: str | None = None, base_url: str | None = None
    ) -> BaseChatModel:
        # ChatOpenAI uses `request_timeout` and `max_retries`. Map the
        # shared kwargs to those names. Also fixes a pre-existing bug:
        # the previous version built a `kwargs` dict but called
        # `ChatOpenAI(model=model, api_key=api_key)` directly, dropping
        # `base_url` on the floor.
        base = default_llm_kwargs()
        kwargs: dict[str, object] = {
            "request_timeout": base["timeout"],
            "max_retries": base["max_retries"],
        }
        if api_key:
            kwargs["api_key"] = api_key
        if base_url:
            kwargs["base_url"] = base_url
        return ChatOpenAI(model=model, **kwargs)
