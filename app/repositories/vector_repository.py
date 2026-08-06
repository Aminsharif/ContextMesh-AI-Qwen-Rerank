import json
import logging
import threading
from pathlib import Path
from dataclasses import dataclass
from typing import Any, Iterable, Optional

from langchain_community.vectorstores import Chroma, PGVector, Qdrant
from langchain_core.documents import Document
from langchain_core.embeddings import Embeddings
from langchain_pinecone.vectorstores import PineconeVectorStore
from langchain_weaviate import WeaviateVectorStore
from sqlalchemy import create_engine, text
from sqlalchemy.exc import SQLAlchemyError
import weaviate
from weaviate.classes.query import Filter

from app.core.circuit_breaker import CircuitBreaker, CircuitOpenError
from app.core.config import Settings
from app.core.database import SessionLocal
from app.core.exceptions import AppException
from app.ingest.constants import FALLBACK_INDEX
from app.models.vector_active_revision import VectorActiveRevision

try:
    from qdrant_client import QdrantClient
    from qdrant_client.http import models as qdrant_models
except ImportError:
    QdrantClient = None
    qdrant_models = None


_VECTOR_BREAKERS: dict[str, CircuitBreaker] = {}
_VECTOR_BREAKER_LOCK = threading.Lock()


def _get_vector_breaker(provider_name: str) -> CircuitBreaker:
    """One breaker per backend provider name (e.g. "pgvector", "weaviate").

    Sharing across repository instances is the point: a per-instance
    breaker would reset on every `create_vector_repository(...)`, so an
    outage that lasted a single request burst would never trip. The
    provider name is the right granularity — different backends fail
    independently.
    """
    with _VECTOR_BREAKER_LOCK:
        breaker = _VECTOR_BREAKERS.get(provider_name)
        if breaker is None:
            breaker = CircuitBreaker(
                name=f"vector:{provider_name}",
                failure_threshold=5,
                cooldown_s=30.0,
            )
            _VECTOR_BREAKERS[provider_name] = breaker
        return breaker


class VectorRepository:
    provider_name = "unknown"

    @property
    def capabilities(self) -> "RetrievalBackendCapabilities":
        return RetrievalBackendCapabilities(provider=self.provider_name)

    def get_capabilities(self) -> "RetrievalBackendCapabilities":
        return self.capabilities

    @property
    def _breaker(self) -> CircuitBreaker:
        return _get_vector_breaker(self.provider_name)

    def store_documents(self, documents: Iterable[Document]) -> list[str]:
        raise NotImplementedError

    def delete_documents_by_document_id(self, document_id: str, staging: Optional[bool] = None) -> int:
        raise NotImplementedError

    def activate_batch(
        self,
        document_id: str,
        new_ids: Iterable[str],
        batch_id: Optional[str] = None,
    ) -> None:
        raise NotImplementedError

    def query_dense(self, request: "DenseQueryRequest") -> list["DenseQueryResult"]:
        raise NotImplementedError(f"{self.provider_name} does not implement filtered ANN query adapter")

    def bulk_upsert(self, documents: Iterable[Document], batch_size: int = 500) -> list[str]:
        buffered = list(documents)
        if not buffered:
            return []
        breaker = self._breaker
        if batch_size <= 0:
            return breaker.call(self.store_documents, buffered)
        all_ids: list[str] = []
        for offset in range(0, len(buffered), batch_size):
            slice_ = buffered[offset: offset + batch_size]
            all_ids.extend(breaker.call(self.store_documents, slice_))
        return all_ids

    def bulk_delete_by_document_ids(self, document_ids: Iterable[str], staging: Optional[bool] = None) -> int:
        deleted = 0
        breaker = self._breaker
        for document_id in document_ids:
            deleted += int(
                breaker.call(self.delete_documents_by_document_id, str(document_id), staging=staging) or 0
            )
        return deleted

    def safe_store_documents(self, documents: Iterable[Document]) -> list[str]:
        """Breaker-protected single-batch upsert.

        Use from progress-driven loops (e.g. the indexing worker) where
        you want per-batch heartbeats but still need the circuit breaker
        on every backend call.
        """
        return self._breaker.call(self.store_documents, list(documents))

    def clone_embeddings(self, reuse_map: list[tuple[str, str, dict]]) -> list[str]:
        """Copy existing vector rows with new metadata without calling the embedding API.

        Used by the section-level delta re-indexing path to reuse unchanged
        parents' embeddings across document versions.

        Args:
            reuse_map: list of (old_chunk_id, new_document_text, new_metadata)
                       where old_chunk_id is the chunk_id stored in cmetadata.

        Returns:
            New vector IDs for the cloned rows. Empty list if this backend
            does not support embedding cloning (non-pgvector backends fall
            back to full re-embed in the worker).
        """
        return []

    def set_active_revision(
        self,
        tenant_id: str,
        dense_revision: str | None,
        sparse_revision: str | None,
        metadata: dict[str, Any] | None = None,
    ) -> None:
        tid = str(tenant_id or "").strip()
        if not tid:
            raise AppException("tenant_id is required for active revision updates", 400, "active_revision_tenant_required")
        row_metadata = dict(metadata or {})
        row_metadata.setdefault("backend_provider", self.provider_name)
        try:
            with SessionLocal() as db:
                row = db.get(VectorActiveRevision, tid)
                if row is None:
                    row = VectorActiveRevision(tenant_id=tid)
                row.dense_revision = dense_revision
                row.sparse_revision = sparse_revision
                row.backend_provider = str(self.provider_name or "unknown")
                row.metadata_json = row_metadata
                db.add(row)
                db.commit()
        except SQLAlchemyError as exc:
            raise AppException(
                "Failed to persist active revision state; ensure migrations are applied",
                500,
                "active_revision_persist_failed",
            ) from exc

    def get_active_revision(self, tenant_id: str) -> dict[str, Any] | None:
        tid = str(tenant_id or "").strip()
        if not tid:
            return None
        try:
            with SessionLocal() as db:
                row = db.get(VectorActiveRevision, tid)
                if row is None:
                    return None
                metadata = row.metadata_json if isinstance(row.metadata_json, dict) else {}
                return {
                    "tenant_id": tid,
                    "dense_revision": row.dense_revision,
                    "sparse_revision": row.sparse_revision,
                    "metadata": metadata,
                    "backend_provider": row.backend_provider,
                    "updated_at": row.updated_at,
                }
        except SQLAlchemyError as exc:
            raise AppException(
                "Failed to read active revision state; ensure migrations are applied",
                500,
                "active_revision_read_failed",
            ) from exc

    def rollback_active_revision(
        self,
        tenant_id: str,
        dense_revision: str | None,
        sparse_revision: str | None,
        reason: str | None = None,
    ) -> None:
        metadata: dict[str, Any] = {}
        if reason:
            metadata["rollback_reason"] = str(reason)
        self.set_active_revision(
            tenant_id=tenant_id,
            dense_revision=dense_revision,
            sparse_revision=sparse_revision,
            metadata=metadata,
        )

    def health_check(self) -> "RetrievalHealthStatus":
        return RetrievalHealthStatus(provider=self.provider_name, healthy=True, details={"mode": "best_effort"})


@dataclass(frozen=True)
class RetrievalBackendCapabilities:
    provider: str
    supports_filtered_ann_queries: bool = False
    supports_bulk_upsert: bool = True
    supports_bulk_delete: bool = True
    supports_active_revision_switch: bool = False
    supports_health_checks: bool = True
    notes: str = ""


@dataclass(frozen=True)
class DenseQueryRequest:
    query_text: str
    top_k: int = 10
    filters: dict[str, Any] | None = None


@dataclass(frozen=True)
class DenseQueryResult:
    id: str
    score: float
    document: Document


@dataclass(frozen=True)
class RetrievalHealthStatus:
    provider: str
    healthy: bool
    details: dict[str, Any]


def _normalize_metadata_value(value):
    if value is None or isinstance(value, (str, int, float, bool)):
        return value
    if isinstance(value, Path):
        return str(value)
    if isinstance(value, (list, tuple, dict)):
        try:
            return json.dumps(value, default=str)
        except TypeError:
            return str(value)
    return str(value)


def _normalize_documents(docs: Iterable[Document]) -> list[Document]:
    normalized = []
    for doc in docs:
        metadata = doc.metadata or {}
        safe_metadata = {k: _normalize_metadata_value(v) for k, v in metadata.items()}
        normalized.append(Document(page_content=doc.page_content, metadata=safe_metadata))
    return normalized


class WeaviateVectorRepository(VectorRepository):
    provider_name = "weaviate"

    @property
    def capabilities(self) -> RetrievalBackendCapabilities:
        return RetrievalBackendCapabilities(
            provider=self.provider_name,
            supports_filtered_ann_queries=True,
            supports_bulk_upsert=True,
            supports_bulk_delete=True,
            supports_active_revision_switch=True,
            supports_health_checks=True,
            notes="Cloud-native ANN with metadata filters and shared active revision control",
        )

    def __init__(
        self,
        weaviate_url: str,
        weaviate_api_key: str,
        embedding: Embeddings | None = None,
        index_name: str = FALLBACK_INDEX,
    ):
        self.weaviate_url = weaviate_url
        self.weaviate_api_key = weaviate_api_key
        self.embedding = embedding
        self.index_name = index_name
        self.logger = logging.getLogger(__name__)

    def _connect_client(self):
        return weaviate.connect_to_weaviate_cloud(
            cluster_url=self.weaviate_url,
            auth_credentials=weaviate.classes.init.Auth.api_key(self.weaviate_api_key),
            skip_init_checks=True,
        )

    def store_documents(self, documents: Iterable[Document]) -> list[str]:
        docs = list(documents)
        if not docs:
            return []
        if self.embedding is None:
            raise ValueError("Embedding model is required for storing documents")
        client = self._connect_client()
        try:
            store = WeaviateVectorStore(
                client=client,
                index_name=self.index_name,
                text_key="text",
                embedding=self.embedding,
                attributes=[
                    "source",
                    "source_type",
                    "title",
                    "file_type",
                    "file_name",
                    "user_id",
                    "chunk_id",
                    "child_id",
                    "parent_id",
                    "document_id",
                    "document_version_id",
                    "chunk_index",
                    "prev_chunk",
                    "next_chunk",
                    "section",
                    "section_path",
                    "content_type",
                    "token_count",
                    "embedding_model",
                    "indexed_at",
                    "staging",
                    "index_batch_id",
                    "sheet_name",
                    "row_index",
                    "original_row_data",
                    "formatted_text_used_for_embedding",
                    "summary_type",
                    "row_limit_applied",
                    "file_id",
                    "tenant_id",
                    "columns",
                    "row_chunk_index",
                    "hierarchy_version",
                    "hierarchy_level",
                    "hierarchy_document_id",
                    "hierarchy_document_version_id",
                    "hierarchy_section_path",
                    "hierarchy_parent_id",
                    "hierarchy_child_id",
                    "hierarchy_path",
                ],
            )
            ids = store.add_documents(docs)
            self.logger.info("vector.store count=%s", len(ids))
            return [str(item) for item in ids]
        finally:
            client.close()

    def delete_documents_by_document_id(self, document_id: str, staging: Optional[bool] = None) -> int:
        client = self._connect_client()
        try:
            collection = client.collections.get(self.index_name)
            filters = Filter.by_property("document_id").equal(document_id)
            if staging is not None:
                filters = filters & Filter.by_property("staging").equal(staging)
            result = collection.data.delete_many(where=filters)
            deleted = getattr(result, "matches", 0) or 0
            self.logger.info("vector.delete document_id=%s deleted=%s", document_id, deleted)
            return deleted
        finally:
            client.close()

    def activate_batch(
        self,
        document_id: str,
        new_ids: Iterable[str],
        batch_id: Optional[str] = None,
    ) -> None:
        ids = list(new_ids)
        if not ids:
            return
        client = self._connect_client()
        try:
            collection = client.collections.get(self.index_name)
            collection.data.delete_many(
                where=Filter.by_property("document_id").equal(document_id)
                & Filter.by_property("staging").equal(False),
            )
            for item_id in ids:
                collection.data.update(
                    uuid=item_id,
                    properties={"staging": False},
                )
            self.logger.info("vector.activate document_id=%s new_ids=%s", document_id, len(ids))
        finally:
            client.close()

    def query_dense(self, request: DenseQueryRequest) -> list[DenseQueryResult]:
        if self.embedding is None:
            raise ValueError("Embedding model is required for ANN search")
        client = self._connect_client()
        try:
            store = WeaviateVectorStore(
                client=client,
                index_name=self.index_name,
                text_key="text",
                embedding=self.embedding,
            )
            docs = store.similarity_search(
                query=request.query_text,
                k=max(1, int(request.top_k)),
                filters=request.filters or {},
            )
            return [
                DenseQueryResult(
                    id=str((doc.metadata or {}).get("chunk_id") or (doc.metadata or {}).get("child_id") or ""),
                    score=0.0,
                    document=doc,
                )
                for doc in docs
            ]
        finally:
            client.close()

    def health_check(self) -> RetrievalHealthStatus:
        client = self._connect_client()
        try:
            collection = client.collections.get(self.index_name)
            aggregate = collection.aggregate.over_all(total_count=True)
            return RetrievalHealthStatus(
                provider=self.provider_name,
                healthy=True,
                details={"index_name": self.index_name, "total_count": int(getattr(aggregate, "total_count", 0) or 0)},
            )
        except Exception as exc:
            return RetrievalHealthStatus(
                provider=self.provider_name,
                healthy=False,
                details={"error": str(exc), "index_name": self.index_name},
            )
        finally:
            client.close()


class ChromaVectorRepository(VectorRepository):
    provider_name = "chroma"

    @property
    def capabilities(self) -> RetrievalBackendCapabilities:
        return RetrievalBackendCapabilities(
            provider=self.provider_name,
            supports_filtered_ann_queries=True,
            supports_bulk_upsert=True,
            supports_bulk_delete=True,
            supports_active_revision_switch=True,
            supports_health_checks=True,
            notes="Local/dev vector store with shared active revision control",
        )

    def __init__(
        self,
        persist_directory: str,
        collection_name: str,
        embedding: Embeddings | None = None,
    ):
        self.persist_directory = persist_directory
        self.collection_name = collection_name
        self.embedding = embedding
        self.logger = logging.getLogger(__name__)

    def _store(self) -> Chroma:
        Path(self.persist_directory).mkdir(parents=True, exist_ok=True)
        return Chroma(
            embedding_function=self.embedding,
            persist_directory=self.persist_directory,
            collection_name=self.collection_name,
        )

    def store_documents(self, documents: Iterable[Document]) -> list[str]:
        docs = list(documents)
        if not docs:
            return []
        if self.embedding is None:
            raise ValueError("Embedding model is required for storing documents")
        store = self._store()
        ids = store.add_documents(_normalize_documents(docs))
        if hasattr(store, "persist"):
            store.persist()
        self.logger.info("vector.store count=%s", len(ids))
        return [str(item) for item in ids]

    def delete_documents_by_document_id(self, document_id: str, staging: Optional[bool] = None) -> int:
        store = self._store()
        where_filter: dict = {"document_id": document_id}
        if staging is not None:
            where_filter["staging"] = staging
        store.delete(where=where_filter)
        if hasattr(store, "persist"):
            store.persist()
        self.logger.info("vector.delete document_id=%s", document_id)
        return 0

    def activate_batch(
        self,
        document_id: str,
        new_ids: Iterable[str],
        batch_id: Optional[str] = None,
    ) -> None:
        if not batch_id:
            return
        store = self._store()
        store.delete(
            where={
                "$and": [
                    {"document_id": document_id},
                    {"index_batch_id": {"$ne": batch_id}},
                ]
            }
        )
        if hasattr(store, "persist"):
            store.persist()
        self.logger.info("vector.activate document_id=%s batch_id=%s", document_id, batch_id)

    def query_dense(self, request: DenseQueryRequest) -> list[DenseQueryResult]:
        store = self._store()
        docs = store.similarity_search(
            query=request.query_text,
            k=max(1, int(request.top_k)),
            filter=request.filters or {},
        )
        return [
            DenseQueryResult(
                id=str((doc.metadata or {}).get("chunk_id") or (doc.metadata or {}).get("child_id") or ""),
                score=0.0,
                document=doc,
            )
            for doc in docs
        ]

    def health_check(self) -> RetrievalHealthStatus:
        try:
            store = self._store()
            count = int(store._collection.count()) if hasattr(store, "_collection") else 0
            return RetrievalHealthStatus(
                provider=self.provider_name,
                healthy=True,
                details={"collection_name": self.collection_name, "total_count": count},
            )
        except Exception as exc:
            return RetrievalHealthStatus(
                provider=self.provider_name,
                healthy=False,
                details={"error": str(exc), "collection_name": self.collection_name},
            )


class PineconeVectorRepository(VectorRepository):
    provider_name = "pinecone"

    @property
    def capabilities(self) -> RetrievalBackendCapabilities:
        return RetrievalBackendCapabilities(
            provider=self.provider_name,
            supports_filtered_ann_queries=True,
            supports_bulk_upsert=True,
            supports_bulk_delete=True,
            supports_active_revision_switch=True,
            supports_health_checks=True,
            notes="Managed ANN with metadata filters and shared active revision control",
        )

    def __init__(
        self,
        api_key: str,
        environment: str,
        index_name: str,
        namespace: Optional[str],
        embedding: Embeddings | None = None,
    ):
        self.api_key = api_key
        self.environment = environment
        self.index_name = index_name
        self.namespace = namespace
        self.embedding = embedding
        self.logger = logging.getLogger(__name__)

    def _store(self) -> PineconeVectorStore:
        return PineconeVectorStore(
            embedding_model=self.embedding,
            api_key=self.api_key,
            environment=self.environment,
            index_name=self.index_name,
            namespace=self.namespace or "default",
        )

    def store_documents(self, documents: Iterable[Document]) -> list[str]:
        docs = list(documents)
        if not docs:
            return []
        if self.embedding is None:
            raise ValueError("Embedding model is required for storing documents")
        store = self._store()
        ids = store.add_documents(_normalize_documents(docs))
        self.logger.info("vector.store count=%s", len(ids))
        return [str(item) for item in ids]

    def delete_documents_by_document_id(self, document_id: str, staging: Optional[bool] = None) -> int:
        store = self._store()
        filter_body: dict = {"document_id": {"$eq": document_id}}
        if staging is not None:
            filter_body["staging"] = {"$eq": staging}
        store.delete(filter=filter_body)
        self.logger.info("vector.delete document_id=%s", document_id)
        return 0

    def activate_batch(
        self,
        document_id: str,
        new_ids: Iterable[str],
        batch_id: Optional[str] = None,
    ) -> None:
        if not batch_id:
            return
        store = self._store()
        store.delete(
            filter={
                "$and": [
                    {"document_id": {"$eq": document_id}},
                    {"index_batch_id": {"$ne": batch_id}},
                ]
            }
        )
        self.logger.info("vector.activate document_id=%s batch_id=%s", document_id, batch_id)

    def query_dense(self, request: DenseQueryRequest) -> list[DenseQueryResult]:
        store = self._store()
        docs = store.similarity_search(
            query=request.query_text,
            k=max(1, int(request.top_k)),
            filter=request.filters or {},
        )
        return [
            DenseQueryResult(
                id=str((doc.metadata or {}).get("chunk_id") or (doc.metadata or {}).get("child_id") or ""),
                score=0.0,
                document=doc,
            )
            for doc in docs
        ]

    def health_check(self) -> RetrievalHealthStatus:
        try:
            _ = self._store()
            return RetrievalHealthStatus(
                provider=self.provider_name,
                healthy=True,
                details={"index_name": self.index_name, "namespace": self.namespace or "default"},
            )
        except Exception as exc:
            return RetrievalHealthStatus(
                provider=self.provider_name,
                healthy=False,
                details={"error": str(exc), "index_name": self.index_name},
            )


class QdrantVectorRepository(VectorRepository):
    provider_name = "qdrant"

    @property
    def capabilities(self) -> RetrievalBackendCapabilities:
        return RetrievalBackendCapabilities(
            provider=self.provider_name,
            supports_filtered_ann_queries=True,
            supports_bulk_upsert=True,
            supports_bulk_delete=True,
            supports_active_revision_switch=True,
            supports_health_checks=True,
            notes="Qdrant ANN + payload filters with shared active revision control",
        )

    def __init__(
        self,
        url: str,
        api_key: Optional[str],
        collection_name: str,
        embedding: Embeddings | None = None,
    ):
        self.url = url
        self.api_key = api_key
        self.collection_name = collection_name
        self.embedding = embedding
        self.logger = logging.getLogger(__name__)

    def _client(self) -> QdrantClient:
        if QdrantClient is None:
            raise ValueError("qdrant-client is not installed")
        return QdrantClient(url=self.url, api_key=self.api_key)

    def _store(self) -> Qdrant:
        return Qdrant(
            client=self._client(),
            collection_name=self.collection_name,
            embeddings=self.embedding,
        )

    def store_documents(self, documents: Iterable[Document]) -> list[str]:
        docs = list(documents)
        if not docs:
            return []
        if self.embedding is None:
            raise ValueError("Embedding model is required for storing documents")
        store = self._store()
        ids = store.add_documents(_normalize_documents(docs))
        self.logger.info("vector.store count=%s", len(ids))
        return [str(item) for item in ids]

    def delete_documents_by_document_id(self, document_id: str, staging: Optional[bool] = None) -> int:
        if qdrant_models is None:
            raise ValueError("qdrant-client is not installed")
        store = self._store()
        must = [
            qdrant_models.FieldCondition(
                key="document_id",
                match=qdrant_models.MatchValue(value=document_id),
            )
        ]
        if staging is not None:
            must.append(
                qdrant_models.FieldCondition(
                    key="staging",
                    match=qdrant_models.MatchValue(value=staging),
                )
            )
        store.delete(filter=qdrant_models.Filter(must=must))
        self.logger.info("vector.delete document_id=%s", document_id)
        return 0

    def activate_batch(
        self,
        document_id: str,
        new_ids: Iterable[str],
        batch_id: Optional[str] = None,
    ) -> None:
        if not batch_id:
            return
        if qdrant_models is None:
            raise ValueError("qdrant-client is not installed")
        store = self._store()
        store.delete(
            filter=qdrant_models.Filter(
                must=[
                    qdrant_models.FieldCondition(
                        key="document_id",
                        match=qdrant_models.MatchValue(value=document_id),
                    )
                ],
                must_not=[
                    qdrant_models.FieldCondition(
                        key="index_batch_id",
                        match=qdrant_models.MatchValue(value=batch_id),
                    )
                ],
            )
        )
        self.logger.info("vector.activate document_id=%s batch_id=%s", document_id, batch_id)

    def query_dense(self, request: DenseQueryRequest) -> list[DenseQueryResult]:
        store = self._store()
        docs = store.similarity_search(
            query=request.query_text,
            k=max(1, int(request.top_k)),
            filter=request.filters or {},
        )
        return [
            DenseQueryResult(
                id=str((doc.metadata or {}).get("chunk_id") or (doc.metadata or {}).get("child_id") or ""),
                score=0.0,
                document=doc,
            )
            for doc in docs
        ]

    def health_check(self) -> RetrievalHealthStatus:
        try:
            client = self._client()
            info = client.get_collection(self.collection_name)
            points_count = int(getattr(getattr(info, "points_count", None), "__int__", lambda: 0)() or 0)
            return RetrievalHealthStatus(
                provider=self.provider_name,
                healthy=True,
                details={"collection_name": self.collection_name, "points_count": points_count},
            )
        except Exception as exc:
            return RetrievalHealthStatus(
                provider=self.provider_name,
                healthy=False,
                details={"error": str(exc), "collection_name": self.collection_name},
            )

# Process-wide cache for PGVector instances to avoid Table redefinition errors
_PG_STORE_CACHE: dict[str, PGVector] = {}
_PG_STORE_LOCK = threading.Lock()

# Process-wide engine cache. Creating a fresh SQLAlchemy Engine per call costs
# ~50ms (connection-pool init, dialect setup) which dominated query time on
# small datasets — see scripts/bench_dense_latency.py before/after the
# engine-reuse fix in _query_dense_partitioned. SQLAlchemy engines are
# thread-safe so a process-wide map keyed by connection string is safe to
# share across all PgVectorRepository instances.
_PG_ENGINE_CACHE: dict[str, Any] = {}
_PG_ENGINE_LOCK = threading.Lock()


def _get_pg_engine(connection_string: str):
    cached = _PG_ENGINE_CACHE.get(connection_string)
    if cached is not None:
        return cached
    with _PG_ENGINE_LOCK:
        cached = _PG_ENGINE_CACHE.get(connection_string)
        if cached is None:
            cached = create_engine(connection_string)
            _PG_ENGINE_CACHE[connection_string] = cached
        return cached


class PgVectorRepository(VectorRepository):
    provider_name = "pgvector"

    @property
    def capabilities(self) -> RetrievalBackendCapabilities:
        return RetrievalBackendCapabilities(
            provider=self.provider_name,
            supports_filtered_ann_queries=True,
            supports_bulk_upsert=True,
            supports_bulk_delete=True,
            supports_active_revision_switch=True,
            supports_health_checks=True,
            notes="Postgres/pgvector with SQL-backed active revision metadata",
        )

    def __init__(
        self,
        connection_string: str,
        collection_name: str,
        embedding: Embeddings | None = None,
    ):
        self.connection_string = connection_string
        self.collection_name = collection_name
        self.embedding = embedding
        self.logger = logging.getLogger(__name__)
        self._cached_store: PGVector | None = None

    def _store(self) -> PGVector:
        if self._cached_store is None:
            cache_key = f"{self.connection_string}|{self.collection_name}|{id(self.embedding)}"
            with _PG_STORE_LOCK:
                if cache_key not in _PG_STORE_CACHE:
                    self.logger.info("vector.pg_init initializing new store for key=%s", cache_key)
                    _PG_STORE_CACHE[cache_key] = PGVector(
                        connection_string=self.connection_string,
                        embedding_function=self.embedding,
                        collection_name=self.collection_name,
                    )
                self._cached_store = _PG_STORE_CACHE[cache_key]
        return self._cached_store

    def store_documents(self, documents: Iterable[Document]) -> list[str]:
        docs = list(documents)
        if not docs:
            return []
        if self.embedding is None:
            raise ValueError("Embedding model is required for storing documents")

        # langchain_pg_embedding is PARTITION BY HASH (tenant_id). PG needs
        # the partition key value at INSERT time and forbids deriving it via
        # trigger or generated column on a partitioned table. LangChain's
        # bulk_save_objects path doesn't know our tenant_id column exists,
        # so we emit our own INSERT here. Reads still go through LangChain's
        # similarity_search unchanged.
        import uuid as _uuid
        from sqlalchemy import bindparam
        from sqlalchemy.dialects.postgresql import JSONB
        from sqlalchemy.orm import Session
        from pgvector.sqlalchemy import Vector

        normalized = _normalize_documents(docs)
        texts = [d.page_content for d in normalized]
        metadatas = [d.metadata or {} for d in normalized]

        # Resolve collection_id once via the LangChain helper so we keep the
        # exact same collection-name -> uuid mapping as before.
        store = self._store()
        with Session(store._bind) as session:
            collection = store.get_collection(session)
            if not collection:
                raise ValueError("Collection not found")
            collection_uuid = str(collection.uuid)

        embeddings = self.embedding.embed_documents(texts)
        ids: list[str] = []
        rows: list[dict] = []
        for text_value, metadata, embedding in zip(texts, metadatas, embeddings):
            tenant_id = metadata.get("tenant_id") or metadata.get("user_id")
            if not tenant_id:
                # Hard fail rather than silently writing to a default
                # partition. Caller (worker/indexing.py) sets tenant_id on
                # every metadata dict — a missing one is a bug we want loud.
                raise AppException(
                    "vector.store missing tenant_id in document metadata",
                    400,
                    "vector_store_tenant_required",
                )
            row_uuid = str(_uuid.uuid4())
            ids.append(row_uuid)
            rows.append({
                "uuid": row_uuid,
                "collection_id": collection_uuid,
                # The Vector + JSONB type adapters below handle the pg cast;
                # we pass plain Python objects.
                "embedding": [float(x) for x in embedding],
                "document": text_value,
                "cmetadata": metadata,
                "custom_id": row_uuid,
                "tenant_id": str(tenant_id),
            })

        # Determine vector dimension from the actual embedding output so the
        # table is created with the correct dimension (e.g. 1536 for
        # text-embedding-3-small, not a hardcoded 384).
        vec_dim = len(embeddings[0]) if embeddings else 384

        # Bind the embedding+cmetadata columns to their pg type adapters so
        # SQLAlchemy emits the right cast without us writing `::vector`/`::jsonb`
        # in the literal SQL (which fights SQLAlchemy's bind parser when it
        # sees `:bind::cast`).
        insert_stmt = text("""
            INSERT INTO langchain_pg_embedding
                (uuid, collection_id, embedding, document, cmetadata, custom_id, tenant_id)
            VALUES
                (:uuid, :collection_id, :embedding, :document, :cmetadata, :custom_id, :tenant_id)
        """).bindparams(
            bindparam("embedding", type_=Vector(vec_dim)),
            bindparam("cmetadata", type_=JSONB),
        )

        engine = _get_pg_engine(self.connection_string)
        with engine.begin() as conn:
            conn.execute(insert_stmt, rows)

        self.logger.info("vector.store count=%s", len(ids))
        return ids

    def clone_embeddings(self, reuse_map: list[tuple[str, str, dict]]) -> list[str]:
        """Copy pgvector rows with updated metadata, reusing the stored embedding vector.

        For each (old_chunk_id, new_document_text, new_metadata) in reuse_map, finds
        the existing row by cmetadata->>'chunk_id' and inserts a new row with the same
        embedding float array but fresh uuid and updated metadata. The embedding API
        is never called — compute savings scale with the fraction of unchanged sections.
        """
        if not reuse_map:
            return []
        import uuid as _uuid

        store = self._store()
        engine = _get_pg_engine(self.connection_string)
        from sqlalchemy.orm import Session as _Session
        with _Session(store._bind) as s:
            collection = store.get_collection(s)
            if not collection:
                self.logger.warning("vector.clone no collection found; falling back to empty")
                return []
            collection_uuid = str(collection.uuid)

        ids: list[str] = []
        with engine.begin() as conn:
            for old_chunk_id, new_document, new_metadata in reuse_map:
                tenant_id = str(new_metadata.get("tenant_id") or new_metadata.get("user_id") or "")
                new_uuid = str(_uuid.uuid4())
                result = conn.execute(
                    text("""
                        INSERT INTO langchain_pg_embedding
                            (uuid, collection_id, embedding, document, cmetadata, custom_id, tenant_id)
                        SELECT
                            :new_uuid,
                            :collection_id,
                            embedding,
                            :document,
                            :cmetadata::jsonb,
                            :new_uuid,
                            :tenant_id
                        FROM langchain_pg_embedding
                        WHERE cmetadata->>'chunk_id' = :old_chunk_id
                          AND collection_id = :collection_id
                        LIMIT 1
                        RETURNING uuid
                    """),
                    {
                        "new_uuid": new_uuid,
                        "collection_id": collection_uuid,
                        "document": new_document,
                        "cmetadata": json.dumps(new_metadata),
                        "tenant_id": tenant_id,
                        "old_chunk_id": old_chunk_id,
                    },
                )
                row = result.fetchone()
                if row:
                    ids.append(str(row[0]))
        self.logger.info("vector.clone cloned=%s requested=%s", len(ids), len(reuse_map))
        return ids

    def delete_documents_by_document_id(self, document_id: str, staging: Optional[bool] = None) -> int:
        engine = _get_pg_engine(self.connection_string)
        query_text = """
            DELETE FROM langchain_pg_embedding AS e
            USING langchain_pg_collection AS c
            WHERE e.collection_id = c.uuid
              AND c.name = :collection_name
              AND (
                    e.cmetadata ->> 'document_id' = :document_id
                 OR e.cmetadata ->> 'file_id' = :document_id
              )
        """
        params: dict[str, object] = {
            "collection_name": self.collection_name,
            "document_id": document_id,
        }
        if staging is not None:
            query_text += " AND COALESCE(LOWER(e.cmetadata ->> 'staging'), '') = :staging"
            params["staging"] = "true" if staging else "false"
        with engine.begin() as connection:
            result = connection.execute(text(query_text), params)
            deleted = int(result.rowcount or 0)
        self.logger.info("vector.delete document_id=%s deleted=%s", document_id, deleted)
        return deleted

    def activate_batch(
        self,
        document_id: str,
        new_ids: Iterable[str],
        batch_id: Optional[str] = None,
    ) -> None:
        if not batch_id:
            return
        engine = _get_pg_engine(self.connection_string)
        query = text(
            """
            DELETE FROM langchain_pg_embedding AS e
            USING langchain_pg_collection AS c
            WHERE e.collection_id = c.uuid
              AND c.name = :collection_name
              AND (
                    e.cmetadata ->> 'document_id' = :document_id
                 OR e.cmetadata ->> 'file_id' = :document_id
              )
              AND COALESCE(e.cmetadata ->> 'index_batch_id', '') <> :batch_id
            """
        )
        with engine.begin() as connection:
            connection.execute(
                query,
                {
                    "collection_name": self.collection_name,
                    "document_id": document_id,
                    "batch_id": batch_id,
                },
            )
        self.logger.info("vector.activate document_id=%s batch_id=%s", document_id, batch_id)

    def query_dense(self, request: DenseQueryRequest) -> list[DenseQueryResult]:
        # Phase B3 fast path: when the filter is a flat dict using only
        # `$in` operators (the shape every internal caller produces — see
        # _tenant_search_kwargs in app/agent/retrieval.py), we run our own
        # SQL with the tenant_id pinned at the top-level column. That gives
        # the planner what it needs to prune to one HNSW partition instead
        # of Append-walking all 16. EXPLAIN proof:
        #   - WITHOUT this: 16x Index Scan, one per partition
        #   - WITH this:    1x Index Scan on the matching partition
        # Anything that's not a flat-dict / $in falls back to LangChain's
        # similarity_search so we don't break $and/$or callers.
        if self._can_use_fast_dense_path(request.filters):
            try:
                return self._query_dense_partitioned(request)
            except Exception as exc:
                # On any failure in the new path, fall through to LangChain
                # rather than fail the request — the slower path is still
                # correct, just doesn't prune.
                self.logger.warning(
                    "vector.query_dense fast path failed; falling back to LangChain similarity_search",
                    exc_info=True,
                )

        store = self._store()
        try:
            docs = store.similarity_search(
                query=request.query_text,
                k=max(1, int(request.top_k)),
                filter=request.filters or {},
            )
            return [
                DenseQueryResult(
                    id=str((doc.metadata or {}).get("chunk_id") or (doc.metadata or {}).get("child_id") or ""),
                    score=0.0,
                    document=doc,
                )
                for doc in docs
            ]
        except Exception as exc:
            # Check for PostgreSQL dimension mismatch error
            err_msg = str(exc).lower()
            if "different vector dimensions" in err_msg or "dataerror" in err_msg:
                # Extract dimensions if possible from error string
                import re
                dims = re.findall(r"\d+", err_msg)
                detail = f" (dimensions: {', '.join(dims)})" if dims else ""
                error_info = (
                    f"Vector store dimension mismatch detected{detail}. "
                    "This usually happens when the current embedding model (e.g., 384-dim HuggingFace) "
                    "does not match the model used for indexing (e.g., 1536-dim OpenAI). "
                    "Please re-index your documents or switch embedding settings."
                )
                self.logger.error("vector.query_error mismatch: %s", error_info)
                from app.core.exceptions import AppException
                raise AppException(error_info, 400, "vector_dimension_mismatch")
            
            self.logger.exception("vector.query_error")
            from app.core.exceptions import AppException
            raise AppException(f"Vector search failed: {str(exc)}", 500, "vector_search_failed") from exc

    @staticmethod
    def _can_use_fast_dense_path(filters: dict | None) -> bool:
        # Eligible only for the simple flat-dict / $in shape that internal
        # callers produce. Any $and/$or/nested operator => fall back to
        # LangChain's filter compiler so we don't have to re-implement
        # boolean filter algebra.
        if not isinstance(filters, dict) or not filters:
            return False
        if not filters.get("tenant_id"):
            return False
        for key, value in filters.items():
            if key.startswith("$"):
                return False
            if not isinstance(value, dict):
                return False
            if set(value.keys()) != {"$in"}:
                return False
            if not isinstance(value["$in"], (list, tuple)):
                return False
        return True

    def _query_dense_partitioned(self, request: "DenseQueryRequest") -> list["DenseQueryResult"]:
        # Resolve collection once (matches LangChain's behavior so we don't
        # accidentally hit a different collection's vectors).
        from sqlalchemy.orm import Session
        from sqlalchemy import bindparam
        from pgvector.sqlalchemy import Vector

        store = self._store()
        with Session(store._bind) as session:
            collection = store.get_collection(session)
            if not collection:
                raise ValueError("Collection not found")
            collection_uuid = str(collection.uuid)

        if self.embedding is None:
            raise ValueError("Embedding model is required for dense queries")
        query_vector = [float(x) for x in self.embedding.embed_query(str(request.query_text or ""))]
        top_k = max(1, int(request.top_k))

        # Build the WHERE: tenant_id pinned at the top-level column (drives
        # partition pruning), plus any other $in filters projected onto
        # cmetadata. Only the FAST PATH semantics — _can_use_fast_dense_path
        # already guarantees the filter shape.
        filters = request.filters or {}
        where_clauses = ["e.collection_id = :collection_id"]
        params: dict[str, Any] = {
            "collection_id": collection_uuid,
            "qvec": query_vector,
            "top_k": top_k,
        }

        tenant_values = [str(v) for v in filters["tenant_id"]["$in"] if v is not None]
        if tenant_values:
            where_clauses.append("e.tenant_id = ANY(:tenant_ids)")
            params["tenant_ids"] = tenant_values

        for idx, (key, val) in enumerate(filters.items()):
            if key == "tenant_id":
                continue
            in_values = val["$in"]
            normalized = []
            for v in in_values:
                if v is None:
                    continue
                # JSONB ->> always yields text — stringify so '$in' includes
                # both Python booleans/ints and their JSON-string form
                # (matches how LangChain's filter compiler did it before).
                normalized.append(str(v) if not isinstance(v, str) else v)
            if not normalized:
                continue
            key_param = f"fkey_{idx}"
            val_param = f"fval_{idx}"
            where_clauses.append(f"e.cmetadata->>:{key_param} = ANY(:{val_param})")
            params[key_param] = key
            params[val_param] = normalized

        sql = text(f"""
            SELECT e.uuid, e.document, e.cmetadata,
                   e.embedding <=> :qvec AS distance
            FROM langchain_pg_embedding AS e
            WHERE {' AND '.join(where_clauses)}
            ORDER BY e.embedding <=> :qvec
            LIMIT :top_k
        """).bindparams(bindparam("qvec", type_=Vector(len(query_vector))))

        # Reuse the LangChain PGVector store's pooled engine — creating a
        # fresh engine + disposing per call costs ~50ms each (engine init,
        # type registration, pool warmup) which dominates the actual query
        # at small dataset size.
        with store._bind.connect() as conn:
            rows = conn.execute(sql, params).mappings().all()

        results: list[DenseQueryResult] = []
        for row in rows:
            metadata = row["cmetadata"] if isinstance(row["cmetadata"], dict) else {}
            doc = Document(page_content=row["document"] or "", metadata=dict(metadata))
            distance = float(row["distance"]) if row["distance"] is not None else 0.0
            # Cosine distance -> similarity score (1 - distance) so callers
            # comparing across providers see a similar 0..1 magnitude. This
            # is consistent with what the existing reranker step expects;
            # the LangChain path returned 0.0 (it didn't expose the score),
            # so this is strictly more information, not a different shape.
            similarity = max(0.0, min(1.0, 1.0 - distance))
            results.append(DenseQueryResult(
                id=str(metadata.get("chunk_id") or metadata.get("child_id") or ""),
                score=similarity,
                document=doc,
            ))
        return results

    def set_active_revision(
        self,
        tenant_id: str,
        dense_revision: str | None,
        sparse_revision: str | None,
        metadata: dict[str, Any] | None = None,
    ) -> None:
        super().set_active_revision(
            tenant_id=tenant_id,
            dense_revision=dense_revision,
            sparse_revision=sparse_revision,
            metadata=metadata,
        )

    def get_active_revision(self, tenant_id: str) -> dict[str, Any] | None:
        return super().get_active_revision(tenant_id=tenant_id)

    def health_check(self) -> RetrievalHealthStatus:
        engine = _get_pg_engine(self.connection_string)
        try:
            with engine.begin() as connection:
                connection.execute(text("SELECT 1"))
            return RetrievalHealthStatus(
                provider=self.provider_name,
                healthy=True,
                details={"collection_name": self.collection_name},
            )
        except Exception as exc:
            return RetrievalHealthStatus(
                provider=self.provider_name,
                healthy=False,
                details={"error": str(exc), "collection_name": self.collection_name},
            )


def validate_vector_store_settings(settings: Settings) -> None:
    provider = (settings.VECTOR_STORE_PROVIDER or "pgvector").lower()
    if provider == "weaviate":
        if not settings.WEAVIATE_URL or not settings.WEAVIATE_API_KEY:
            raise ValueError("WEAVIATE_URL and WEAVIATE_API_KEY must be set for weaviate")
        return
    if provider == "pinecone":
        if not settings.PINECONE_API_KEY or not settings.PINECONE_ENVIRONMENT or not settings.PINECONE_INDEX_NAME:
            raise ValueError("PINECONE_API_KEY, PINECONE_ENVIRONMENT, and PINECONE_INDEX_NAME must be set")
        return
    if provider == "chroma":
        if not settings.CHROMA_PERSIST_DIRECTORY or not settings.CHROMA_COLLECTION_NAME:
            raise ValueError("CHROMA_PERSIST_DIRECTORY and CHROMA_COLLECTION_NAME must be set")
        return
    if provider == "qdrant":
        if not settings.QDRANT_URL or not settings.QDRANT_COLLECTION_NAME:
            raise ValueError("QDRANT_URL and QDRANT_COLLECTION_NAME must be set")
        return
    if provider == "pgvector":
        if not settings.PGVECTOR_CONNECTION_STRING or not settings.PGVECTOR_COLLECTION_NAME:
            raise ValueError("PGVECTOR_CONNECTION_STRING and PGVECTOR_COLLECTION_NAME must be set")
        return
    raise ValueError(f"Unsupported vector store provider: {provider}")


def create_vector_repository(
    settings: Settings,
    embedding: Embeddings | None = None,
) -> VectorRepository:
    provider = (settings.VECTOR_STORE_PROVIDER or "pgvector").lower()
    if provider == "weaviate":
        return WeaviateVectorRepository(
            weaviate_url=settings.WEAVIATE_URL or "",
            weaviate_api_key=settings.WEAVIATE_API_KEY or "",
            embedding=embedding,
            index_name=settings.WEAVIATE_INDEX_NAME or FALLBACK_INDEX,
        )
    if provider == "pinecone":
        return PineconeVectorRepository(
            api_key=settings.PINECONE_API_KEY or "",
            environment=settings.PINECONE_ENVIRONMENT or "",
            index_name=settings.PINECONE_INDEX_NAME or FALLBACK_INDEX,
            namespace=settings.PINECONE_NAMESPACE,
            embedding=embedding,
        )
    if provider == "chroma":
        return ChromaVectorRepository(
            persist_directory=settings.CHROMA_PERSIST_DIRECTORY or "./chroma_db",
            collection_name=settings.CHROMA_COLLECTION_NAME or FALLBACK_INDEX,
            embedding=embedding,
        )
    if provider == "qdrant":
        return QdrantVectorRepository(
            url=settings.QDRANT_URL or "",
            api_key=settings.QDRANT_API_KEY,
            collection_name=settings.QDRANT_COLLECTION_NAME or FALLBACK_INDEX,
            embedding=embedding,
        )
    if provider == "pgvector":
        return PgVectorRepository(
            connection_string=settings.PGVECTOR_CONNECTION_STRING or "",
            collection_name=settings.PGVECTOR_COLLECTION_NAME or FALLBACK_INDEX,
            embedding=embedding,
        )
    raise ValueError(f"Unsupported vector store provider: {provider}")
