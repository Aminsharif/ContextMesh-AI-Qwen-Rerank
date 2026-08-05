from langchain_core.language_models import BaseChatModel
from langchain_google_genai import ChatGoogleGenerativeAI

from app.agent.providers import default_llm_kwargs


class GeminiProvider:
    def create(self, model: str, api_key: str | None = None) -> BaseChatModel:
        # ChatGoogleGenerativeAI takes `timeout` (seconds) and `max_retries`.
        base = default_llm_kwargs()
        kwargs: dict[str, object] = {
            "timeout": base["timeout"],
            "max_retries": base["max_retries"],
        }
        if api_key:
            kwargs["google_api_key"] = api_key
        return ChatGoogleGenerativeAI(model=model, **kwargs)
