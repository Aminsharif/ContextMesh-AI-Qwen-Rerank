import json
import logging
from typing import Any

from fastapi import APIRouter, Depends, Query
from sqlalchemy import create_engine, select, text
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.core.database import get_db
from app.core.dependencies import get_current_user, require_admin
from app.core.exceptions import AppException
from app.ingest.constants import FALLBACK_INDEX
from app.models.document import Document
from app.schemas.common import ResponseModel
from app.utils.responses import success_response


router = APIRouter(dependencies=[Depends(get_current_user)])
logger = logging.getLogger(__name__)


def _provider_configuration(settings) -> dict[str, Any] | None:
    provider_name = (settings.VECTOR_STORE_PROVIDER or "").strip().lower()
    if provider_name == "weaviate":
        if not settings.WEAVIATE_URL or not settings.WEAVIATE_API_KEY:
            return None
        return {
            "provider": "weaviate",
            "index_name": settings.WEAVIATE_INDEX_NAME or FALLBACK_INDEX,
            "weaviate_url": settings.WEAVIATE_URL,
            "weaviate_api_key": settings.WEAVIATE_API_KEY,
        }
    if provider_name == "pinecone":
        if not settings.PINECONE_API_KEY or not settings.PINECONE_INDEX_NAME:
            return None
        return {
            "provider": "pinecone",
            "index_name": settings.PINECONE_INDEX_NAME,
            "pinecone_api_key": settings.PINECONE_API_KEY,
            "pinecone_namespace": settings.PINECONE_NAMESPACE or "default",
        }
    if provider_name == "chroma":
        if not settings.CHROMA_PERSIST_DIRECTORY or not settings.CHROMA_COLLECTION_NAME:
            return None
        return {
            "provider": "chroma",
            "index_name": settings.CHROMA_COLLECTION_NAME,
            "chroma_persist_directory": settings.CHROMA_PERSIST_DIRECTORY,
            "chroma_collection_name": settings.CHROMA_COLLECTION_NAME,
        }
    if provider_name == "qdrant":
        if not settings.QDRANT_URL or not settings.QDRANT_COLLECTION_NAME:
            return None
        return {
            "provider": "qdrant",
            "index_name": settings.QDRANT_COLLECTION_NAME,
            "qdrant_url": settings.QDRANT_URL,
            "qdrant_api_key": settings.QDRANT_API_KEY,
            "qdrant_collection_name": settings.QDRANT_COLLECTION_NAME,
        }
    if provider_name == "pgvector":
        if not settings.PGVECTOR_CONNECTION_STRING or not settings.PGVECTOR_COLLECTION_NAME:
            return None
        return {
            "provider": "pgvector",
            "index_name": settings.PGVECTOR_COLLECTION_NAME,
            "pgvector_connection_string": settings.PGVECTOR_CONNECTION_STRING,
            "pgvector_collection_name": settings.PGVECTOR_COLLECTION_NAME,
        }
    return None


def _build_vector_chunk_record(
    provider: str,
    index_name: str,
    item_id: str,
    chunk_text: str | None,
    metadata: dict[str, Any] | None,
) -> dict[str, Any]:
    source_metadata = metadata or {}
    metadata_document_id = source_metadata.get("document_id")
    metadata_user_id = source_metadata.get("user_id")
    metadata_file_name = source_metadata.get("file_name")
    metadata_staging = source_metadata.get("staging")
    metadata_source_type = source_metadata.get("source_type")
    metadata_chunk_id = source_metadata.get("chunk_id")
    metadata_child_id = source_metadata.get("child_id")
    metadata_parent_id = source_metadata.get("parent_id")
    metadata_document_version_id = source_metadata.get("document_version_id")
    metadata_chunk_index = source_metadata.get("chunk_index")
    metadata_prev_chunk = source_metadata.get("prev_chunk")
    metadata_next_chunk = source_metadata.get("next_chunk")
    metadata_section = source_metadata.get("section")
    metadata_content_type = source_metadata.get("content_type")
    metadata_token_count = source_metadata.get("token_count")
    metadata_embedding_model = source_metadata.get("embedding_model")
    metadata_indexed_at = source_metadata.get("indexed_at")
    metadata_section_path = source_metadata.get("section_path")
    metadata_hierarchy_level = source_metadata.get("hierarchy_level")
    metadata_hierarchy_path = source_metadata.get("hierarchy_path")
    staging_value: bool | None
    if isinstance(metadata_staging, bool):
        staging_value = metadata_staging
    elif isinstance(metadata_staging, str):
        normalized_staging = metadata_staging.strip().lower()
        if normalized_staging in {"true", "1", "yes"}:
            staging_value = True
        elif normalized_staging in {"false", "0", "no"}:
            staging_value = False
        else:
            staging_value = None
    else:
        staging_value = None
    token_count_value: int | None
    if isinstance(metadata_token_count, bool):
        token_count_value = int(metadata_token_count)
    elif isinstance(metadata_token_count, int):
        token_count_value = metadata_token_count
    elif isinstance(metadata_token_count, float):
        token_count_value = int(metadata_token_count)
    elif isinstance(metadata_token_count, str):
        try:
            token_count_value = int(float(metadata_token_count.strip()))
        except Exception:
            token_count_value = None
    else:
        token_count_value = None
    return {
        "id": str(item_id),
        "provider": provider,
        "index_name": index_name,
        "document_id": str(metadata_document_id) if metadata_document_id is not None else None,
        "user_id": str(metadata_user_id) if metadata_user_id is not None else None,
        "file_name": str(metadata_file_name) if metadata_file_name is not None else None,
        "source_type": str(metadata_source_type) if metadata_source_type is not None else None,
        "chunk_id": str(metadata_chunk_id) if metadata_chunk_id is not None else None,
        "child_id": str(metadata_child_id) if metadata_child_id is not None else None,
        "parent_id": str(metadata_parent_id) if metadata_parent_id is not None else None,
        "document_version_id": str(metadata_document_version_id) if metadata_document_version_id is not None else None,
        "chunk_index": str(metadata_chunk_index) if metadata_chunk_index is not None else None,
        "prev_chunk": str(metadata_prev_chunk) if metadata_prev_chunk is not None else None,
        "next_chunk": str(metadata_next_chunk) if metadata_next_chunk is not None else None,
        "section": str(metadata_section) if metadata_section is not None else None,
        "section_path": str(metadata_section_path) if metadata_section_path is not None else None,
        "content_type": str(metadata_content_type) if metadata_content_type is not None else None,
        "hierarchy_level": str(metadata_hierarchy_level) if metadata_hierarchy_level is not None else None,
        "hierarchy_path": str(metadata_hierarchy_path) if metadata_hierarchy_path is not None else None,
        "token_count": token_count_value,
        "embedding_model": str(metadata_embedding_model) if metadata_embedding_model is not None else None,
        "indexed_at": str(metadata_indexed_at) if metadata_indexed_at is not None else None,
        "chunk_text": chunk_text or "",
        "staging": staging_value,
        "metadata": source_metadata,
    }


def _collect_weaviate_chunks(config: dict[str, Any], scan_limit: int) -> list[dict[str, Any]]:
    import weaviate
    from weaviate.classes.query import MetadataQuery

    client = weaviate.connect_to_weaviate_cloud(
        cluster_url=config["weaviate_url"],
        auth_credentials=weaviate.classes.init.Auth.api_key(config["weaviate_api_key"]),
        skip_init_checks=True,
    )
    try:
        collection = client.collections.get(config["index_name"])
        items: list[dict[str, Any]] = []
        offset = 0
        batch_size = max(1, min(500, scan_limit))
        while len(items) < scan_limit:
            response = collection.query.fetch_objects(
                limit=min(batch_size, scan_limit - len(items)),
                offset=offset,
                return_properties=[
                    "text",
                    "document_id",
                    "user_id",
                    "file_name",
                    "source_type",
                    "chunk_id",
                    "child_id",
                    "parent_id",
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
                    "hierarchy_level",
                    "hierarchy_path",
                ],
                return_metadata=MetadataQuery(creation_time=True),
            )
            objects = response.objects or []
            if not objects:
                break
            for obj in objects:
                properties = dict(getattr(obj, "properties", {}) or {})
                items.append(
                    _build_vector_chunk_record(
                        provider="weaviate",
                        index_name=config["index_name"],
                        item_id=str(getattr(obj, "uuid", "")),
                        chunk_text=str(properties.get("text") or ""),
                        metadata=properties,
                    )
                )
            offset += len(objects)
            if len(objects) < batch_size:
                break
        return items
    finally:
        client.close()


def _collect_chroma_chunks(config: dict[str, Any], scan_limit: int) -> list[dict[str, Any]]:
    from langchain_community.vectorstores import Chroma

    store = Chroma(
        embedding_function=None,
        persist_directory=config["chroma_persist_directory"],
        collection_name=config["chroma_collection_name"],
    )
    items: list[dict[str, Any]] = []
    offset = 0
    batch_size = max(1, min(1000, scan_limit))
    while len(items) < scan_limit:
        payload = store.get(
            limit=min(batch_size, scan_limit - len(items)),
            offset=offset,
            include=["documents", "metadatas"],
        )
        ids = payload.get("ids", []) or []
        docs = payload.get("documents", []) or []
        metadatas = payload.get("metadatas", []) or []
        if not ids:
            break
        for idx, item_id in enumerate(ids):
            metadata = metadatas[idx] if idx < len(metadatas) and isinstance(metadatas[idx], dict) else {}
            chunk_text = docs[idx] if idx < len(docs) else ""
            items.append(
                _build_vector_chunk_record(
                    provider="chroma",
                    index_name=config["index_name"],
                    item_id=str(item_id),
                    chunk_text=str(chunk_text or ""),
                    metadata=metadata,
                )
            )
        offset += len(ids)
        if len(ids) < batch_size:
            break
    return items


def _collect_qdrant_chunks(config: dict[str, Any], scan_limit: int) -> list[dict[str, Any]]:
    from qdrant_client import QdrantClient

    client = QdrantClient(url=config["qdrant_url"], api_key=config.get("qdrant_api_key"))
    items: list[dict[str, Any]] = []
    next_offset = None
    while len(items) < scan_limit:
        points, next_offset = client.scroll(
            collection_name=config["qdrant_collection_name"],
            limit=min(100, scan_limit - len(items)),
            with_payload=True,
            with_vectors=False,
            offset=next_offset,
        )
        if not points:
            break
        for point in points:
            payload = dict(getattr(point, "payload", {}) or {})
            metadata = payload.get("metadata") if isinstance(payload.get("metadata"), dict) else payload
            chunk_text = str(payload.get("page_content") or payload.get("text") or "")
            items.append(
                _build_vector_chunk_record(
                    provider="qdrant",
                    index_name=config["index_name"],
                    item_id=str(getattr(point, "id", "")),
                    chunk_text=chunk_text,
                    metadata=metadata if isinstance(metadata, dict) else {},
                )
            )
        if next_offset is None:
            break
    return items


def _extract_pinecone_ids(list_response: Any) -> list[str]:
    if list_response is None:
        return []
    if isinstance(list_response, list):
        values: list[str] = []
        for item in list_response:
            if isinstance(item, str):
                values.append(item)
            elif isinstance(item, dict) and item.get("id"):
                values.append(str(item["id"]))
        return values
    if isinstance(list_response, dict):
        vectors = list_response.get("vectors")
        if isinstance(vectors, list):
            return [str(item.get("id")) for item in vectors if isinstance(item, dict) and item.get("id")]
        ids = list_response.get("ids")
        if isinstance(ids, list):
            return [str(item) for item in ids]
    if hasattr(list_response, "vectors"):
        vectors = getattr(list_response, "vectors")
        if isinstance(vectors, list):
            return [str(item.id) for item in vectors if hasattr(item, "id")]
    return []


def _collect_pinecone_chunks(config: dict[str, Any], scan_limit: int) -> list[dict[str, Any]]:
    from pinecone import Pinecone

    client = Pinecone(api_key=config["pinecone_api_key"])
    index = client.Index(config["index_name"])
    namespace = config["pinecone_namespace"]
    listed_ids: list[str] = []
    pagination_token = None
    while len(listed_ids) < scan_limit:
        response = index.list_paginated(
            prefix="",
            limit=min(100, scan_limit - len(listed_ids)),
            pagination_token=pagination_token,
            namespace=namespace,
        )
        ids = _extract_pinecone_ids(response)
        if not ids:
            break
        listed_ids.extend(ids)
        token = None
        if isinstance(response, dict):
            token = response.get("pagination_token")
        elif hasattr(response, "pagination_token"):
            token = getattr(response, "pagination_token")
        pagination_token = token
        if not pagination_token:
            break
    fetch_ids = listed_ids[:scan_limit]
    if not fetch_ids:
        return []
    fetch_response = index.fetch(ids=fetch_ids, namespace=namespace)
    vectors: dict[str, Any] = {}
    if isinstance(fetch_response, dict):
        vectors = fetch_response.get("vectors", {}) or {}
    elif hasattr(fetch_response, "vectors"):
        vectors_attr = getattr(fetch_response, "vectors")
        if isinstance(vectors_attr, dict):
            vectors = vectors_attr
    items: list[dict[str, Any]] = []
    for vector_id, vector_data in vectors.items():
        metadata = vector_data.get("metadata", {}) if isinstance(vector_data, dict) else {}
        chunk_text = ""
        if isinstance(metadata, dict):
            chunk_text = str(metadata.get("text") or metadata.get("page_content") or "")
        items.append(
            _build_vector_chunk_record(
                provider="pinecone",
                index_name=config["index_name"],
                item_id=str(vector_id),
                chunk_text=chunk_text,
                metadata=metadata if isinstance(metadata, dict) else {},
            )
        )
    return items


def _collect_pgvector_chunks(config: dict[str, Any], scan_limit: int) -> list[dict[str, Any]]:
    engine = create_engine(config["pgvector_connection_string"])
    query = text(
        """
        SELECT DISTINCT ON (e.uuid) e.uuid::text AS id, e.document AS chunk_text, e.cmetadata AS metadata
        FROM langchain_pg_embedding AS e
        INNER JOIN langchain_pg_collection AS c ON c.uuid = e.collection_id
        WHERE c.name = :collection_name
        ORDER BY e.uuid
        LIMIT :batch_limit OFFSET :offset
        """
    )
    try:
        rows: list[Any] = []
        offset = 0
        batch_size = max(1, min(1000, scan_limit))
        with engine.connect() as connection:
            while len(rows) < scan_limit:
                batch_rows = connection.execute(
                    query,
                    {
                        "collection_name": config["pgvector_collection_name"],
                        "batch_limit": min(batch_size, scan_limit - len(rows)),
                        "offset": offset,
                    },
                ).all()
                if not batch_rows:
                    break
                rows.extend(batch_rows)
                offset += len(batch_rows)
                if len(batch_rows) < batch_size:
                    break
    finally:
        engine.dispose()
    items: list[dict[str, Any]] = []
    for row in rows:
        metadata: dict[str, Any]
        if isinstance(row.metadata, dict):
            metadata = row.metadata
        elif isinstance(row.metadata, str):
            try:
                parsed_metadata = json.loads(row.metadata)
                metadata = parsed_metadata if isinstance(parsed_metadata, dict) else {}
            except Exception:
                metadata = {}
        else:
            metadata = {}
        items.append(
            _build_vector_chunk_record(
                provider="pgvector",
                index_name=config["index_name"],
                item_id=str(row.id),
                chunk_text=str(row.chunk_text or ""),
                metadata=metadata,
            )
        )
    return items


def _collect_vector_chunks(settings, scan_limit: int) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    provider = _provider_configuration(settings)
    if not provider:
        provider_name = (settings.VECTOR_STORE_PROVIDER or "").strip().lower() or "unknown"
        return [], [
            {
                "provider": provider_name,
                "index_name": "",
                "status": "unavailable",
                "error": "Configured provider is missing required settings",
                "chunk_count": 0,
            }
        ]
    chunks: list[dict[str, Any]] = []
    provider_states: list[dict[str, Any]] = []
    collectors = {
        "weaviate": _collect_weaviate_chunks,
        "chroma": _collect_chroma_chunks,
        "pinecone": _collect_pinecone_chunks,
        "qdrant": _collect_qdrant_chunks,
        "pgvector": _collect_pgvector_chunks,
    }
    provider_name = provider["provider"]
    provider_index = provider["index_name"]
    collector = collectors.get(provider_name)
    if not collector:
        return [], [
            {
                "provider": provider_name,
                "index_name": provider_index,
                "status": "unsupported",
                "error": "Provider collector is not available",
                "chunk_count": 0,
            }
        ]
    try:
        provider_chunks = collector(provider, scan_limit)
        chunks.extend(provider_chunks)
        provider_states.append(
            {
                "provider": provider_name,
                "index_name": provider_index,
                "status": "ok",
                "error": None,
                "chunk_count": len(provider_chunks),
            }
        )
    except Exception as exc:
        logger.exception(
            "vector_chunks.collect_error provider=%s index=%s error=%s",
            provider_name,
            provider_index,
            exc,
        )
        provider_states.append(
            {
                "provider": provider_name,
                "index_name": provider_index,
                "status": "error",
                "error": str(exc),
                "chunk_count": 0,
            }
        )
    return chunks, provider_states


def _chunk_matches_filters(
    chunk: dict[str, Any],
    provider: str | None,
    document_id: str | None,
    user_id: str | None,
    file_name: str | None,
    search: str | None,
    staging: bool | None,
) -> bool:
    if provider and chunk.get("provider") != provider:
        return False
    if document_id and (chunk.get("document_id") or "") != document_id:
        return False
    if user_id and (chunk.get("user_id") or "") != user_id:
        return False
    if file_name:
        file_name_value = str(chunk.get("file_name") or "").lower()
        if file_name.lower() not in file_name_value:
            return False
    if staging is not None and chunk.get("staging") != staging:
        return False
    if search:
        search_term = search.lower()
        text_blob = str(chunk.get("chunk_text") or "").lower()
        file_name_blob = str(chunk.get("file_name") or "").lower()
        metadata_blob = json.dumps(chunk.get("metadata") or {}, default=str).lower()
        if search_term not in text_blob and search_term not in file_name_blob and search_term not in metadata_blob:
            return False
    return True


def _apply_document_file_names(chunks: list[dict[str, Any]], db: Session) -> None:
    document_ids = sorted(
        {
            str(chunk.get("document_id")).strip()
            for chunk in chunks
            if chunk.get("document_id") is not None and str(chunk.get("document_id")).strip()
        }
    )
    if not document_ids:
        return
    rows = db.execute(
        select(Document.id, Document.file_name).where(Document.id.in_(document_ids))
    ).all()
    file_name_lookup = {str(row.id): str(row.file_name or "") for row in rows}
    for chunk in chunks:
        document_id = chunk.get("document_id")
        if document_id is None:
            continue
        resolved_file_name = file_name_lookup.get(str(document_id))
        if resolved_file_name:
            chunk["file_name"] = resolved_file_name


def _build_vector_chunks(
    db: Session,
    provider: str | None,
    document_id: str | None,
    user_id: str | None,
    file_name: str | None,
    search: str | None,
    staging: bool | None,
    limit: int,
    offset: int,
) -> tuple[list[dict[str, Any]], int, list[dict[str, Any]]]:
    settings = get_settings()
    configured_scan_limit = int(getattr(settings, "VECTOR_CHUNKS_SCAN_LIMIT", 100000) or 100000)
    minimum_required = max(limit + offset, 1)
    scan_limit = max(configured_scan_limit, minimum_required)
    chunks, providers = _collect_vector_chunks(settings, scan_limit)
    _apply_document_file_names(chunks, db)
    filtered = [
        chunk
        for chunk in chunks
        if _chunk_matches_filters(
            chunk=chunk,
            provider=provider,
            document_id=document_id,
            user_id=user_id,
            file_name=file_name,
            search=search,
            staging=staging,
        )
    ]
    filtered.sort(
        key=lambda item: (
            str(item.get("provider") or ""),
            str(item.get("index_name") or ""),
            str(item.get("id") or ""),
        ),
        reverse=False,
    )
    total = len(filtered)
    paged = filtered[offset : offset + limit]
    return paged, total, providers


@router.get("/chunks", response_model=ResponseModel)
def list_vector_store_chunks(
    provider: str | None = Query(None),
    document_id: str | None = Query(None),
    user_id: str | None = Query(None),
    file_name: str | None = Query(None),
    search: str | None = Query(None),
    staging: bool | None = Query(None),
    limit: int = Query(20, ge=1, le=100),
    offset: int = Query(0, ge=0),
    db: Session = Depends(get_db),
    admin=Depends(require_admin),
):
    logger.info(
        "vector_chunks.list admin_id=%s provider=%s document_id=%s user_id=%s file_name=%s search=%s staging=%s limit=%s offset=%s",
        admin.id,
        provider,
        document_id,
        user_id,
        file_name,
        search,
        staging,
        limit,
        offset,
    )
    try:
        data, total, providers = _build_vector_chunks(
            db=db,
            provider=(provider or "").strip().lower() or None,
            document_id=(document_id or "").strip() or None,
            user_id=(user_id or "").strip() or None,
            file_name=(file_name or "").strip() or None,
            search=(search or "").strip() or None,
            staging=staging,
            limit=limit,
            offset=offset,
        )
    except AppException:
        raise
    except Exception as exc:
        logger.exception("vector_chunks.list error admin_id=%s", admin.id)
        raise AppException(
            "Failed to load vector chunks",
            500,
            "vector_chunks_load_failed",
        ) from exc
    # R12: stable pagination envelope shared across list endpoints.
    meta = {
        "total": total,
        "limit": limit,
        "offset": offset,
        "has_more": (offset + len(data)) < total,
        "providers": providers,
    }
    logger.info(
        "vector_chunks.list.loaded admin_id=%s count=%s total=%s providers=%s",
        admin.id,
        len(data),
        total,
        len(providers),
    )
    return success_response(data, "Vector chunks loaded", meta)
