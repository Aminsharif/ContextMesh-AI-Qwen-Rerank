from langchain_core.language_models import BaseChatModel
from langchain_openai import ChatOpenAI

from app.agent.providers import default_llm_kwargs


class DeepSeekProvider:
    def create(self, model: str, api_key: str | None = None, base_url: str | None = None) -> BaseChatModel:
        kwargs: dict[str, object] = dict(default_llm_kwargs())
        if api_key:
            kwargs["api_key"] = api_key
        if base_url:
            kwargs["base_url"] = base_url
        return ChatOpenAI(model=model, **kwargs)
