import logging
import json
import urllib.error
import urllib.request

from app.core.config import get_settings
from app.core.exceptions import AppException
from app.models.llm_provider import LLMProvider
from app.schemas.llm import LLMProviderPublic

logger = logging.getLogger(__name__)
settings = get_settings()

ALLOWED_PROVIDER_NAMES = {
    "openai": "OpenAI",
    "anthropic": "Anthropic",
    "gemini": "Gemini",
    "huggingface": "Huggingface",
    "ollama": "Ollama",
    "groq": "Groq",
    "deepseek": "DeepSeek",
}


def _default_provider_base_url(provider_key: str, *, inference: bool = False) -> str:
    if provider_key == "openai":
        return settings.OPENAI_BASE_URL
    if provider_key == "anthropic":
        return settings.ANTHROPIC_BASE_URL
    if provider_key == "gemini":
        return settings.GEMINI_BASE_URL
    if provider_key == "huggingface":
        if inference:
            return settings.HUGGINGFACE_INFERENCE_BASE_URL
        return settings.HUGGINGFACE_BASE_URL
    if provider_key == "groq":
        return settings.GROQ_BASE_URL
    if provider_key == "ollama":
        return settings.OLLAMA_BASE_URL
    if provider_key == "cohere":
        return settings.COHERE_BASE_URL
    if provider_key == "mistral":
        return settings.MISTRAL_BASE_URL
    if provider_key == "deepseek":
        return settings.DEEPSEEK_BASE_URL
    return ""


def _join_url(base_url: str, path: str) -> str:
    base = base_url.rstrip("/")
    if not path.startswith("/"):
        path = f"/{path}"
    return f"{base}{path}"


def _safe_json(payload: bytes | None) -> dict | list | None:
    if not payload:
        return None
    try:
        return json.loads(payload.decode("utf-8"))
    except Exception:
        logger.debug("llm_validation.safe_json_decode_failed")
        return None


def _request_status(
    url: str,
    headers: dict[str, str],
    method: str = "GET",
    json_body: dict | None = None,
) -> int:
    logger.info("llm_validation.request_status method=%s url=%s", method, url)
    request_headers = dict(headers)
    request_headers.setdefault("user-agent", "ContextMesh/1.0")
    data = None
    if json_body is not None:
        data = json.dumps(json_body).encode("utf-8")
        request_headers.setdefault("content-type", "application/json")
    request = urllib.request.Request(url, headers=request_headers, data=data, method=method)
    try:
        with urllib.request.urlopen(request, timeout=10) as response:
            return response.status
    except urllib.error.HTTPError as exc:
        logger.warning(
            "llm_validation.request_status.http_error method=%s url=%s status=%s",
            method,
            url,
            exc.code,
        )
        return exc.code
    except urllib.error.URLError as exc:
        logger.exception(
            "llm_validation.request_status.url_error method=%s url=%s",
            method,
            url,
        )
        raise AppException(
            "Unable to reach provider endpoint",
            400,
            "llm_provider_validation_failed",
        ) from exc


def _request_json(
    url: str,
    headers: dict[str, str],
    method: str = "GET",
    json_body: dict | None = None,
) -> tuple[int, dict | list | None]:
    logger.info("llm_validation.request_json method=%s url=%s", method, url)
    request_headers = dict(headers)
    request_headers.setdefault("user-agent", "ContextMesh/1.0")
    data = None
    if json_body is not None:
        data = json.dumps(json_body).encode("utf-8")
        request_headers.setdefault("content-type", "application/json")
    request = urllib.request.Request(url, headers=request_headers, data=data, method=method)
    try:
        with urllib.request.urlopen(request, timeout=15) as response:
            payload = response.read()
            return response.status, _safe_json(payload)
    except urllib.error.HTTPError as exc:
        payload = exc.read()
        logger.warning(
            "llm_validation.request_json.http_error method=%s url=%s status=%s",
            method,
            url,
            exc.code,
        )
        return exc.code, _safe_json(payload)
    except urllib.error.URLError as exc:
        logger.exception(
            "llm_validation.request_json.url_error method=%s url=%s",
            method,
            url,
        )
        raise AppException(
            "Unable to reach provider endpoint",
            400,
            "llm_provider_validation_failed",
        ) from exc


def _payload_has_openai_embedding(payload: dict | list | None) -> bool:
    if not isinstance(payload, dict):
        return False
    data = payload.get("data")
    if not isinstance(data, list) or not data:
        return False
    first = data[0]
    if not isinstance(first, dict):
        return False
    embedding = first.get("embedding")
    return isinstance(embedding, list) and all(isinstance(item, (int, float)) for item in embedding)


def _payload_has_gemini_embedding(payload: dict | list | None) -> bool:
    if not isinstance(payload, dict):
        return False
    embedding = payload.get("embedding")
    if not isinstance(embedding, dict):
        return False
    values = embedding.get("values")
    return isinstance(values, list) and values and all(isinstance(item, (int, float)) for item in values)


def _provider_error_message(payload: dict | list | None) -> str | None:
    if not isinstance(payload, dict):
        return None
    error = payload.get("error")
    if isinstance(error, dict):
        message = error.get("message")
        if isinstance(message, str) and message.strip():
            return message.strip()
    if isinstance(error, str) and error.strip():
        return error.strip()
    message = payload.get("message")
    if isinstance(message, str) and message.strip():
        return message.strip()
    return None


def _is_model_not_found_error(payload: dict | list | None, model_name: str) -> bool:
    message = (_provider_error_message(payload) or "").lower()
    model_value = model_name.strip().lower()
    if not message:
        return False
    if "not found" in message and ("model" in message or model_value in message):
        return True
    if "does not exist" in message and ("model" in message or model_value in message):
        return True
    if "unknown model" in message:
        return True
    if "invalid model" in message:
        return True
    if model_value and model_value in message and "not supported" in message:
        return True
    return False


def validate_api_key(provider: str, api_key: str | None, base_url: str | None) -> int:
    provider_key = (provider or "").strip().lower()
    if not provider_key:
        raise AppException("Unsupported LLM provider", 400, "llm_provider_invalid")
    logger.info("llm_validation.validate_api_key provider=%s", provider_key)
    try:
        if provider_key == "openai":
            url = _join_url(base_url or _default_provider_base_url(provider_key), "/v1/models")
            return _request_status(url, {"Authorization": f"Bearer {api_key}"})
        if provider_key == "anthropic":
            url = _join_url(base_url or _default_provider_base_url(provider_key), "/v1/models")
            return _request_status(
                url,
                {
                    "x-api-key": api_key or "",
                    "anthropic-version": "2023-06-01",
                },
            )
        if provider_key == "gemini":
            url = _join_url(
                base_url or _default_provider_base_url(provider_key), "/v1beta/models"
            )
            if api_key:
                url = f"{url}?key={api_key}"
            return _request_status(url, {})
        if provider_key == "huggingface":
            url = _join_url(base_url or _default_provider_base_url(provider_key), "/api/whoami-v2")
            return _request_status(url, {"Authorization": f"Bearer {api_key}"})
        if provider_key == "groq":
            url = _join_url(base_url or _default_provider_base_url(provider_key), "/openai/v1/models")
            return _request_status(url, {"Authorization": f"Bearer {api_key}"})
        if provider_key == "ollama":
            url = _join_url(base_url or _default_provider_base_url(provider_key), "/api/tags")
            try:
                response = _request_status(url, {})
                return 200 if response == 200 else response
            except AppException:
                return 401
        if provider_key == "cohere":
            url = _join_url(base_url or _default_provider_base_url(provider_key), "/v1/models")
            return _request_status(url, {"Authorization": f"Bearer {api_key}"})
        if provider_key == "mistral":
            url = _join_url(base_url or _default_provider_base_url(provider_key), "/v1/models")
            return _request_status(url, {"Authorization": f"Bearer {api_key}"})
        if provider_key == "deepseek":
            url = _join_url(base_url or _default_provider_base_url(provider_key), "/v1/models")
            return _request_status(url, {"Authorization": f"Bearer {api_key}"})
        raise AppException("Unsupported LLM provider", 400, "llm_provider_invalid")
    except AppException:
        raise
    except Exception as exc:
        logger.exception("llm_validation.validate_api_key.unexpected_error provider=%s", provider_key)
        raise AppException(
            "Unable to validate provider credentials",
            500,
            "llm_provider_validation_failed",
        ) from exc


def _is_max_tokens_unsupported(payload: dict | list | None) -> bool:
    """True when the provider rejects `max_tokens` and wants `max_completion_tokens`.

    Newer OpenAI models (o1/o3/gpt-5 family) no longer accept `max_tokens` and
    reply with a 400 like "Unsupported parameter: 'max_tokens' is not supported
    with this model. Use 'max_completion_tokens' instead."
    """
    message = (_provider_error_message(payload) or "").lower()
    return "max_tokens" in message and "not supported" in message


def _validate_chat_model(
    provider_key: str,
    model_name: str,
    api_key: str | None,
    base_url: str | None,
) -> tuple[bool, str]:
    logger.info("llm_validation.validate_chat_model provider=%s model=%s", provider_key, model_name)
    try:
        status = None
        payload = None
        if provider_key == "openai":
            url = _join_url(base_url or _default_provider_base_url(provider_key), "/v1/chat/completions")
            status, payload = _request_json(
                url,
                {"Authorization": f"Bearer {api_key}"},
                method="POST",
                json_body={
                    "model": model_name,
                    "max_tokens": 50,
                    "messages": [{"role": "user", "content": "Hello"}],
                },
            )
            if status == 400 and _is_max_tokens_unsupported(payload):
                status, payload = _request_json(
                    url,
                    {"Authorization": f"Bearer {api_key}"},
                    method="POST",
                    json_body={
                        "model": model_name,
                        "max_completion_tokens": 50,
                        "messages": [{"role": "user", "content": "Hello"}],
                    },
                )
        elif provider_key == "groq":
            url = _join_url(base_url or _default_provider_base_url(provider_key), "/openai/v1/chat/completions")
            status, payload = _request_json(
                url,
                {"Authorization": f"Bearer {api_key}"},
                method="POST",
                json_body={
                    "model": model_name,
                    "max_tokens": 50,
                    "messages": [{"role": "user", "content": "Hello"}],
                },
            )
            if status == 400 and _is_max_tokens_unsupported(payload):
                status, payload = _request_json(
                    url,
                    {"Authorization": f"Bearer {api_key}"},
                    method="POST",
                    json_body={
                        "model": model_name,
                        "max_completion_tokens": 50,
                        "messages": [{"role": "user", "content": "Hello"}],
                    },
                )
        elif provider_key == "deepseek":
            url = _join_url(base_url or _default_provider_base_url(provider_key), "/v1/chat/completions")
            status, payload = _request_json(
                url,
                {"Authorization": f"Bearer {api_key}"},
                method="POST",
                json_body={
                    "model": model_name,
                    "max_tokens": 50,
                    "messages": [{"role": "user", "content": "Hello"}],
                },
            )
            if status == 400 and _is_max_tokens_unsupported(payload):
                status, payload = _request_json(
                    url,
                    {"Authorization": f"Bearer {api_key}"},
                    method="POST",
                    json_body={
                        "model": model_name,
                        "max_completion_tokens": 50,
                        "messages": [{"role": "user", "content": "Hello"}],
                    },
                )
        elif provider_key == "anthropic":
            url = _join_url(base_url or _default_provider_base_url(provider_key), "/v1/messages")
            status, payload = _request_json(
                url,
                {
                    "x-api-key": api_key or "",
                    "anthropic-version": "2023-06-01",
                    "content-type": "application/json",
                },
                method="POST",
                json_body={
                    "model": model_name,
                    "max_tokens": 50,
                    "messages": [{"role": "user", "content": "Hello"}],
                },
            )
        elif provider_key == "gemini":
            url = _join_url(
                base_url or _default_provider_base_url(provider_key),
                f"/v1beta/models/{model_name}:generateContent",
            )
            if api_key:
                url = f"{url}?key={api_key}"
            status, payload = _request_json(
                url,
                {},
                method="POST",
                json_body={
                    "contents": [{"parts": [{"text": "Hello"}]}],
                },
            )
            if status == 400:
                status, payload = _request_json(
                    url,
                    {},
                    method="POST",
                    json_body={
                        "contents": [{"parts": [{"text": "Hello"}]}]
                    },
                )
        elif provider_key == "huggingface":
            return False, "Chat model validation is not supported for this provider."
        elif provider_key == "ollama":
            url = _join_url(base_url or _default_provider_base_url(provider_key), "/api/chat")
            status, payload = _request_json(
                url,
                {},
                method="POST",
                json_body={
                    "model": model_name,
                    "messages": [{"role": "user", "content": "Hello"}],
                    "options": {"num_predict": 50},
                },
            )
        else:
            return False, "Chat model validation is not supported for this provider."
        if status is None:
            return False, "Chat model validation failed."
        if status == 200:
            return True, "Chat model is valid."
        if status in {401, 403}:
            return False, "API key is invalid."
        if status == 404:
            return False, "Model not found."
        if status == 429:
            return False, "Rate limit exceeded. Please try again later."
        if 400 <= status < 500:
            if _is_model_not_found_error(payload, model_name):
                return False, "Model not found."
            provider_message = _provider_error_message(payload)
            if provider_message:
                return False, provider_message
            return False, "Chat model validation failed."
        if status >= 500:
            return False, "Provider service error. Please try again later."
        return False, "Chat model validation failed."
    except AppException as exc:
        logger.warning(
            "llm_validation.validate_chat_model.app_error provider=%s model=%s message=%s",
            provider_key,
            model_name,
            exc.message,
        )
        return False, exc.message
    except Exception as exc:
        logger.exception(
            "llm_validation.validate_chat_model.unexpected_error provider=%s model=%s",
            provider_key,
            model_name,
        )
        return False, "Chat model validation failed."


def _validate_embedding_model(
    provider_key: str,
    model_name: str,
    api_key: str | None,
    base_url: str | None,
) -> tuple[bool, str]:
    logger.info("llm_validation.validate_embedding_model provider=%s model=%s", provider_key, model_name)
    try:
        if provider_key == "openai":
            url = _join_url(base_url or _default_provider_base_url(provider_key), "/v1/embeddings")
            status, payload = _request_json(
                url,
                {"Authorization": f"Bearer {api_key}"},
                method="POST",
                json_body={"model": model_name, "input": "ping"},
            )
            if status == 200 and _payload_has_openai_embedding(payload):
                return True, "Embedding model returns vectors."
            if status in {401, 403}:
                return False, "API key is invalid."
            if status == 404:
                return False, "Model not found."
            if status == 429:
                return False, "Rate limit exceeded. Please try again later."
            if status >= 500:
                return False, "Provider service error. Please try again later."
            return False, "Embedding model validation failed."
        if provider_key == "gemini":
            url = _join_url(
                base_url or _default_provider_base_url(provider_key),
                f"/v1beta/models/{model_name}:embedContent",
            )
            if api_key:
                url = f"{url}?key={api_key}"
            status, payload = _request_json(
                url,
                {},
                method="POST",
                json_body={"content": {"parts": [{"text": "ping"}]}},
            )
            if status == 200 and _payload_has_gemini_embedding(payload):
                return True, "Embedding model returns vectors."
            if status == 404:
                return False, "Model not found."
            if status in {401, 403}:
                return False, "API key is invalid."
            if status == 429:
                return False, "Rate limit exceeded. Please try again later."
            if status >= 500:
                return False, "Provider service error. Please try again later."
            return False, "Embedding model validation failed."
        if provider_key == "huggingface":
            # HuggingFace embedding models run locally (sentence-transformers) —
            # no API endpoint to validate against.
            return True, "Local HuggingFace embedding model ready."
        if provider_key == "ollama":
            url = _join_url(base_url or _default_provider_base_url(provider_key), "/api/embeddings")
            status, payload = _request_json(
                url,
                {},
                method="POST",
                json_body={"model": model_name, "prompt": "ping"},
            )
            if status == 200 and isinstance(payload, dict) and payload.get("embedding"):
                return True, "Embedding model returns vectors."
            if status == 404:
                return False, "Model not found."
            if status == 429:
                return False, "Rate limit exceeded. Please try again later."
            if status >= 500:
                return False, "Provider service error. Please try again later."
            return False, "Embedding model validation failed."
        return False, "Embedding validation is not supported for this provider."
    except AppException as exc:
        logger.warning(
            "llm_validation.validate_embedding_model.app_error provider=%s model=%s message=%s",
            provider_key,
            model_name,
            exc.message,
        )
        return False, exc.message
    except Exception:
        logger.exception(
            "llm_validation.validate_embedding_model.unexpected_error provider=%s model=%s",
            provider_key,
            model_name,
        )
        return False, "Embedding model validation failed."


def _validate_reranker_model(
    provider_key: str,
    model_name: str,
    api_key: str | None,
    base_url: str | None,
) -> tuple[bool, str]:
    logger.info("llm_validation.validate_reranker_model provider=%s model=%s", provider_key, model_name)
    try:
        if provider_key in {"openai", "groq"}:
            # Chat-based reranker: send a pointwise scoring request
            url = _join_url(base_url or _default_provider_base_url(provider_key), "/v1/chat/completions")
            status, payload = _request_json(
                url,
                {"Authorization": f"Bearer {api_key}"},
                method="POST",
                json_body={
                    "model": model_name,
                    "max_tokens": 5,
                    "temperature": 0,
                    "messages": [
                        {"role": "system", "content": "You are a relevance scorer. Reply with a number 0-1."},
                        {"role": "user", "content": "Query: test\n\nDocument: test content\n\nRelevance score (0-1):"},
                    ],
                },
            )
        elif provider_key == "cohere":
            url = _join_url(base_url or "https://api.cohere.ai", "/v1/rerank")
            status, payload = _request_json(
                url,
                {"Authorization": f"Bearer {api_key}"},
                method="POST",
                json_body={
                    "model": model_name,
                    "query": "test",
                    "documents": ["test content"],
                    "top_n": 1,
                },
            )
        elif provider_key == "huggingface":
            # HF models can take 60+ seconds to cold-start on the Inference
            # API.  Instead of a full inference probe, we confirm that the
            # model exists on the Hub and the token has access.  The actual
            # inference call happens at runtime (RerankClient), where the
            # model should already be warm.
            hub_url = f"https://huggingface.co/api/models/{model_name}"
            status, payload = _request_json(
                hub_url,
                {"Authorization": f"Bearer {api_key}"} if api_key else {},
                method="GET",
            )
            if status == 200:
                return True, "Reranker model found on HuggingFace Hub."
            if status in {401, 403}:
                return False, "API key is invalid or lacks access to this model."
            if status == 404:
                return False, "Model not found on HuggingFace Hub."
            return False, "Unable to verify model on HuggingFace Hub."
        else:
            return False, "Reranker validation is not supported for this provider."
        if status == 200:
            return True, "Reranker model is valid."
        if status in {401, 403}:
            return False, "API key is invalid."
        if status == 404:
            return False, "Model not found."
        if status == 429:
            return False, "Rate limit exceeded. Please try again later."
        if status >= 500:
            return False, "Provider service error. Please try again later."
        return False, "Reranker model validation failed."
    except AppException as exc:
        logger.warning(
            "llm_validation.validate_reranker_model.app_error provider=%s model=%s message=%s",
            provider_key,
            model_name,
            exc.message,
        )
        return False, exc.message
    except Exception:
        logger.exception(
            "llm_validation.validate_reranker_model.unexpected_error provider=%s model=%s",
            provider_key,
            model_name,
        )
        return False, "Reranker model validation failed."


def validate_model(
    provider_name: str,
    model_name: str,
    model_type: str,
    api_key: str | None,
    base_url: str | None,
) -> tuple[bool, str]:
    provider_key = (provider_name or "").strip().lower()
    model_kind = (model_type or "").strip().lower()
    logger.info(
        "llm_validation.validate_model provider=%s model=%s model_type=%s",
        provider_key,
        model_name,
        model_kind,
    )
    try:
        if model_kind == "chat":
            return _validate_chat_model(provider_key, model_name, api_key, base_url)
        if model_kind == "embedding":
            return _validate_embedding_model(provider_key, model_name, api_key, base_url)
        if model_kind == "reranker":
            return _validate_reranker_model(provider_key, model_name, api_key, base_url)
        return False, "Unsupported model type."
    except AppException as exc:
        logger.warning(
            "llm_validation.validate_model.app_error provider=%s model=%s message=%s",
            provider_key,
            model_name,
            exc.message,
        )
        return False, exc.message
    except Exception:
        logger.exception(
            "llm_validation.validate_model.unexpected_error provider=%s model=%s model_type=%s",
            provider_key,
            model_name,
            model_kind,
        )
        return False, "Model validation failed."


def provider_public_payload(provider: LLMProvider) -> dict:
    payload = LLMProviderPublic.model_validate(provider).model_dump()
    payload["api_key"] = provider.get_api_key()
    return payload
