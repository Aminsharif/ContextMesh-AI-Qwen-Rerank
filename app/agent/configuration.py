"""Define the configurable parameters for the agent."""

from __future__ import annotations

from dataclasses import dataclass, field, fields
from typing import Annotated, Any, Literal, Type, TypeVar

from langchain_core.runnables import RunnableConfig, ensure_config

from app.agent import prompts
import uuid


def normalize_user_id(value: str | None, fallback: uuid.UUID) -> str:
    try:
        if value is None:
            raise ValueError("user_id is None")
        return str(uuid.UUID(str(value)))
    except (ValueError, TypeError):
        return str(fallback)


def normalize_document_ids(value: Any) -> list[str]:
    if value is None:
        return []
    if isinstance(value, str):
        text = value.strip()
        if not text:
            return []
        if "," in text:
            return [item.strip() for item in text.split(",") if item.strip()]
        return [text]
    if isinstance(value, (list, tuple, set)):
        ids: list[str] = []
        for item in value:
            if item is None:
                continue
            text = str(item).strip()
            if text:
                ids.append(text)
        return ids
    text = str(value).strip()
    return [text] if text else []


@dataclass(kw_only=True)
class IndexConfiguration:
    """Configuration class for indexing and retrieval operations.

    This class defines the parameters needed for configuring the indexing and
    retrieval processes, including user identification, embedding model selection,
    retriever provider choice, and search parameters.
    """
    default_user_id = uuid.UUID("12345678-1234-5678-1234-567812345678")
    user_id: str = field(default=str(default_user_id), metadata={"description": "Unique identifier for the user."})

    embedding_model: Annotated[
        str,
        {"__template_metadata__": {"kind": "embeddings"}},
    ] = field(
        default="all-MiniLM-L6-v2",
        metadata={
            "description": "Name of the embedding model to use. Must be a valid embedding model name."
        },
    )

    retriever_provider: Annotated[
        Literal["elastic", "elastic-local", "pinecone", "mongodb", "weaviate", "chroma", "qdrant", "pgvector"],
        {"__template_metadata__": {"kind": "retriever"}},
    ] = field(
        default="pgvector",
        metadata={
            "description": "The vector store provider to use for retrieval."
        },
    )

    search_kwargs: dict[str, Any] = field(
        default_factory=dict,
        metadata={
            "description": "Additional keyword arguments to pass to the search function of the retriever."
        },
    )
    selected_document_ids: list[str] = field(
        default_factory=list,
        metadata={
            "description": "Optional list of document IDs used to scope retrieval."
        },
    )

    def __post_init__(self) -> None:
        self.user_id = normalize_user_id(self.user_id, self.default_user_id)
        self.selected_document_ids = normalize_document_ids(self.selected_document_ids)

    @classmethod
    def from_runnable_config(
        cls: Type[T], config: RunnableConfig | None = None
    ) -> T:
        """Create an IndexConfiguration instance from a RunnableConfig object.

        Args:
            cls (Type[T]): The class itself.
            config (Optional[RunnableConfig]): The configuration object to use.

        Returns:
            T: An instance of IndexConfiguration with the specified configuration.
        """
        config = ensure_config(config)
        configurable = config.get("configurable") or {}
        _fields = {f.name for f in fields(cls) if f.init}
        values = {k: v for k, v in configurable.items() if k in _fields}
        values["user_id"] = normalize_user_id(values.get("user_id"), cls.default_user_id)
        values["selected_document_ids"] = normalize_document_ids(
            values.get("selected_document_ids")
        )
        return cls(**values)


T = TypeVar("T", bound=IndexConfiguration)


@dataclass(kw_only=True)
class Configuration(IndexConfiguration):
    """The configuration for the agent."""

    response_system_prompt: str = field(
        default=prompts.RESPONSE_SYSTEM_PROMPT,
        metadata={"description": "The system prompt used for generating responses."},
    )

    response_model: Annotated[str, {"__template_metadata__": {"kind": "llm"}}] = field(
        default="llama-3.3-70b-versatile",
        metadata={
            "description": "The language model used for generating responses. Should be in the form: provider/model-name."
        },
    )

    query_system_prompt: str = field(
        default=prompts.QUERY_SYSTEM_PROMPT,
        metadata={
            "description": "The system prompt used for processing and refining queries."
        },
    )

    query_model: Annotated[str, {"__template_metadata__": {"kind": "llm"}}] = field(
        default="llama-3.3-70b-versatile",
        metadata={
            "description": "The language model used for processing and refining queries. Should be in the form: provider/model-name."
        },
    )
