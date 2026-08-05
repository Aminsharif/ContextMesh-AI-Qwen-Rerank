import logging
import os
from pathlib import Path
from enum import Enum
from typing import Union

import weaviate
from langchain.embeddings.base import Embeddings
from langchain_community.vectorstores import Chroma, PGVector, Qdrant
from langchain_elasticsearch.vectorstores import ElasticsearchStore
from langchain_pinecone.vectorstores import PineconeVectorStore
from langchain_weaviate import WeaviateVectorStore


logger = logging.getLogger(__name__)


class VectorStoreType(Enum):
    WEAVIATE = "weaviate"
    CHROMA = "chroma"
    PINECONE = "pinecone"
    QDRANT = "qdrant"
    PGVECTOR = "pgvector"
    ELASTICSEARCH = "elasticsearch"
    FAISS = "faiss"


class VectorStoreFactory:
    @staticmethod
    def create_vector_store(
        store_type: VectorStoreType,
        embedding_model: Embeddings,
        **config,
    ) -> Union[WeaviateVectorStore, Chroma, PineconeVectorStore, ElasticsearchStore, Qdrant, PGVector]:
        if store_type == VectorStoreType.WEAVIATE:
            weaviate_url = _get_required_env("WEAVIATE_URL")
            weaviate_api_key = _get_required_env("WEAVIATE_API_KEY")
            client = weaviate.connect_to_weaviate_cloud(
                cluster_url=weaviate_url,
                auth_credentials=weaviate.classes.init.Auth.api_key(weaviate_api_key),
                skip_init_checks=True,
            )
            return WeaviateVectorStore(
                client=client,
                embedding=embedding_model,
                text_key="text",
                index_name=config.get("index_name", "Documents"),
            )

        if store_type == VectorStoreType.CHROMA:
            Path(config.get("persist_directory", "./chroma_db")).mkdir(parents=True, exist_ok=True)
            return Chroma(
                embedding_function=embedding_model,
                persist_directory=config.get("persist_directory", "./chroma_db"),
                collection_name=config.get("collection_name", "documents"),
            )

        if store_type == VectorStoreType.PINECONE:
            return PineconeVectorStore(
                embedding_model=embedding_model,
                api_key=config["api_key"],
                environment=config["environment"],
                index_name=config.get("index_name", "documents"),
                namespace=config.get("namespace", "default"),
            )

        if store_type == VectorStoreType.QDRANT:
            return Qdrant(
                client=config["client"],
                collection_name=config.get("collection_name", "documents"),
                embeddings=embedding_model,
            )

        if store_type == VectorStoreType.PGVECTOR:
            return PGVector(
                connection_string=config["connection_string"],
                embedding_function=embedding_model,
                collection_name=config.get("collection_name", "documents"),
            )

        if store_type == VectorStoreType.ELASTICSEARCH:
            return ElasticsearchStore(
                embedding_model=embedding_model,
                elasticsearch_url=config["elasticsearch_url"],
                username=config.get("username"),
                password=config.get("password"),
                api_key=config.get("api_key"),
                index_name=config.get("index_name", "documents"),
            )

        raise ValueError(f"Unsupported vector store type: {store_type}")


def _get_required_env(name: str) -> str:
    value = os.getenv(name)
    if not value:
        logger.error("Missing required environment variable name=%s", name)
        raise ValueError(f"Missing required environment variable: {name}")
    return value
