from langchain_anthropic import ChatAnthropic
from langchain_core.language_models import BaseChatModel

from app.agent.providers import default_llm_kwargs


class AnthropicProvider:
    def create(self, model: str, api_key: str | None = None) -> BaseChatModel:
        # ChatAnthropic uses `default_request_timeout` (seconds) and
        # `max_retries`. Translate the shared kwargs accordingly so other
        # providers and Anthropic share the same env-driven policy.
        base = default_llm_kwargs()
        kwargs: dict[str, object] = {
            "default_request_timeout": base["timeout"],
            "max_retries": base["max_retries"],
        }
        if api_key:
            kwargs["api_key"] = api_key
        return ChatAnthropic(model=model, **kwargs)
