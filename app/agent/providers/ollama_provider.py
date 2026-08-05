from langchain_community.chat_models import ChatOllama
from langchain_core.language_models import BaseChatModel

from app.agent.providers import default_llm_kwargs


class OllamaProvider:
    def create(self, model: str, base_url: str | None = None) -> BaseChatModel:
        # ChatOllama accepts `timeout` (seconds). It does not have a
        # `max_retries` knob so we drop that piece from the shared kwargs.
        # Ollama is local-by-default, so a wedged daemon should still
        # surface within the configured window instead of blocking forever.
        base = default_llm_kwargs()
        kwargs: dict[str, object] = {
            "timeout": base["timeout"],
        }
        if base_url:
            kwargs["base_url"] = base_url
        return ChatOllama(model=model, **kwargs)
