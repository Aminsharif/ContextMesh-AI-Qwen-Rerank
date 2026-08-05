from langchain_core.language_models import BaseChatModel
from langchain_huggingface import ChatHuggingFace, HuggingFaceEndpoint

from app.agent.providers import default_llm_kwargs


class HuggingfaceProvider:
    def create(
        self,
        model: str,
        api_key: str | None = None,
        base_url: str | None = None,
    ) -> BaseChatModel:
        # HuggingFaceEndpoint passes a `timeout` kwarg through to its inner
        # InferenceClient. `max_retries` isn't natively exposed; we accept
        # one less retry knob in exchange for not subclassing the client.
        base = default_llm_kwargs()
        kwargs: dict[str, object] = {
            "timeout": base["timeout"],
        }
        if api_key:
            kwargs["huggingfacehub_api_token"] = api_key
        if base_url:
            kwargs["endpoint_url"] = base_url
        llm = HuggingFaceEndpoint(repo_id=model, **kwargs)
        return ChatHuggingFace(llm=llm)
