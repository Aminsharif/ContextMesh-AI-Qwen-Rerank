import logging
import os

from dotenv import load_dotenv
from langchain_core.embeddings import Embeddings

from app.core.embeddings_cache import CachingEmbeddings
from app.core.embeddings_factory import make_huggingface_embeddings as _make_huggingface_embeddings


load_dotenv()
hf_token = os.getenv("HF_TOKEN")
if hf_token:
    os.environ["HF_TOKEN"] = hf_token

logger = logging.getLogger(__name__)


def _resolve_embedding_config() -> tuple[str, str | None]:
    provider = os.getenv("EMBEDDING_PROVIDER")
    model = os.getenv("EMBEDDING_MODEL")
    if model and not provider and "/" in model:
        provider, model = model.split("/", maxsplit=1)
    provider = (provider or "huggingface").lower()
    return provider, model


def get_embeddings_model() -> Embeddings:
    # Wrap the underlying model in a process-wide LRU cache for embed_query.
    # Two callers re-embed the same query text in a single retrieval flow:
    #   - vector_repository.PgVectorRepository._query_dense_partitioned
    #   - graph.generate_answer (semantic-cache lookup)
    # plus user retries / chat reformulations. The wrapper is quality-neutral
    # (same text -> same vector) and skips embed_documents (ingest is unique).
    inner = _build_inner_embeddings_model()
    return CachingEmbeddings(inner)


def _build_inner_embeddings_model() -> Embeddings:
    provider, model = _resolve_embedding_config()
    if provider in {"huggingface", "hf"}:
        return _make_huggingface_embeddings(model or "all-MiniLM-L6-v2")
    if provider == "openai":
        from langchain_openai import OpenAIEmbeddings

        return OpenAIEmbeddings(model=model or "text-embedding-3-large")
    if provider == "cohere":
        from langchain_cohere import CohereEmbeddings

        if not model:
            raise ValueError("EMBEDDING_MODEL is required for cohere embeddings")
        return CohereEmbeddings(model=model)
    raise ValueError(f"Unsupported embedding provider: {provider}")
