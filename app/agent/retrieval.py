"""Manage the configuration of various retrievers.

This module provides functionality to create and manage retrievers for different
vector store backends, specifically Elasticsearch, Pinecone, and MongoDB.
"""

import json
import math
import os
import re
import logging
import asyncio
from collections import Counter
from contextlib import contextmanager
from typing import Generator

from langchain_core.documents import Document
from langchain_core.embeddings import Embeddings
from langchain_core.runnables import RunnableConfig
from langchain_core.vectorstores import VectorStoreRetriever
from sqlalchemy import text

from app.agent.configuration import Configuration, IndexConfiguration
from app.agent.constants import FALLBACK_INDEX
from app.core.config import get_settings
from app.core.database import SessionLocal
from app.ingest.embeddings import get_embeddings_model as get_db_embeddings_model
from app.models.parent_node import ParentNode
from app.models.document_version import DocumentVersion
from app.models.user import User
from app.repositories.vector_repository import DenseQueryRequest, VectorRepository, create_vector_repository
from app.services.retrieval_audit_service import RetrievalAuditService
from app.utils.metadata_hierarchy import apply_metadata_hierarchy

logger = logging.getLogger(__name__)

## Encoder constructors


def make_text_encoder(model: str) -> Embeddings:
    """Connect to the configured text encoder."""
    provider, model = model.split("/", maxsplit=1)
    match provider:
        case "openai":
            from langchain_openai import OpenAIEmbeddings

            return OpenAIEmbeddings(model=model)
        case "cohere":
            from langchain_cohere import CohereEmbeddings

            return CohereEmbeddings(model=model)  # type: ignore
        case _:
            raise ValueError(f"Unsupported embedding provider: {provider}")


## Retriever constructors


def _resolve_configuration(config: RunnableConfig) -> IndexConfiguration:
    configuration = IndexConfiguration.from_runnable_config(config)
    configurable = (config or {}).get("configurable") or {}
    provider_override = configurable.get("retriever_provider")
    if not provider_override:
        settings = get_settings()
        provider_override = (
            os.getenv("VECTOR_STORE_PROVIDER")
            or os.getenv("VECTOR_STORE_TYPE")
            or settings.VECTOR_STORE_PROVIDER
        )
    if provider_override:
        configuration.retriever_provider = provider_override.lower()
    return configuration


def _load_embeddings_model() -> Embeddings:
    with SessionLocal() as db:
        return get_db_embeddings_model(db)


def _tokenize(text: str) -> list[str]:
    return re.findall(r"[a-z0-9_]+", text.lower())


def _extract_citation_references(text: str) -> set[str]:
    """Extract bracketed numeric citation references from text."""
    normalized = str(text or "").strip()
    if not normalized:
        return []
    # Match bracketed numeric references
    raw_refs = re.findall(r"\[[\d]+(?:[-–,][\d]+)?\]", normalized)
    results = []
    for ref in raw_refs:
        ref_clean = ref.strip("[] ")
        if ref_clean and len(ref_clean) >= 1:
            results.append(ref_clean)
    return results[:10]  # Limit to 10 citations


import time
from functools import wraps


def _with_retries(max_attempts: int = 3, base_delay: float = 0.1):
    def decorator(func):
        @wraps(func)
        def wrapper(*args, **kwargs):
            last_exception = None
            for attempt in range(max_attempts):
                try:
                    return func(*args, **kwargs)
                except Exception as exc:
                    last_exception = exc
                    if attempt < max_attempts - 1:
                        delay = base_delay * (2 ** attempt)
                        time.sleep(delay)
                    else:
                        break
            raise last_exception
        return wrapper
    return decorator


def _try_parse_json_value(value):
    text = value.strip()
    if not text:
        return None
    if not (
        (text.startswith("{") and text.endswith("}"))
        or (text.startswith("[") and text.endswith("]"))
    ):
        return None
    try:
        return json.loads(text)
    except Exception:
        return None


def _normalize_document_metadata(doc: Document) -> dict:
    metadata = doc.metadata if isinstance(doc.metadata, dict) else {}
    nested_metadata = metadata.get("metadata")
    if isinstance(nested_metadata, str):
        parsed_nested = _try_parse_json_value(nested_metadata)
        if isinstance(parsed_nested, dict):
            nested_metadata = parsed_nested
    if isinstance(nested_metadata, dict):
        merged = dict(nested_metadata)
        for key, value in metadata.items():
            if key == "metadata":
                continue
            merged[key] = value
        metadata = merged
    else:
        metadata = dict(metadata)

    acl_tags = metadata.get("acl_tags")
    if isinstance(acl_tags, str):
        parsed_acl = _try_parse_json_value(acl_tags)
        if isinstance(parsed_acl, list):
            metadata["acl_tags"] = parsed_acl

    if not metadata.get("document_id") and metadata.get("hierarchy_document_id"):
        metadata["document_id"] = metadata.get("hierarchy_document_id")
    if not metadata.get("document_version_id") and metadata.get("hierarchy_document_version_id"):
        metadata["document_version_id"] = metadata.get("hierarchy_document_version_id")
    if not metadata.get("parent_id") and metadata.get("hierarchy_parent_id"):
        metadata["parent_id"] = metadata.get("hierarchy_parent_id")
    if not metadata.get("child_id") and metadata.get("hierarchy_child_id"):
        metadata["child_id"] = metadata.get("hierarchy_child_id")

    if not metadata.get("section"):
        section_value = metadata.get("section_path") or metadata.get("hierarchy_section_path")
        if section_value:
            metadata["section"] = section_value
    if not metadata.get("section_path") and metadata.get("section"):
        metadata["section_path"] = metadata.get("section")

    normalized = apply_metadata_hierarchy(metadata)
    doc.metadata = normalized
    return normalized


class QueryRuntimeContext:
    def __init__(
        self,
        tenant_id: str,
        user_id: str,
        is_admin: bool,
        allowed_acl_tags: set[str],
        allowed_document_ids: set[str],
        allowed_version_ids: set[str],
        strict_acl: bool,
        retrieval_mode: str,
        selected_document_ids: list[str],
        bm25_top_k: int = 16,
        prefer_promoted_only: bool = True,
    ):
        self.tenant_id = tenant_id
        self.user_id = user_id
        self.is_admin = is_admin
        self.allowed_acl_tags = allowed_acl_tags
        self.allowed_document_ids = allowed_document_ids
        self.allowed_version_ids = allowed_version_ids
        self.strict_acl = strict_acl
        self.retrieval_mode = retrieval_mode
        self.selected_document_ids = selected_document_ids
        self.bm25_top_k = max(4, min(bm25_top_k, 32))
        self.prefer_promoted_only = bool(prefer_promoted_only)


def _build_runtime_context(configuration: IndexConfiguration, retrieval_mode: str) -> QueryRuntimeContext:
    tenant_id = str(configuration.user_id or "").strip()
    selected_ids = [str(v).strip() for v in (configuration.selected_document_ids or []) if str(v).strip()]
    strict_acl = bool(get_settings().ENTERPRISE_MULTI_TENANT_STRICT)

    bm25_top_k = int(configuration.search_kwargs.get("bm25_k", configuration.search_kwargs.get("k", 16)) if configuration.search_kwargs else 16)
    if not tenant_id:
        return QueryRuntimeContext(
            tenant_id="", user_id="", is_admin=False, allowed_acl_tags=set(),
            allowed_document_ids=set(), allowed_version_ids=set(),
            strict_acl=strict_acl, retrieval_mode=retrieval_mode,
            selected_document_ids=selected_ids,
            bm25_top_k=bm25_top_k,
            prefer_promoted_only=True,
        )

    @_with_retries(max_attempts=3, base_delay=0.2)
    def _build_runtime_context_with_retry():
        with SessionLocal() as db:
            user_row = db.query(User).filter(User.id == tenant_id).first()
            is_admin = user_row and str(getattr(user_row, "role", "")).lower() == "admin"

            allowed_tags = set()
            if not is_admin:
                service = RetrievalAuditService(db)
                allowed_tags = service.resolve_acl_tags(tenant_id=tenant_id, user_id=tenant_id)

            rows = _eligible_version_rows(db, tenant_id)
            allowed_doc_ids: set[str] = set()
            allowed_version_ids: set[str] = set()
            for row in rows:
                if retrieval_mode == "dense_only" and not bool(row.dense_asset_ready):
                    continue
                if retrieval_mode == "sparse_only" and not bool(row.sparse_asset_ready):
                    continue
                if retrieval_mode == "hybrid" and not (bool(row.dense_asset_ready) or bool(row.sparse_asset_ready)):
                    continue
                allowed_doc_ids.add(str(row.document_id))
                allowed_version_ids.add(str(row.id))
            prefer_promoted_only = bool(rows) and all(
                str(getattr(row, "lifecycle_stage", "") or "").lower() == "promoted"
                and str(getattr(row, "promotion_status", "") or "").lower() == "promoted"
                for row in rows
            )

            return QueryRuntimeContext(
                tenant_id=tenant_id,
                user_id=tenant_id,
                is_admin=is_admin,
                allowed_acl_tags=allowed_tags,
                allowed_document_ids=allowed_doc_ids,
                allowed_version_ids=allowed_version_ids,
                strict_acl=strict_acl,
                retrieval_mode=retrieval_mode,
                selected_document_ids=selected_ids,
                bm25_top_k=bm25_top_k,
                prefer_promoted_only=prefer_promoted_only,
            )

    return _build_runtime_context_with_retry()


class PgFtsKeywordRetriever:
    def __init__(self, runtime_context: QueryRuntimeContext, top_k: int = 12):
        self.runtime_context = runtime_context
        self.tenant_id = runtime_context.tenant_id
        self.top_k = max(1, int(top_k))
        self.logger = logging.getLogger(__name__)

    def _search(self, query: str) -> list[Document]:
        if not self.runtime_context.allowed_document_ids and not self.runtime_context.allowed_version_ids:
            return []
        tokens = []
        max_tokens = self.runtime_context.bm25_top_k
        for token in _tokenize(query):
            if len(token) < 2 and not token.isdigit():
                continue
            if len(token) < 2 and token.isdigit():
                tokens.append(token)
                continue
            if token in tokens:
                continue
            tokens.append(token)
            if len(tokens) >= max_tokens:
                break

        # If query asks for an explicit section (e.g., "conclusion of ..."),
        # prioritize those section tokens in lexical matching.
        section_targets = _query_section_targets(query)
        priority_tokens: set[str] = set()
        for target in section_targets:
            for token in _tokenize(target):
                if len(token) >= 3:
                    priority_tokens.add(token)
                    if token not in tokens:
                        tokens.insert(0, token)

        # Extract citation references and include them as search tokens
        citation_refs = _extract_citation_references(query)
        for ref in citation_refs:
            if ref not in tokens:
                tokens.insert(0, ref)  # Prioritize citation numbers

        if not tokens:
            return []
        score_terms = []
        # Strip tsquery operator characters (&|!) so websearch_to_tsquery treats
        # the query as plain natural language — prevents "language & interest" from
        # being parsed as a strict AND that kills ts_rank_cd scoring.
        safe_query_text = re.sub(r'\s*[&|!]\s*', ' ', str(query or "")).strip()
        params: dict[str, object] = {
            "tenant_id": self.tenant_id,
            "top_k": self.top_k,
            "query_text": safe_query_text,
        }

        # Restrict scan to eligible document_version_ids. This lets PostgreSQL use
        # ix_child_nodes_document_version_id (B-tree) to skip unrelated partitions
        # before evaluating the expensive FTS conditions.
        version_filter_clause = ""
        allowed_vids = list(self.runtime_context.allowed_version_ids)
        if allowed_vids and len(allowed_vids) <= 500:
            vid_placeholders = ", ".join(f":vid_{i}" for i in range(len(allowed_vids)))
            version_filter_clause = f"AND c.document_version_id IN ({vid_placeholders})"
            for i, vid in enumerate(allowed_vids):
                params[f"vid_{i}"] = str(vid)

        # User-driven document selection from the chat UI ("Select files" picker).
        # When the user picks specific documents we MUST scope the BM25 scan to
        # only those documents — otherwise BM25 happily returns chunks from
        # every document in the tenant and the picker silently does nothing.
        # We push it into the SQL (rather than relying on a post-filter) so the
        # planner can use ix_child_nodes_document_id and we don't waste BM25
        # ranking budget on chunks the user explicitly excluded.
        selection_filter_clause = ""
        selected_ids = [
            str(v).strip()
            for v in (self.runtime_context.selected_document_ids or [])
            if str(v).strip()
        ]
        if selected_ids:
            sel_placeholders = ", ".join(f":sel_{i}" for i in range(len(selected_ids)))
            selection_filter_clause = f"AND c.document_id IN ({sel_placeholders})"
            for i, did in enumerate(selected_ids):
                params[f"sel_{i}"] = str(did)

        # Build OR tsquery for the WHERE clause. websearch_to_tsquery('simple', q)
        # ANDs every word — combined with the 'simple' config (no stopwords) even
        # "what" and "is" become required terms, so any natural-language query
        # returns zero rows. Use an OR of informative tokens for recall; the
        # ts_rank_cd in the SELECT still rewards rows that match more terms.
        _STOPWORDS = {
            "the", "and", "for", "with", "that", "this", "from", "what", "who",
            "how", "why", "when", "where", "which", "are", "was", "were", "has",
            "have", "had", "but", "not", "you", "your", "our", "can", "will",
            "would", "should", "could", "any", "all", "some", "into", "about",
            "over", "under", "than", "then", "also", "just", "only", "very",
        }
        or_tokens: list[str] = []
        seen_or: set[str] = set()
        for token in tokens:
            if len(token) < 3 and not token.isdigit():
                continue
            if token in _STOPWORDS:
                continue
            if token in seen_or:
                continue
            seen_or.add(token)
            or_tokens.append(token)
            if len(or_tokens) >= 16:
                break
        if not or_tokens:
            # Fallback: accept any non-empty token so we still issue a valid tsquery.
            or_tokens = [t for t in tokens if t][:4]
        if or_tokens:
            params["or_query_text"] = " | ".join(or_tokens)
            # Two-config WHERE so we get both exact and stemmed recall:
            #   - 'simple' preserves the token as written (no stemming).
            #   - 'english' applies Porter stemming so query "language" hits
            #     chunks containing "languages" (and vice-versa).
            #
            # IMPORTANT: the tsvector expression in each branch must EXACTLY
            # match a GIN index definition, otherwise PostgreSQL falls back to
            # a sequential scan — at 35k+ rows with ts_rank_cd in the SELECT
            # this blows through the 8s retrieval timeout. We keep each branch
            # to `keyword_text || ' ' || title` so they align with
            #   idx_child_nodes_fts_keyword_title (simple)   -- existing
            #   idx_child_nodes_fts_english_keyword_title    -- added in
            #                                                   20260422 migration
            #
            # `websearch_to_tsquery` in the english branch is chosen over
            # `to_tsquery` because it handles english stopwords gracefully
            # (raw to_tsquery('english', 'being | the') raises).
            #
            # We do NOT concat d.file_name into the tsvector: the ingest-time
            # _build_keyword_text already embeds file_name at the start of
            # every child's keyword_text, so filename-sensitive queries
            # already match via the simple branch.
            where_fts_clause = (
                "AND ("
                "   to_tsvector('simple', COALESCE(c.keyword_text, '') || ' ' || COALESCE(c.title, ''))"
                "   @@ to_tsquery('simple', :or_query_text)"
                "   OR to_tsvector('english', COALESCE(c.keyword_text, '') || ' ' || COALESCE(c.title, ''))"
                "   @@ websearch_to_tsquery('english', :query_text)"
                ")"
            )
        else:
            where_fts_clause = ""

        acl_filter_clause = ""
        if not self.runtime_context.is_admin:
            if self.runtime_context.strict_acl and not self.runtime_context.allowed_acl_tags:
                return []
            if self.runtime_context.allowed_acl_tags:
                acl_tags_list = list(self.runtime_context.allowed_acl_tags)
                # Use dedicated acl_tags TEXT[] column (alembic 20260512_add_acl_tags_column)
                # so the GIN index idx_child_nodes_acl_tags is used — O(log n) per query
                # instead of the former sequential JSONB scan (c.metadata_json->'acl_tags' ? tag).
                tag_placeholders = ", ".join(f":acl_tag_{i}" for i in range(len(acl_tags_list)))
                for i, tag in enumerate(acl_tags_list):
                    params[f"acl_tag_{i}"] = tag
                acl_filter_clause = f" AND (c.acl_tags && ARRAY[{tag_placeholders}]::text[]"
                if not self.runtime_context.strict_acl:
                    # Allow chunks with no tags (public / legacy rows not yet backfilled).
                    acl_filter_clause += " OR c.acl_tags = '{}'"
                acl_filter_clause += ")"
            elif self.runtime_context.strict_acl:
                return []
            # else: non-strict with no tags → no ACL filter (public access)
        
        lifecycle_filter_clause = ""
        if self.runtime_context.prefer_promoted_only:
            lifecycle_filter_clause = (
                " AND dv.is_active = true"
                " AND dv.lifecycle_stage = 'promoted'"
                " AND dv.promotion_status = 'promoted'"
            )
        else:
            lifecycle_filter_clause = (
                " AND dv.lifecycle_stage IN ('validated', 'promoted')"
                " AND dv.promotion_status IN ('validated', 'promoted')"
            )

        retrieval_mode_clause = ""
        if self.runtime_context.retrieval_mode == "dense_only":
            retrieval_mode_clause = " AND dv.dense_asset_ready = true"
        elif self.runtime_context.retrieval_mode == "sparse_only":
            retrieval_mode_clause = " AND dv.sparse_asset_ready = true"
        else:
            # Hybrid mode: we relax the strict asset checks and rely on dv.validation_passed
            # which is already checked in the fixed part of the WHERE clause.
            retrieval_mode_clause = ""


        # Per-token bonus operates on the same (keyword_text + title) tsvector the
        # GIN index covers — avoids re-tokenising parent columns for every row which
        # previously pushed the query past the 8s executor timeout. The bonus
        # fires if *either* the simple-config tsvector (exact) or the
        # english-config tsvector (stemmed) matches the token, so a query term
        # "language" also rewards chunks containing "languages"; otherwise the
        # simple-only match systematically under-scores plural/verb-form chunks
        # and lets unrelated exact-match chunks dominate the top-K.
        #
        # Filter stopwords here too — "what"/"is"/"the"/"of" would otherwise
        # cost 2 to_tsvector() calls per row and always evaluate false (the
        # english config treats them as stopwords, the simple match is
        # meaningless), adding seconds to the sort on large result sets.
        bonus_tokens = [
            t for t in tokens
            if t and t not in _STOPWORDS and (len(t) >= 3 or t.isdigit())
        ][:6]
        for index, token in enumerate(bonus_tokens):
            key = f"exact_term_{index}"
            params[key] = token
            token_weight = 2.0 if token in priority_tokens else 0.8
            score_terms.append(
                "(CASE WHEN"
                " to_tsvector('simple', COALESCE(c.keyword_text, '') || ' ' || COALESCE(c.title, ''))"
                f" @@ plainto_tsquery('simple', :{key})"
                " OR to_tsvector('english', COALESCE(c.keyword_text, '') || ' ' || COALESCE(c.title, ''))"
                f" @@ plainto_tsquery('english', :{key})"
                f" THEN {token_weight} ELSE 0 END)"
            )
        for index, token in enumerate(tokens[:4]):
            if not re.search(r"[\d:/_.\-]", token):
                continue
            key = f"identifier_like_{index}"
            params[key] = f"%{token}%"
            score_terms.append(
                f"(CASE WHEN COALESCE(c.keyword_text, '') ILIKE :{key} OR COALESCE(c.title, '') ILIKE :{key} THEN 1.5 ELSE 0 END)"
            )
        if citation_refs:
            citation_token = str(citation_refs[0]).strip()
            if citation_token:
                params["citation_token"] = f"%[{citation_token}]%"
                score_terms.append(
                    "(CASE WHEN COALESCE(c.keyword_text, '') ILIKE :citation_token THEN 2.5 ELSE 0 END)"
                )
        for index, target in enumerate(list(section_targets)[:4]):
            key = f"section_target_{index}"
            params[key] = f"%{target}%"
            score_terms.append(
                f"(CASE WHEN COALESCE(p.section_path, '') ILIKE :{key} OR COALESCE(c.title, '') ILIKE :{key} THEN 1.2 ELSE 0 END)"
            )

        score_expr = " + ".join(score_terms) if score_terms else "0"
        # Per-document cap: BM25 rewards term density, which lets a single large
        # document (e.g. a 1355-chunk paper whose every chunk contains "Large
        # Language Models") flood the top-K with near-duplicate hits and crowd
        # out on-topic chunks from smaller documents. Capping the number of
        # chunks returned per document_version_id preserves diversity so the
        # downstream reranker can see candidates from every relevant document.
        per_doc_cap = max(1, int(getattr(self.runtime_context, "bm25_per_doc_cap", 5) or 5))
        params["per_doc_cap"] = per_doc_cap
        # Rescore pool size: the coarse stage ranks by ts_rank_cd only, the
        # rescore stage applies the expensive per-token CASE WHEN bonuses.
        # Keeping the pool generous (top_k * per_doc_cap * 3, floor 60) means
        # a chunk that barely ranks on the simple config but would win after
        # english-stemmed/exact-token bonuses still makes the pool. Beyond
        # that the probability of a rank flip is negligible and the per-row
        # cost of bonuses (2 to_tsvector() calls each) dominates everything.
        rescore_pool = max(60, int(self.top_k) * per_doc_cap * 3)
        params["rescore_pool"] = rescore_pool
        sql = text(
            f"""
            WITH matched AS (
                -- Bitmap-index scan via the two GIN indexes. One-row-per
                -- match, cheap scalar `base_score` via the single indexable
                -- ts_rank_cd. No per-token bonus evaluation yet.
                SELECT
                    c.id AS _cid,
                    c.parent_id,
                    c.document_version_id,
                    c.keyword_text,
                    c.body_text,
                    c.title,
                    c.metadata_json,
                    c.document_id,
                    ts_rank_cd(
                        to_tsvector('simple', COALESCE(c.keyword_text, '') || ' ' || COALESCE(c.title, '')),
                        to_tsquery('simple', :or_query_text)
                    ) AS base_score
                FROM child_nodes AS c
                JOIN document_versions AS dv ON dv.id = c.document_version_id
                WHERE c.tenant_id = :tenant_id
                  {version_filter_clause}
                  {selection_filter_clause}
                  AND dv.validation_passed = true
                  AND dv.soft_deleted = false
                  AND dv.legal_hold = false
                  AND dv.schema_compatibility != 'requires_migration'
                  {lifecycle_filter_clause}
                  {retrieval_mode_clause}
                  {acl_filter_clause}
                  {where_fts_clause}
            ),
            candidates AS (
                -- Shortlist for expensive bonus rescoring. We over-sample
                -- per document (per_doc_cap * 3) so diversification in the
                -- final stage has headroom: otherwise one large document
                -- (e.g. a 1355-chunk paper) would claim every slot in a
                -- flat TOP-N pool and squeeze other tenants' documents out
                -- of the results entirely. Total pool is capped at
                -- rescore_pool so worst-case bonus cost stays bounded.
                SELECT *
                FROM (
                    SELECT
                        m.*,
                        ROW_NUMBER() OVER (
                            PARTITION BY m.document_version_id
                            ORDER BY m.base_score DESC
                        ) AS _coarse_rank
                    FROM matched AS m
                ) AS ranked
                WHERE _coarse_rank <= (:per_doc_cap * 3)
                ORDER BY base_score DESC
                LIMIT :rescore_pool
            ),
            scored AS (
                -- Rescore only the shortlisted candidates with the full
                -- bonus expression. Parent join happens here so its Hash
                -- builds against a much smaller probe side than before.
                --
                -- Return body_text (the raw chunk body) as `document` so
                -- downstream rerank/generation see natural text instead of
                -- the BM25-optimized keyword_text blob (which prepends
                -- UUID filenames, category tags, etc and scores ~0 on
                -- cross-encoder rerankers). Fall back to keyword_text for
                -- rows that haven't been backfilled yet — see
                -- scripts/backfill_child_body_text.py and migration
                -- 20260424_add_body_text.
                SELECT
                    COALESCE(NULLIF(c.body_text, ''), c.keyword_text) AS document,
                    c.metadata_json AS cmetadata,
                    c.document_version_id AS _dv_id,
                    COALESCE(c.metadata_json->>'document_title', '') AS document_title,
                    c.document_id AS document_id,
                    (
                        c.base_score
                        + ({score_expr})
                    ) AS lexical_score
                FROM candidates AS c
                LEFT JOIN parent_nodes AS p
                  ON p.parent_id = c.parent_id
                 AND p.document_version_id = c.document_version_id
            ),
            diversified AS (
                SELECT *,
                       ROW_NUMBER() OVER (
                           PARTITION BY _dv_id
                           ORDER BY lexical_score DESC
                       ) AS per_doc_rank
                FROM scored
            )
            SELECT document, cmetadata, document_title, document_id, lexical_score
            FROM diversified
            WHERE per_doc_rank <= :per_doc_cap
            ORDER BY lexical_score DESC
            LIMIT :top_k
            """
        )
        with SessionLocal() as db:
            self.logger.debug("retrieval.bm25_search starting query='%s' params=%s", str(query), params)
            rows = db.execute(sql, params).mappings().all()
            self.logger.info("retrieval.bm25_search completed hit_count=%d query='%s'", len(rows), str(query))
            docs: list[Document] = []
            for row in rows:
                raw_metadata = row.get("cmetadata")
                if isinstance(raw_metadata, dict):
                    metadata = dict(raw_metadata)
                elif isinstance(raw_metadata, str):
                    parsed_metadata = _try_parse_json_value(raw_metadata)
                    metadata = parsed_metadata if isinstance(parsed_metadata, dict) else {}
                else:
                    metadata = {}
                if not metadata.get("retrieval_method"):
                    metadata["retrieval_method"] = "lexical"
                metadata["lexical_score"] = float(row.get("lexical_score") or 0.0)
                metadata["score_explanation"] = f"Lexical match (FTS + Keywords) with score {metadata['lexical_score']:.4f}"
                # Propagate the real document-level filename from the documents
                # table. Chunks only store a UUID storage name in metadata_json;
                # the reranker's enrichment helper needs the human filename to
                # score "document identity" queries (e.g. "amin sharif ...")
                # against chunks whose body text doesn't repeat the name.
                doc_title = row.get("document_title")
                if doc_title and not metadata.get("document_title"):
                    metadata["document_title"] = str(doc_title)
                doc_id = row.get("document_id")
                if doc_id and not metadata.get("document_id"):
                    metadata["document_id"] = str(doc_id)
                content = str(row.get("document") or "")
                docs.append(Document(page_content=content, metadata=metadata))
            return docs

    def invoke(self, query: str, config: RunnableConfig | None = None) -> list[Document]:
        return self._search(query)

    async def ainvoke(self, query: str, config: RunnableConfig | None = None) -> list[Document]:
        loop = asyncio.get_running_loop()
        return await loop.run_in_executor(None, lambda: self._search(query))


# Backward-compatible alias for existing call sites while using FTS implementation.
SqlKeywordRetriever = PgFtsKeywordRetriever


class PgvectorKeywordRetriever(PgFtsKeywordRetriever):
    def __init__(self, connection_string: str, collection_name: str, runtime_context: QueryRuntimeContext, top_k: int = 12):
        super().__init__(runtime_context=runtime_context, top_k=top_k)


class VectorRepositoryRetriever:
    def __init__(self, repository: VectorRepository, runtime_context: QueryRuntimeContext, top_k: int = 20):
        self.repository = repository
        self.runtime_context = runtime_context
        self.top_k = max(1, int(top_k))

    def _request_filters(self) -> dict:
        configuration = IndexConfiguration(
            user_id=self.runtime_context.user_id,
            selected_document_ids=list(self.runtime_context.selected_document_ids or []),
            search_kwargs={
                "k": int(self.top_k),
                "retrieval_mode": str(self.runtime_context.retrieval_mode or "hybrid"),
            },
            retriever_provider=self.repository.provider_name,
        )
        search_kwargs = _tenant_search_kwargs(configuration, self.runtime_context)
        filters = search_kwargs.get("filter")
        return filters if isinstance(filters, dict) else {}

    def invoke(self, query: str, config: RunnableConfig | None = None) -> list[Document]:
        result_rows = self.repository.query_dense(
            DenseQueryRequest(
                query_text=str(query or ""),
                top_k=int(self.top_k),
                filters=self._request_filters(),
            )
        )
        docs: list[Document] = []
        for row in result_rows:
            doc = row.document if isinstance(row.document, Document) else Document(page_content="", metadata={})
            metadata = dict(doc.metadata or {})
            if not metadata.get("retrieval_method"):
                metadata["retrieval_method"] = "dense"
            metadata["vector_score"] = float(getattr(row, "score", 0.0) or 0.0)
            metadata["score_explanation"] = f"Dense vector similarity with score {metadata['vector_score']:.4f}"
            doc.metadata = metadata
            docs.append(doc)
        return docs

    async def ainvoke(self, query: str, config: RunnableConfig | None = None) -> list[Document]:
        loop = asyncio.get_running_loop()
        return await loop.run_in_executor(None, lambda: self.invoke(query, config))


def _section_text(doc: Document) -> str:
    metadata = doc.metadata if isinstance(doc.metadata, dict) else {}
    value = (
        metadata.get("section_normalized")
        or metadata.get("section")
        or metadata.get("section_path")
        or metadata.get("hierarchy_section_path")
    )
    return _normalize_section_label(value)


def _section_overlap_score(query: str, doc: Document) -> float:
    section = _section_text(doc)
    section_targets = _query_section_targets(query)
    explicit_section_intent = bool(_extract_query_section_phrases(query))
    metadata_score = _section_target_match_score(section, section_targets) if section else 0.0
    content_score = _content_section_match_score(str(doc.page_content or ""), section_targets)
    combined_target_score = max(metadata_score, content_score)
    if section_targets:
        if combined_target_score > 0:
            # Strongly favor explicit section hits (e.g., "conclusion")
            return min(1.25, combined_target_score)
        if explicit_section_intent:
            # For explicit section queries, penalize non-matching sections so
            # "abstract/introduction" does not outrank "conclusion".
            return -0.35
    if not section:
        return 0.0
    query_tokens = set(_tokenize(query))
    if not query_tokens:
        return 0.0
    section_tokens = set(_tokenize(section))
    if not section_tokens:
        return 0.0
    overlap = len(query_tokens.intersection(section_tokens))
    # Jaccard similarity — balanced, not biased toward short queries
    union = len(query_tokens.union(section_tokens))
    return overlap / union if union > 0 else 0.0


def _citation_overlap_score(query: str, doc: Document) -> float:
    citation_refs = _extract_citation_references(query)
    if not citation_refs:
        return 0.0
    text = str(doc.page_content or "")
    if not text:
        return 0.0
    score = 0.0
    for ref in citation_refs:
        heading_like = re.search(rf"(?im)^\s*\[{re.escape(ref)}\]\s+", text)
        if heading_like:
            score += 2.0
            continue
        exact_hits = re.findall(rf"\[{re.escape(ref)}\]", text)
        if exact_hits:
            score += 1.5 + min(0.5, 0.1 * len(exact_hits))
            continue
        if re.search(rf"\b{re.escape(ref)}\b", text):
            score += 0.2
    return min(2.0, score)


def _document_key(doc: Document) -> str:
    content = (doc.page_content or "").strip()
    metadata = doc.metadata or {}
    source = str(metadata.get("source") or "")
    title = str(metadata.get("title") or "")
    user_id = str(metadata.get("user_id") or "")
    return f"{content[:1000]}|{source}|{title}|{user_id}"


def _child_parent_key(doc: Document) -> tuple[str, str]:
    metadata = doc.metadata if isinstance(doc.metadata, dict) else {}
    parent_id = str(metadata.get("parent_id") or metadata.get("hierarchy_parent_id") or "").strip()
    child_id = str(metadata.get("child_id") or metadata.get("hierarchy_child_id") or metadata.get("chunk_id") or "").strip()
    return parent_id, child_id


def _parent_section_title(metadata: dict) -> str:
    section = str(metadata.get("section") or "").strip()
    title = str(metadata.get("title") or "").strip()
    return section or title or "main"


_SECTION_QUERY_STOPWORDS = {
    "what",
    "is",
    "the",
    "of",
    "from",
    "in",
    "for",
    "to",
    "about",
    "please",
    "show",
    "give",
    "find",
    "explain",
    "summarize",
    "tell",
    "me",
    "a",
    "an",
    "on",
    "file",
    "pdf",
    "document",
    "documents",
    "doc",
    "docs",
}


def _normalize_section_label(value: str | None) -> str:
    raw = str(value or "").strip().lower()
    if not raw:
        return ""
    raw = re.sub(r"^\d+(\.\d+)*\s*", "", raw)
    raw = re.sub(r"[^a-z0-9\s]+", " ", raw)
    tokens = raw.split()
    if not tokens:
        return ""
    merged_tokens: list[str] = []
    i = 0
    # Merge runs of short alphabetic tokens so "ll ms" matches "llms".
    while i < len(tokens):
        current = tokens[i]
        if current.isalpha() and len(current) <= 2:
            j = i
            run: list[str] = []
            while j < len(tokens) and tokens[j].isalpha() and len(tokens[j]) <= 2:
                run.append(tokens[j])
                j += 1
            if len(run) >= 2:
                merged_tokens.append("".join(run))
            else:
                merged_tokens.extend(run)
            i = j
            continue
        merged_tokens.append(current)
        i += 1
    return " ".join(merged_tokens)[:120]


def _extract_query_section_phrases(query: str) -> set[str]:
    normalized_query = str(query or "").strip().lower()
    if not normalized_query:
        return set()
    patterns = (
        r"\b(?:what is|show|give|find|summarize|explain)\s+(?:the\s+)?(.{1,80}?)\s+(?:of|from|in)\b",
        r"\b(?:section|chapter|header|part)\s+(.{1,80}?)(?:\s+of|\s+from|\s+in|$)",
        r"\b(?:give|show|find|summarize|explain)\s+(?:me\s+)?(?:the\s+)?(.{1,80})$",
    )
    candidates: set[str] = set()
    for pattern in patterns:
        for match in re.findall(pattern, normalized_query):
            phrase = str(match or "").strip()
            if not phrase:
                continue
            phrase_tokens = [
                token
                for token in _tokenize(phrase)
                if token not in _SECTION_QUERY_STOPWORDS and len(token) >= 3
            ]
            if phrase_tokens:
                candidates.add(" ".join(phrase_tokens))
    # Imperative short query fallback: "give me llms scaling laws"
    if not candidates:
        tokenized = [t for t in _tokenize(normalized_query) if t not in _SECTION_QUERY_STOPWORDS]
        if 2 <= len(tokenized) <= 8:
            candidates.add(" ".join(tokenized))
    return candidates


def _fuzzy_token_match(t1: str, t2: str) -> bool:
    """True when two tokens are likely the same word stem.

    Considers tokens equivalent when one is a prefix of the other AND the
    shared prefix is at least 3 characters. This handles plural/singular
    ("project"/"projects"), past-tense ("feature"/"featured"), and -ing
    forms ("manage"/"managing") without pulling in a full stemmer.
    Conservative on short tokens so 3-letter words don't spuriously
    match ("art"/"article"); the >=3-char prefix gate keeps it tight.
    """
    if not t1 or not t2:
        return False
    if t1 == t2:
        return True
    shorter, longer = (t1, t2) if len(t1) <= len(t2) else (t2, t1)
    if len(shorter) < 3:
        return False
    # Cap the suffix slack — "project"/"projects" differs by 1 char,
    # "feature"/"featured" by 1, "manage"/"managing" by 3. Allowing too
    # much slack lets unrelated words match (e.g. "react"/"reactor").
    if len(longer) - len(shorter) > 4:
        return False
    return longer.startswith(shorter)


def _fuzzy_intersection_size(tokens_a: set[str], tokens_b: set[str]) -> int:
    """Count tokens in `tokens_a` that fuzzily match SOMETHING in `tokens_b`.

    Each token in `tokens_b` is consumed at most once so a single section
    token can't double-count against multiple query tokens.
    """
    used: set[str] = set()
    count = 0
    for ta in tokens_a:
        for tb in tokens_b:
            if tb in used:
                continue
            if _fuzzy_token_match(ta, tb):
                used.add(tb)
                count += 1
                break
    return count


def _section_target_match_score(section_text: str, section_targets: set[str]) -> float:
    normalized_section = _normalize_section_label(section_text)
    if not normalized_section or not section_targets:
        return 0.0
    section_tokens = set(_tokenize(normalized_section))
    compact_section = "".join(section_tokens)
    if not section_tokens:
        return 0.0
    best_score = 0.0
    for target in section_targets:
        normalized_target = _normalize_section_label(target)
        if not normalized_target:
            continue
        compact_target = "".join(_tokenize(normalized_target))
        if compact_target and (
            compact_target == compact_section
            or compact_target in compact_section
            or compact_section in compact_target
        ):
            best_score = max(best_score, 1.2)
            continue
        if normalized_target in normalized_section:
            target_tokens = _tokenize(normalized_target)
            best_score = max(best_score, 1.0 + (0.1 * float(len(target_tokens))))
            continue
        target_tokens = set(_tokenize(normalized_target))
        if not target_tokens:
            continue
        # Fuzzy (prefix-aware) intersection so plural/singular and
        # tense variants count as matches: a query for "feature project"
        # should still hit a section called "Featured Projects" even
        # though the literal tokens differ. Falls through to the same
        # Jaccard formula on the fuzzy-overlap count.
        fuzzy_overlap = _fuzzy_intersection_size(target_tokens, section_tokens)
        if fuzzy_overlap == 0:
            continue
        union = len(target_tokens) + len(section_tokens) - fuzzy_overlap
        similarity = float(fuzzy_overlap) / float(union or 1)
        best_score = max(best_score, similarity)
    return best_score


def _is_toc_like_content(raw_text: str) -> bool:
    text = str(raw_text or "")
    if not text.strip():
        return False
    # TOC-like chunks tend to have many short numbered headings in one block.
    heading_like_lines = re.findall(r"(?im)^\s*\d+(?:\.\d+)*\s*[.)-]?\s+[A-Za-z][^\n]{0,80}$", text)
    return len(heading_like_lines) >= 3


def _content_section_match_score(raw_text: str, section_targets: set[str]) -> float:
    text = str(raw_text or "")
    if not text.strip() or not section_targets:
        return 0.0
    lowered = text.lower()
    toc_like = _is_toc_like_content(text)
    best_score = 0.0
    for target in section_targets:
        normalized_target = _normalize_section_label(target)
        if not normalized_target:
            continue
        heading_pattern = re.compile(
            rf"(?im)^\s*(?:\d+(?:\.\d+)*)?\s*[.)-]?\s*{re.escape(normalized_target)}\b"
        )
        heading_match = bool(heading_pattern.search(lowered))
        if heading_match:
            # Strongly trust heading matches, but avoid over-promoting table-of-contents blocks.
            best_score = max(best_score, 1.1 if not toc_like else 0.45)
            continue
        if normalized_target in lowered:
            # Mention-only match: weak evidence for section retrieval.
            best_score = max(best_score, 0.15 if not toc_like else 0.05)
    return best_score


def _resolve_target_sections_from_catalog(
    section_targets: set[str],
    section_catalog: set[str],
) -> set[str]:
    if not section_targets or not section_catalog:
        return set()
    matched: set[str] = set()
    for section_value in section_catalog:
        if _section_target_match_score(section_value, section_targets) >= 0.35:
            matched.add(section_value)
    if matched:
        return matched
    best_section = ""
    best_score = 0.0
    for section_value in section_catalog:
        score = _section_target_match_score(section_value, section_targets)
        if score > best_score:
            best_score = score
            best_section = section_value
    if best_section and best_score > 0.0:
        return {best_section}
    return set()


def _query_section_targets(query: str) -> set[str]:
    normalized_query = str(query or "").strip().lower()
    if not normalized_query:
        return set()
    phrase_targets = {
        _normalize_section_label(item)
        for item in _extract_query_section_phrases(normalized_query)
        if _normalize_section_label(item)
    }
    if phrase_targets:
        return phrase_targets
    token_targets = [
        token
        for token in _tokenize(normalized_query)
        if token not in _SECTION_QUERY_STOPWORDS and len(token) >= 4
    ]
    return {
        _normalize_section_label(token)
        for token in token_targets[:6]
        if _normalize_section_label(token)
    }


def _selected_document_ids(config: RunnableConfig) -> set[str]:
    configuration = _resolve_configuration(config)
    return {str(item).strip() for item in configuration.selected_document_ids if str(item).strip()}


def _resolve_retrieval_mode(config: RunnableConfig) -> str:
    configuration = _resolve_configuration(config)
    settings = get_settings()
    raw_mode = str(configuration.search_kwargs.get("retrieval_mode", "auto")).strip().lower()
    if raw_mode in {"dense_only", "sparse_only", "hybrid"}:
        return raw_mode
    optimizer_enabled = bool(getattr(settings, "ENTERPRISE_ENABLE_QUERY_OPTIMIZER", True))
    routing_enabled = bool(getattr(settings, "ENTERPRISE_QUERY_OPTIMIZER_ROUTING", True))
    if optimizer_enabled and routing_enabled:
        classification = _classify_query_intent(str(configuration.search_kwargs.get("query_text", "")))
        if classification == "keyword":
            return "sparse_only"
        if classification == "semantic":
            return "dense_only"
    return "hybrid"


def _classify_query_intent(query: str) -> str:
    normalized = str(query or "").strip().lower()
    if not normalized:
        return "mixed"

    tokens = _tokenize(normalized)
    token_count = len(tokens)
    lexical_score = 0
    semantic_score = 0

    # Lexical cues: exact-surface intent, identifiers, structured tokens.
    if any(ch in normalized for ch in ('"', "'", "`")):
        lexical_score += 1
    if re.search(r"\d", normalized):
        lexical_score += 1
    if re.search(r"[@#:/\\._-]", normalized):
        lexical_score += 1
    if token_count and token_count <= 6:
        lexical_score += 1
    if _extract_query_section_phrases(normalized):
        lexical_score += 2 # Strong indicator of keyword/structural search

    # Semantic cues: explanatory/comparative natural-language style.
    if token_count >= 10:
        semantic_score += 1
    if normalized.endswith("?"):
        semantic_score += 1
    first_token = tokens[0] if tokens else ""
    if first_token in {"why", "how", "explain", "compare"}:
        semantic_score += 1

    # Single-word queries (like "conclusion" or "abstract") should heavily lean towards keyword or mixed.
    # Dense vectors are often bad at isolated structural nouns unless trained specifically for it.
    if token_count <= 2:
        return "mixed" # Let hybrid search do its job instead of forcing sparse-only or dense-only

    if lexical_score > semantic_score:
        return "mixed" # Always prefer mixed over pure keyword to avoid dropping semantic results
    if semantic_score > lexical_score:
        return "semantic"
    return "mixed"


def _eligible_version_rows(db, user_id: str) -> list[DocumentVersion]:
    promoted_rows = (
        db.query(DocumentVersion)
        .filter(
            DocumentVersion.tenant_id == user_id,
            DocumentVersion.is_active.is_(True),
            DocumentVersion.lifecycle_stage == "promoted",
            DocumentVersion.promotion_status == "promoted",
            DocumentVersion.validation_passed.is_(True),
            DocumentVersion.soft_deleted.is_(False),
            DocumentVersion.legal_hold.is_(False),
            DocumentVersion.schema_compatibility != "requires_migration",
        )
        .all()
    )
    if promoted_rows:
        return promoted_rows
    return (
        db.query(DocumentVersion)
        .filter(
            DocumentVersion.tenant_id == user_id,
            DocumentVersion.validation_passed.is_(True),
            DocumentVersion.soft_deleted.is_(False),
            DocumentVersion.legal_hold.is_(False),
            DocumentVersion.schema_compatibility != "requires_migration",
            DocumentVersion.lifecycle_stage.in_(["validated", "promoted"]),
            DocumentVersion.promotion_status.in_(["validated", "promoted"]),
        )
        .order_by(DocumentVersion.created_at.desc())
        .all()
    )


def _tenant_search_kwargs(configuration: IndexConfiguration, runtime_context: QueryRuntimeContext = None) -> dict:
    search_kwargs = dict(configuration.search_kwargs or {})
    tenant_id = str(configuration.user_id or "").strip()
    if not tenant_id:
        return search_kwargs
        
    if runtime_context is None:
        retrieval_mode = str(search_kwargs.get("retrieval_mode") or "hybrid").strip().lower()
        if retrieval_mode not in {"dense_only", "sparse_only", "hybrid"}:
            retrieval_mode = "hybrid"
        runtime_context = _build_runtime_context(configuration, retrieval_mode)
        
    selected_ids = runtime_context.selected_document_ids
    existing_filter = search_kwargs.get("filter")
    # Using JSONB filter syntax for pgvector with JSONB metadata
    tenant_filter = {"tenant_id": {"$in": [tenant_id]}, "user_id": {"$in": [tenant_id]}}

    # Lifecycle/promotion/validation fields are NOT written into pgvector
    # cmetadata at ingest time — they live only in the SQL document_versions
    # table. Adding a metadata filter on them here would drop every row.
    # Lifecycle enforcement for dense retrieval is indirect: the SQL-side
    # eligible_version_policy() queries document_versions and produces
    # allowed_document_ids, which we apply below as a document_id whitelist.
    # As long as that upstream computation is correct (see hybrid-mode fix
    # at line ~1135), dense retrieval inherits the same lifecycle gates.

    if runtime_context.retrieval_mode == "dense_only":
        tenant_filter["dense_asset_ready"] = {"$in": [True, "true", "True"]}
    elif runtime_context.retrieval_mode == "sparse_only":
        tenant_filter["sparse_asset_ready"] = {"$in": [True, "true", "True"]}

    if selected_ids:
        allowed_doc_ids = runtime_context.allowed_document_ids
        filtered_selected = [value for value in selected_ids if value in allowed_doc_ids]
        tenant_filter["document_id"] = {"$in": filtered_selected or selected_ids}
    elif runtime_context.allowed_document_ids:
        # Crucial for multi-tenant isolation: only look at documents the user is allowed to see this context run
        tenant_filter["document_id"] = {"$in": list(runtime_context.allowed_document_ids)}

    # Pin document_version_id too. Without this, retired/staging versions
    # of the same document leak through the dense path: V1 (retired) and
    # V2 (promoted) share document_id, and the JSONB filter on document_id
    # alone doesn't distinguish them. BM25 already filters by version_id
    # in its SQL; this closes the same loop on the dense side. The
    # promoted-only set lives in runtime_context.allowed_version_ids.
    if runtime_context.allowed_version_ids:
        tenant_filter["document_version_id"] = {
            "$in": list(runtime_context.allowed_version_ids)
        }

    # ACL Pushdown for vector stores
    if not runtime_context.is_admin:
        if runtime_context.strict_acl and not runtime_context.allowed_acl_tags:
            # User has strict ACL but no tags, they can't access any ACL-protected chunks
            pass
        elif runtime_context.allowed_acl_tags:
            if "acl_tags" in tenant_filter:
               pass
            else:
               tenant_filter["acl_tags"] = {"$in": list(runtime_context.allowed_acl_tags)}
                
    if isinstance(existing_filter, dict) and existing_filter:
        search_kwargs["filter"] = {"$and": [existing_filter, tenant_filter]}
    else:
        search_kwargs["filter"] = tenant_filter
        
    return search_kwargs


def eligible_version_policy(config: RunnableConfig) -> tuple[set[str], set[str]]:
    configuration = _resolve_configuration(config)
    user_id = str(configuration.user_id or "").strip()
    if not user_id:
        return set(), set()
    mode = _resolve_retrieval_mode(config)
    # M9: project to plain tuples while the session is still open. The ORM
    # rows would otherwise become detached when the `with`-block exits, and
    # any later attribute access (e.g. `row.dense_asset_ready`) would raise
    # `DetachedInstanceError`. Scalar columns happen to be loaded today, but
    # adding a relationship or a `selectinload` would break this silently.
    with SessionLocal() as db:
        rows = [
            (
                str(row.document_id),
                str(row.id),
                bool(row.dense_asset_ready),
                bool(row.sparse_asset_ready),
            )
            for row in _eligible_version_rows(db, user_id)
        ]
    allowed_doc_ids: set[str] = set()
    allowed_version_ids: set[str] = set()
    for document_id, version_id, dense_ready, sparse_ready in rows:
        if mode == "dense_only" and not dense_ready:
            continue
        if mode == "sparse_only" and not sparse_ready:
            continue
        # Hybrid must accept a version if EITHER asset is ready — the hybrid
        # retriever falls back to whichever side is available. Requiring both
        # silently drops documents that finished one indexing path but not the
        # other, which looks to the user like the document was never uploaded.
        if mode == "hybrid" and not (dense_ready or sparse_ready):
            continue
        allowed_doc_ids.add(document_id)
        allowed_version_ids.add(version_id)
    return allowed_doc_ids, allowed_version_ids


def should_apply_post_retrieval_filters(config: RunnableConfig) -> bool:
    settings = get_settings()
    if bool(getattr(settings, "ENTERPRISE_RETRIEVAL_POLICY_POST_FILTER_GUARD", False)):
        return True
    provider = str(_resolve_configuration(config).retriever_provider or settings.VECTOR_STORE_PROVIDER or "pgvector").lower()
    # Known backends have native filter pushdown wired in this retrieval path.
    return provider not in {"pgvector", "qdrant", "weaviate", "pinecone", "chroma"}


def filter_documents_by_index_policy(
    docs: list[Document],
    config: RunnableConfig,
    runtime_context: QueryRuntimeContext = None
) -> list[Document]:
    if not docs:
        return docs
    if runtime_context is None:
        allowed_doc_ids, allowed_version_ids = eligible_version_policy(config)
    else:
        allowed_doc_ids = runtime_context.allowed_document_ids
        allowed_version_ids = runtime_context.allowed_version_ids
        
    if not allowed_doc_ids and not allowed_version_ids:
        return []
    filtered_docs: list[Document] = []
    for doc in docs:
        metadata = _normalize_document_metadata(doc)
        doc_id = str(metadata.get("document_id") or metadata.get("hierarchy_document_id") or metadata.get("file_id") or "").strip()
        version_id = str(metadata.get("document_version_id") or metadata.get("hierarchy_document_version_id") or "").strip()
        if version_id and version_id in allowed_version_ids:
            filtered_docs.append(doc)
            continue
        if doc_id and doc_id in allowed_doc_ids:
            filtered_docs.append(doc)
    return filtered_docs


def filter_documents_by_selection(
    docs: list[Document], config: RunnableConfig, runtime_context: QueryRuntimeContext = None
) -> list[Document]:
    if runtime_context is None:
        selected_ids = _selected_document_ids(config)
    else:
        selected_ids = runtime_context.selected_document_ids
        
    if not selected_ids or not docs:
        return docs
    filtered_docs: list[Document] = []
    for doc in docs:
        metadata = _normalize_document_metadata(doc)
        document_id = (
            metadata.get("document_id")
            or metadata.get("hierarchy_document_id")
            or metadata.get("file_id")
        )
        if document_id is None:
            continue
        if str(document_id).strip() in selected_ids:
            filtered_docs.append(doc)
    return filtered_docs


def normalize_documents_metadata_hierarchy(docs: list[Document]) -> list[Document]:
    if not docs:
        return docs
    for doc in docs:
        _normalize_document_metadata(doc)
    return docs


def filter_documents_by_acl(
    docs: list[Document],
    config: RunnableConfig,
) -> list[Document]:
    if not docs:
        return docs
    configuration = _resolve_configuration(config)
    user_id = str(configuration.user_id or "").strip()
    if not user_id:
        return docs
    strict_acl = bool(get_settings().ENTERPRISE_MULTI_TENANT_STRICT)
    with SessionLocal() as db:
        user_row = db.query(User).filter(User.id == user_id).first()
        if user_row and str(getattr(user_row, "role", "")).lower() == "admin":
            return docs
        service = RetrievalAuditService(db)
        allowed_tags = service.resolve_acl_tags(tenant_id=user_id, user_id=user_id)
    filtered: list[Document] = []
    for doc in docs:
        metadata = _normalize_document_metadata(doc)
        acl_tags = metadata.get("acl_tags")
        if isinstance(acl_tags, list):
            doc_tags = {str(item).strip() for item in acl_tags if str(item).strip()}
        elif isinstance(acl_tags, str):
            doc_tags = {part.strip() for part in acl_tags.split(",") if part.strip()}
        else:
            doc_tags = set()
        if strict_acl and not doc_tags:
            continue
        if not doc_tags or doc_tags.intersection(allowed_tags):
            filtered.append(doc)
    if docs and not filtered:
        logger.warning(
            "retrieval.acl.filtered_all_docs user_id=%s docs=%s",
            user_id,
            len(docs),
        )
    return filtered


def _bm25_scores(query: str, docs: list[Document]) -> list[float]:
    if not docs:
        return []
    query_tokens = _tokenize(query)
    if not query_tokens:
        return [0.0 for _ in docs]
    doc_tokens = [
        _tokenize(f"{_section_text(doc)} {doc.page_content or ''}".strip())
        for doc in docs
    ]
    doc_lengths = [len(tokens) for tokens in doc_tokens]
    avgdl = (sum(doc_lengths) / len(doc_lengths)) if doc_lengths else 0.0
    doc_freqs: dict[str, int] = {}
    for tokens in doc_tokens:
        for term in set(tokens):
            doc_freqs[term] = doc_freqs.get(term, 0) + 1
    total_docs = len(doc_tokens)
    idf: dict[str, float] = {}
    for term, freq in doc_freqs.items():
        idf[term] = math.log((total_docs - freq + 0.5) / (freq + 0.5) + 1)
    k1 = 1.5
    b = 0.75
    scores = []
    for tokens, length in zip(doc_tokens, doc_lengths):
        if length == 0:
            scores.append(0.0)
            continue
        tf = Counter(tokens)
        score = 0.0
        for term in query_tokens:
            term_idf = idf.get(term)
            if term_idf is None:
                continue
            term_tf = tf.get(term, 0)
            denom = term_tf + k1 * (1 - b + b * (length / (avgdl or 1.0)))
            score += term_idf * ((term_tf * (k1 + 1)) / (denom or 1.0))
        scores.append(score)
    return scores


def hybrid_rerank_documents(
    query: str, docs: list[Document], config: RunnableConfig
) -> list[Document]:
    configuration = _resolve_configuration(config)
    provider = configuration.retriever_provider
    supported = {
        "weaviate",
        "chroma",
        "pinecone",
        "qdrant",
        "pgvector",
        "elastic",
        "elastic-local",
    }
    if provider not in supported or not docs:
        return docs
    bm25_scores = _bm25_scores(query, docs)
    max_bm25 = max(bm25_scores) if bm25_scores else 0.0
    min_bm25 = min(bm25_scores) if bm25_scores else 0.0
    if max_bm25 != min_bm25:
        bm25_norm = [
            (score - min_bm25) / (max_bm25 - min_bm25)
            for score in bm25_scores
        ]
    else:
        bm25_norm = [1.0 if score > 0 else 0.0 for score in bm25_scores]
    total = len(docs)
    vector_scores = [((total - idx) / total) for idx in range(total)]
    bm25_weight = float(configuration.search_kwargs.get("bm25_weight", 0.5))
    bm25_weight = max(0.0, min(1.0, bm25_weight))
    section_weight = float(configuration.search_kwargs.get("section_weight", 0.2))
    section_weight = max(0.0, min(1.0, section_weight))
    citation_weight = float(configuration.search_kwargs.get("citation_weight", 0.45))
    citation_weight = max(0.0, min(2.0, citation_weight))
    vector_weight = 1.0 - bm25_weight
    section_scores = [_section_overlap_score(query, doc) for doc in docs]
    citation_scores = [_citation_overlap_score(query, doc) for doc in docs]
    ranked = list(
        zip(
            docs,
            [
                vector_weight * vector_scores[idx]
                + bm25_weight * bm25_norm[idx]
                + section_weight * section_scores[idx]
                + citation_weight * citation_scores[idx]
                for idx in range(total)
            ],
        )
    )
    ranked.sort(key=lambda item: item[1], reverse=True)
    return [doc for doc, _ in ranked]


def merge_hybrid_results(
    query: str,
    vector_docs: list[Document],
    bm25_docs: list[Document],
    config: RunnableConfig,
) -> list[Document]:
    configuration = _resolve_configuration(config)
    bm25_weight = float(configuration.search_kwargs.get("bm25_weight", 0.5))
    bm25_weight = max(0.0, min(1.0, bm25_weight))
    section_weight = float(configuration.search_kwargs.get("section_weight", 0.2))
    section_weight = max(0.0, min(1.0, section_weight))
    citation_weight = float(configuration.search_kwargs.get("citation_weight", 0.45))
    citation_weight = max(0.0, min(2.0, citation_weight))
    vector_weight = 1.0 - bm25_weight
    rrf_k = int(configuration.search_kwargs.get("rrf_k", 60))
    scores: dict[str, dict[str, Document | float]] = {}
    for idx, doc in enumerate(vector_docs):
        key = _document_key(doc)
        entry = scores.setdefault(key, {"doc": doc, "score": 0.0})
        entry["score"] = (
            float(entry["score"])
            + (vector_weight / (rrf_k + idx + 1))
            + section_weight * _section_overlap_score(query, doc)
            + citation_weight * _citation_overlap_score(query, doc)
        )
    for idx, doc in enumerate(bm25_docs):
        key = _document_key(doc)
        entry = scores.setdefault(key, {"doc": doc, "score": 0.0})
        entry["score"] = (
            float(entry["score"])
            + (bm25_weight / (rrf_k + idx + 1))
            + section_weight * _section_overlap_score(query, doc)
            + citation_weight * _citation_overlap_score(query, doc)
        )
    ranked = sorted(scores.values(), key=lambda item: float(item["score"]), reverse=True)
    ranked_docs = [item["doc"] for item in ranked]
    section_targets = _query_section_targets(query)
    if section_targets:
        promoted: list[Document] = []
        seen_keys: set[str] = set()
        for doc in bm25_docs + vector_docs:
            key = _document_key(doc)
            if key in seen_keys:
                continue
            seen_keys.add(key)
            section_score = _section_target_match_score(_section_text(doc), section_targets)
            if section_score <= 0:
                continue
            promoted.append(doc)
            if len(promoted) >= 4:
                break
        if promoted:
            merged: list[Document] = []
            used: set[str] = set()
            for doc in promoted + ranked_docs:
                key = _document_key(doc)
                if key in used:
                    continue
                used.add(key)
                merged.append(doc)
            return _enforce_per_doc_cap(merged, configuration)
    return _enforce_per_doc_cap(ranked_docs, configuration)


def _cap_parents_per_doc(
    aggregated: list[tuple[Document, float]],
    configuration,
) -> list[tuple[Document, float]]:
    """Per-doc cap on parent-expansion output, preferring primary parents.

    Two-pass to protect primary matches: a parent with `child_count > 0`
    had an actual child hit in the retriever, so it should always beat an
    adjacent-only parent (`child_count == 0`, added just because it sits
    next to another primary match). Without this preference, a
    high-scoring primary parent's neighbor can outscore another document's
    primary parent and consume a cap slot that should have held the real
    match. Concrete case: Amin Sharif.pdf p:8 is a primary match; its
    neighbor p:7 inherits ~0.9×p:8's score. If p:14 is also a primary
    match but scores lower, a flat cap of 4 would keep {p:1, p:2, p:7,
    p:8} and drop p:14 — the section the user asked for.
    """
    if not aggregated:
        return aggregated
    cap = int(
        getattr(configuration, "search_kwargs", {}).get("merge_parent_per_doc_cap", 0) or 0
    )
    if cap <= 0:
        cap = 4

    def _key(doc: Document) -> str:
        md = doc.metadata if isinstance(doc.metadata, dict) else {}
        return str(md.get("document_version_id") or md.get("document_id") or "").strip() or "__unknown__"

    def _is_primary(doc: Document) -> bool:
        md = doc.metadata if isinstance(doc.metadata, dict) else {}
        # Section-forced parents have child_count=0 (no retriever hits
        # on their children) but represent a strong query->section
        # match, so they should compete in the primary tier — losing
        # a per-doc cap slot to an unrelated primary parent would
        # defeat the whole point of forcing them in.
        if bool(md.get("is_section_forced", False)):
            return True
        return int(md.get("child_count", 0) or 0) > 0

    primaries = [item for item in aggregated if _is_primary(item[0])]
    adjacents = [item for item in aggregated if not _is_primary(item[0])]

    counts: dict[str, int] = {}
    kept: list[tuple[Document, float]] = []
    overflow: list[tuple[Document, float]] = []
    # Pass 1: primary parents first. These had a real retriever hit.
    for doc, score in primaries:
        k = _key(doc)
        if counts.get(k, 0) < cap:
            counts[k] = counts.get(k, 0) + 1
            kept.append((doc, score))
        else:
            overflow.append((doc, score))
    # Pass 2: adjacent parents fill remaining per-doc slots only.
    for doc, score in adjacents:
        k = _key(doc)
        if counts.get(k, 0) < cap:
            counts[k] = counts.get(k, 0) + 1
            kept.append((doc, score))
        else:
            overflow.append((doc, score))
    # Re-sort primary-protected list by score so downstream LIMIT cuts
    # low-quality matches first rather than primaries we just protected.
    kept.sort(key=lambda item: item[1], reverse=True)
    kept.extend(overflow)
    return kept


def _enforce_per_doc_cap(docs: list[Document], configuration) -> list[Document]:
    """Limit the merged list so one document can't monopolise every slot.

    Without this, a large corpus document (e.g. docs.langchain.com with
    thousands of chunks) can take every top-K slot via strong cosine
    similarity, shutting out shorter documents entirely — even when a
    smaller doc holds the actual answer. BM25 has its own per-doc cap on
    the sparse side, but the dense side doesn't, and RRF rewards
    appearing in both so the big doc compounds.

    Cap is generous (default 8) so legitimately deep matches in one doc
    still fit, but every other document with a match gets at least one
    shot at being seen by rerank.
    """
    if not docs:
        return docs
    cap = int(getattr(configuration, "search_kwargs", {}).get("merge_per_doc_cap", 0) or 0)
    if cap <= 0:
        cap = 8
    counts: dict[str, int] = {}
    out: list[Document] = []
    overflow: list[Document] = []
    for doc in docs:
        md = doc.metadata if isinstance(doc.metadata, dict) else {}
        key = str(md.get("document_version_id") or md.get("document_id") or "").strip() or "__unknown__"
        if counts.get(key, 0) < cap:
            counts[key] = counts.get(key, 0) + 1
            out.append(doc)
        else:
            overflow.append(doc)
    # Append the capped-out chunks at the end so nothing is permanently
    # lost — downstream may decide to keep more if MERGED_DOCS is large.
    out.extend(overflow)
    return out


def expand_children_to_parents(
    query: str,
    docs: list[Document],
    config: RunnableConfig,
    runtime_context: QueryRuntimeContext = None
) -> list[Document]:
    if not docs:
        return []
    configuration = _resolve_configuration(config)
    if runtime_context is None:
        _allowed_doc_ids, allowed_version_ids = eligible_version_policy(config)
    else:
        allowed_version_ids = runtime_context.allowed_version_ids
    with SessionLocal() as db:
        grouped: dict[str, dict[str, object]] = {}
        matched_version_ids: set[str] = set()
        for index, doc in enumerate(docs, start=1):
            metadata = doc.metadata or {}
            parent_id, child_id = _child_parent_key(doc)
            if not parent_id:
                continue
            version_id = str(
                metadata.get("document_version_id")
                or metadata.get("hierarchy_document_version_id")
                or ""
            ).strip()
            if version_id:
                matched_version_ids.add(version_id)
            entry = grouped.setdefault(
                parent_id,
                {
                    "children": [],
                    "best_rank": index,
                    "titles": set(),
                },
            )
            entry["children"].append(doc)
            entry["best_rank"] = min(int(entry["best_rank"]), index)
            title = _parent_section_title(metadata)
            if title:
                entry["titles"].add(title)
        if not grouped:
            return docs
        parent_ids = list(grouped.keys())
        rows = (
            db.query(ParentNode)
            .filter(
                ParentNode.parent_id.in_(parent_ids),
                ParentNode.document_version_id.in_(list(allowed_version_ids)),
            )
            .all()
        )
        parent_by_id = {row.parent_id: row for row in rows}
        section_targets = _query_section_targets(query)
        
        section_groups: dict[str, list[tuple[ParentNode | None, Document, float, list[Document]]]] = {}
        for parent_id, bundle in grouped.items():
            parent_row = parent_by_id.get(parent_id)
            children = bundle["children"]
            child_count = len(children)
            best_rank = int(bundle["best_rank"])
            rank_score = 1.0 / best_rank
            section_score = max((_section_overlap_score(query, item) for item in children), default=0.0)
            citation_score = max((_citation_overlap_score(query, item) for item in children), default=0.0)
            parent_section_bonus = 0.0
            if section_targets and parent_row is not None:
                parent_section_bonus = 2.5 * _section_target_match_score(
                    str(parent_row.section_path or ""),
                    section_targets,
                )
            score = (
                rank_score
                + (0.15 * child_count)
                + (0.25 * section_score)
                + (0.4 * citation_score)
                + parent_section_bonus
            )
            
            if parent_row is not None:
                parent_metadata = dict(parent_row.metadata_json or {})
                parent_metadata.update(
                    {
                        "parent_id": parent_row.parent_id,
                        "document_id": parent_row.document_id,
                        "document_version_id": parent_row.document_version_id,
                        "section": parent_row.section_path or parent_metadata.get("section") or "main",
                        "title": parent_row.title or parent_metadata.get("title") or "Untitled",
                        "child_count": child_count,
                        "parent_index": parent_row.parent_index,
                    }
                )
                apply_metadata_hierarchy(parent_metadata, level="parent")
                parent_text = str(parent_row.summary_text or parent_metadata.get("parent_text") or "").strip()
                if not parent_text:
                    child_snippets = [(item.page_content or "").strip() for item in children if (item.page_content or "").strip()]
                    parent_text = "\n\n".join(child_snippets[:4])
                parent_doc = Document(page_content=parent_text, metadata=parent_metadata)
                group_key = f"{parent_row.document_version_id}|{parent_row.section_path}"
            else:
                seed = children[0]
                seed_metadata = dict(seed.metadata or {})
                seed_metadata["child_count"] = child_count
                apply_metadata_hierarchy(seed_metadata)
                parent_doc = Document(page_content=seed.page_content, metadata=seed_metadata)
                doc_id = seed_metadata.get("document_id") or "unknown"
                sec = seed_metadata.get("section") or "main"
                group_key = f"{doc_id}|{sec}"
            
            section_groups.setdefault(group_key, []).append((parent_row, parent_doc, score, children))
            
        group_scores = {}
        for group_key, items in section_groups.items():
            group_scores[group_key] = max(item[2] for item in items) + 0.1 * len(items)

        expanded_parent_ids = set(parent_by_id.keys())
        additional_parents = []

        # M5: batch the adjacent-parent lookup. The previous version issued
        # one `db.query(ParentNode).filter(...).all()` per matched parent,
        # so 50 hits = 51 queries. We collect every (version_id, section,
        # parent_index) we want to touch up front, run a single SELECT,
        # then look up adjacencies in-memory by (version, section, index).
        adj_targets: list[tuple[str, str, int, str, float]] = []  # (version, section, index, group_key, parent_score)
        adj_index_set: set[tuple[str, str, int]] = set()
        for group_key, items in section_groups.items():
            if not items:
                continue
            for parent_row, _doc, parent_score, _ in items:
                if not parent_row:
                    continue
                version_id = str(parent_row.document_version_id)
                section_path = str(parent_row.section_path or "")
                base_index = int(parent_row.parent_index)
                for delta in (-1, 1):
                    candidate_index = base_index + delta
                    key = (version_id, section_path, candidate_index)
                    adj_index_set.add(key)
                    adj_targets.append((version_id, section_path, candidate_index, group_key, parent_score))

        adj_lookup: dict[tuple[str, str, int], ParentNode] = {}
        if adj_index_set:
            version_ids = {key[0] for key in adj_index_set}
            section_paths = {key[1] for key in adj_index_set}
            parent_indexes = {key[2] for key in adj_index_set}
            adj_rows = (
                db.query(ParentNode)
                .filter(
                    ParentNode.document_version_id.in_(version_ids),
                    ParentNode.section_path.in_(section_paths),
                    ParentNode.parent_index.in_(parent_indexes),
                )
                .all()
            )
            for row in adj_rows:
                row_key = (
                    str(row.document_version_id),
                    str(row.section_path or ""),
                    int(row.parent_index),
                )
                # Filter post-fetch: the broad cartesian filter above can
                # match (v1, sec_a, idx_x) AND (v2, sec_b, idx_x). Only keep
                # combinations actually requested.
                if row_key in adj_index_set:
                    adj_lookup[row_key] = row

        for version_id, section_path, candidate_index, group_key, parent_score in adj_targets:
            adj = adj_lookup.get((version_id, section_path, candidate_index))
            if adj is None:
                continue
            if adj.parent_id in expanded_parent_ids:
                continue
            expanded_parent_ids.add(adj.parent_id)
            adj_metadata = dict(adj.metadata_json or {})
            adj_metadata.update(
                {
                    "parent_id": adj.parent_id,
                    "document_id": adj.document_id,
                    "document_version_id": adj.document_version_id,
                    "section": adj.section_path or adj_metadata.get("section") or "main",
                    "title": adj.title or adj_metadata.get("title") or "Untitled",
                    "child_count": 0,
                    "parent_index": adj.parent_index,
                    "is_adjacent": True,
                }
            )
            apply_metadata_hierarchy(adj_metadata, level="parent")
            adj_text = str(adj.summary_text or adj_metadata.get("parent_text") or "").strip()
            adj_doc = Document(page_content=adj_text, metadata=adj_metadata)
            additional_parents.append((group_key, adj, adj_doc, parent_score * 0.9, []))

        for group_key, adj, adj_doc, score, children in additional_parents:
            section_groups.setdefault(group_key, []).append((adj, adj_doc, score, children))

        # Section-target force-include: when the query maps to a section
        # name (e.g. "feature project" -> Featured Projects), make sure
        # the matching section's parent reaches the candidate pool even
        # when its children didn't surface in BM25/dense — terse list
        # sections (CV bullets, FAQ entries) often lose to wordy unrelated
        # sections that happen to repeat the query's content tokens.
        # Scoped by ACL (allowed_version_ids) and by user-selected docs
        # so policy is preserved. No section-name hardcoding — the match
        # is fuzzy token overlap on whatever section_path was indexed.
        if section_targets and allowed_version_ids:
            forced_query = (
                db.query(ParentNode)
                .filter(ParentNode.document_version_id.in_(list(allowed_version_ids)))
            )
            selected_doc_ids = {
                str(item).strip()
                for item in (
                    getattr(runtime_context, "selected_document_ids", None) or []
                )
                if str(item).strip()
            }
            if selected_doc_ids:
                forced_query = forced_query.filter(
                    ParentNode.document_id.in_(list(selected_doc_ids))
                )
            # Cap how many parent rows we scan per request — a tenant with
            # tens of thousands of parents shouldn't pay a full-table scan
            # cost on every section-target query. 512 is comfortably more
            # than any realistic single-document section count and
            # respects the existing index on document_version_id.
            forced_candidate_rows = forced_query.limit(512).all()
            forced_match_threshold = 0.5
            for row in forced_candidate_rows:
                if row.parent_id in expanded_parent_ids:
                    continue
                match_score = _section_target_match_score(
                    str(row.section_path or ""), section_targets,
                )
                if match_score < forced_match_threshold:
                    continue
                forced_metadata = dict(row.metadata_json or {})
                forced_metadata.update(
                    {
                        "parent_id": row.parent_id,
                        "document_id": row.document_id,
                        "document_version_id": row.document_version_id,
                        "section": row.section_path or forced_metadata.get("section") or "main",
                        "title": row.title or forced_metadata.get("title") or "Untitled",
                        # child_count=0 because this parent didn't have a
                        # primary retriever hit. The cap function uses
                        # child_count to decide primary-vs-adjacent; we
                        # mark it as "section-forced" so downstream can
                        # tell apart from adjacent expansions.
                        "child_count": 0,
                        "parent_index": row.parent_index,
                        "is_section_forced": True,
                    }
                )
                apply_metadata_hierarchy(forced_metadata, level="parent")
                forced_text = str(
                    row.summary_text or forced_metadata.get("parent_text") or ""
                ).strip()
                forced_doc = Document(page_content=forced_text, metadata=forced_metadata)
                expanded_parent_ids.add(row.parent_id)
                # Synthetic score: scale the section-match score so a
                # force-included parent reliably beats a primary parent
                # whose only signal is rank_score + child_count. A
                # primary parent with rank_score=1.0 and 5 child hits
                # tops out around ~1.75; a strong section match (>=0.5)
                # at 5.0x lands at >=2.5 and dominates after the
                # group_score boost. Scaling stays bounded by the
                # existing 1.2 cap on _section_target_match_score, so
                # the synthetic score never exceeds 6.0 — still capped
                # by the per-doc and parent_top_k limits downstream.
                synthetic_score = 5.0 * match_score
                forced_group_key = f"{row.document_version_id}|{row.section_path or ''}"
                section_groups.setdefault(forced_group_key, []).append(
                    (row, forced_doc, synthetic_score, [])
                )
                # Refresh group_scores so the aggregation step accounts
                # for the new entry's score.
                items_in_group = section_groups[forced_group_key]
                group_scores[forced_group_key] = (
                    max(item[2] for item in items_in_group)
                    + 0.1 * len(items_in_group)
                )

        aggregated: list[tuple[Document, float]] = []
        for group_key, items in section_groups.items():
            g_score = group_scores.get(group_key, 0.0)
            for _, p_doc, p_score, _ in items:
                final_score = p_score + (0.2 * g_score)
                aggregated.append((p_doc, final_score))
                
        aggregated.sort(key=lambda item: item[1], reverse=True)
        limit = int(configuration.search_kwargs.get("parent_top_k", configuration.search_kwargs.get("k", 8)))
        # Dynamic Parent Top-K: If query contains timeline/compare, we could increase limit, but for now we increase base
        if any(w in query.lower() for w in ["all", "compare", "difference", "steps", "timeline", "process"]):
            limit = max(limit, 12)
        limit = max(1, limit)
        # Per-document cap on the PARENT list too. A large corpus document
        # (e.g. docs.langchain.com) can occupy every adjacent-parent slot
        # after expansion and push smaller documents with the actual answer
        # out of the top-K. Cap generously so legitimate deep matches still
        # fit, but leave room for at least one parent from each document
        # that had a child match.
        capped = _cap_parents_per_doc(aggregated, configuration)
        return [doc for doc, _ in capped[:limit]]


@contextmanager
def make_elastic_retriever(
    configuration: IndexConfiguration, embedding_model: Embeddings, runtime_context: QueryRuntimeContext = None
) -> Generator[VectorStoreRetriever, None, None]:
    """Configure this agent to connect to a specific elastic index."""
    from langchain_elasticsearch import ElasticsearchStore

    connection_options = {}
    if configuration.retriever_provider == "elastic-local":
        connection_options = {
            "es_user": os.environ["ELASTICSEARCH_USER"],
            "es_password": os.environ["ELASTICSEARCH_PASSWORD"],
        }

    else:
        connection_options = {"es_api_key": os.environ["ELASTICSEARCH_API_KEY"]}

    vstore = ElasticsearchStore(
        **connection_options,  # type: ignore
        es_url=os.environ["ELASTICSEARCH_URL"],
        index_name="langchain_index",
        embedding=embedding_model,
    )

    search_kwargs = _tenant_search_kwargs(configuration, runtime_context)
    # Bug 4 fix: Ensure minimum k so retriever returns enough candidates (LangChain default is only 4)
    if "k" not in search_kwargs:
        search_kwargs["k"] = 20
    yield vstore.as_retriever(search_kwargs=search_kwargs)


@contextmanager
def make_elastic_bm25_retriever(
    configuration: IndexConfiguration, embedding_model: Embeddings, runtime_context: QueryRuntimeContext = None
) -> Generator[VectorStoreRetriever, None, None]:
    from langchain_elasticsearch import ElasticsearchStore, BM25RetrievalStrategy

    connection_options = {}
    if configuration.retriever_provider == "elastic-local":
        connection_options = {
            "es_user": os.environ["ELASTICSEARCH_USER"],
            "es_password": os.environ["ELASTICSEARCH_PASSWORD"],
        }

    else:
        connection_options = {"es_api_key": os.environ["ELASTICSEARCH_API_KEY"]}

    vstore = ElasticsearchStore(
        **connection_options,  # type: ignore
        es_url=os.environ["ELASTICSEARCH_URL"],
        index_name="langchain_index",
        embedding=embedding_model,
        retrieval_strategy=BM25RetrievalStrategy(),
    )
    search_kwargs = _tenant_search_kwargs(configuration, runtime_context)
    yield vstore.as_retriever(search_kwargs=search_kwargs)


@contextmanager
def make_pinecone_retriever(
    configuration: IndexConfiguration, embedding_model: Embeddings, runtime_context: QueryRuntimeContext = None
) -> Generator[VectorStoreRetriever, None, None]:
    """Configure this agent to connect to a specific pinecone index."""
    from langchain_pinecone import PineconeVectorStore

    search_kwargs = _tenant_search_kwargs(configuration, runtime_context)
    vstore = PineconeVectorStore.from_existing_index(
        os.environ["PINECONE_INDEX_NAME"], embedding=embedding_model
    )
    yield vstore.as_retriever(search_kwargs=search_kwargs)


@contextmanager
def make_chroma_retriever(
    configuration: IndexConfiguration, embedding_model: Embeddings, runtime_context: QueryRuntimeContext = None
) -> Generator[VectorStoreRetriever, None, None]:
    from langchain_community.vectorstores import Chroma
    persist_directory = os.environ.get("CHROMA_PERSIST_DIRECTORY", "./chroma_db")
    collection_name = os.environ.get("CHROMA_COLLECTION_NAME", FALLBACK_INDEX)
    vstore = Chroma(
        embedding_function=embedding_model,
        persist_directory=persist_directory,
        collection_name=collection_name,
    )
    search_kwargs = _tenant_search_kwargs(configuration, runtime_context)
    yield vstore.as_retriever(search_kwargs=search_kwargs)


@contextmanager
def make_qdrant_retriever(
    configuration: IndexConfiguration, embedding_model: Embeddings, runtime_context: QueryRuntimeContext = None
) -> Generator[VectorStoreRetriever, None, None]:
    from langchain_community.vectorstores import Qdrant
    from qdrant_client import QdrantClient

    client = QdrantClient(
        url=os.environ["QDRANT_URL"],
        api_key=os.environ.get("QDRANT_API_KEY"),
    )
    collection_name = os.environ.get("QDRANT_COLLECTION_NAME", FALLBACK_INDEX)
    vstore = Qdrant(client=client, collection_name=collection_name, embeddings=embedding_model)
    search_kwargs = _tenant_search_kwargs(configuration, runtime_context)
    yield vstore.as_retriever(search_kwargs=search_kwargs)


@contextmanager
def make_pgvector_retriever(
    configuration: IndexConfiguration, embedding_model: Embeddings, runtime_context: QueryRuntimeContext = None
) -> Generator[VectorStoreRetriever, None, None]:
    from langchain_community.vectorstores import PGVector

    settings = get_settings()
    connection_string = os.getenv("PGVECTOR_CONNECTION_STRING") or settings.PGVECTOR_CONNECTION_STRING
    if not connection_string:
        raise ValueError("PGVECTOR_CONNECTION_STRING environment variable not set")
    collection_name = (
        os.getenv("PGVECTOR_COLLECTION_NAME")
        or settings.PGVECTOR_COLLECTION_NAME
        or FALLBACK_INDEX
    )
    vstore = PGVector(
        connection_string=connection_string,
        embedding_function=embedding_model,
        collection_name=collection_name,
    )
    search_kwargs = _tenant_search_kwargs(configuration, runtime_context)
    yield vstore.as_retriever(search_kwargs=search_kwargs)


@contextmanager
def make_mongodb_retriever(
    configuration: IndexConfiguration, embedding_model: Embeddings, runtime_context: QueryRuntimeContext = None
) -> Generator[VectorStoreRetriever, None, None]:
    """Configure this agent to connect to a specific MongoDB Atlas index & namespaces."""
    from langchain_mongodb.vectorstores import MongoDBAtlasVectorSearch

    vstore = MongoDBAtlasVectorSearch.from_connection_string(
        os.environ["MONGODB_URI"],
        namespace="langgraph_retrieval_agent.default",
        embedding=embedding_model,
    )
    search_kwargs = _tenant_search_kwargs(configuration, runtime_context)
    yield vstore.as_retriever(search_kwargs=search_kwargs)

@contextmanager
def make_weaviate_retriever(
    configuration: IndexConfiguration, embedding_model: Embeddings, runtime_context: QueryRuntimeContext = None
) -> Generator[VectorStoreRetriever, None, None]:
    """Configure this agent to connect to a specific Weaviate index."""
    try:
        import weaviate
        from weaviate.classes.init import Auth
        from langchain_weaviate.vectorstores import WeaviateVectorStore
    except ImportError:
        raise ImportError(
            "Weaviate dependencies not installed. "
            "Please install langchain-weaviate and weaviate-client"
        )
    weaviate_url = os.environ.get("WEAVIATE_URL")
    weaviate_api_key = os.environ.get("WEAVIATE_API_KEY")

    if not weaviate_url:
        raise ValueError("WEAVIATE_URL environment variable not set")
    if not weaviate_api_key:
        raise ValueError("WEAVIATE_API_KEY environment variable not set")

    WEAVIATE_INDEX_NAME = FALLBACK_INDEX

    client = weaviate.connect_to_weaviate_cloud(
        cluster_url=weaviate_url,
        auth_credentials=Auth.api_key(weaviate_api_key),
    )

    try:
        store = WeaviateVectorStore(
            client=client,
            index_name=WEAVIATE_INDEX_NAME,
            text_key="text",
            embedding=embedding_model,
            attributes=[
                "source",
                "source_type",
                "title",
                "user_id",
                "document_id",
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

        search_kwargs = _tenant_search_kwargs(configuration, runtime_context)
        yield store.as_retriever(search_kwargs=search_kwargs)

    finally:
        client.close()

@contextmanager
def make_retriever(
    config: RunnableConfig, runtime_context: QueryRuntimeContext = None
) -> Generator[VectorStoreRetriever, None, None]:
    """Create a retriever for the agent, based on the current configuration."""
    configuration = IndexConfiguration.from_runnable_config(config)
    configurable = (config or {}).get("configurable") or {}
    provider_override = configurable.get("retriever_provider")
    if not provider_override:
        settings = get_settings()
        provider_override = (
            os.getenv("VECTOR_STORE_PROVIDER")
            or os.getenv("VECTOR_STORE_TYPE")
            or settings.VECTOR_STORE_PROVIDER
        )
    if provider_override:
        configuration.retriever_provider = provider_override.lower()
    embedding_model = _load_embeddings_model()
    match configuration.retriever_provider:
        case "elastic" | "elastic-local":
            with make_elastic_retriever(configuration, embedding_model, runtime_context) as retriever:
                yield retriever

        case "pinecone":
            with make_pinecone_retriever(configuration, embedding_model, runtime_context) as retriever:
                yield retriever

        case "chroma":
            with make_chroma_retriever(configuration, embedding_model, runtime_context) as retriever:
                yield retriever

        case "qdrant":
            with make_qdrant_retriever(configuration, embedding_model, runtime_context) as retriever:
                yield retriever

        case "pgvector":
            with make_pgvector_retriever(configuration, embedding_model, runtime_context) as retriever:
                yield retriever

        case "mongodb":
            with make_mongodb_retriever(configuration, embedding_model, runtime_context) as retriever:
                yield retriever

        case "weaviate":
            with make_weaviate_retriever(configuration, embedding_model, runtime_context) as retriever:
                yield retriever

        case _:
            raise ValueError(
                "Unrecognized retriever_provider in configuration. "
                f"Expected one of: {', '.join(Configuration.__annotations__['retriever_provider'].__args__)}\n"
                f"Got: {configuration.retriever_provider}"
            )


@contextmanager
def make_hybrid_retrievers(
    config: RunnableConfig,
) -> Generator[tuple[VectorStoreRetriever, object | None, QueryRuntimeContext], None, None]:
    configuration = _resolve_configuration(config)
    retrieval_mode = _resolve_retrieval_mode(config)
    embedding_model = _load_embeddings_model()
    runtime_context = _build_runtime_context(configuration, retrieval_mode)
    settings = get_settings()
    vector_repo = create_vector_repository(settings=settings, embedding=embedding_model)
    capabilities = vector_repo.get_capabilities()
    if not bool(getattr(capabilities, "supports_filtered_ann_queries", False)):
        raise ValueError(f"Retriever backend {capabilities.provider} does not support filtered ANN query contract")
    if bool(getattr(settings, "ENTERPRISE_RETRIEVAL_REQUIRE_HEALTHY_BACKEND", True)):
        health = vector_repo.health_check()
        if not bool(getattr(health, "healthy", False)):
            raise ValueError(f"Retriever backend {capabilities.provider} is unhealthy: {getattr(health, 'details', {})}")
    dense_k = int(configuration.search_kwargs.get("k", 20))
    vector_retriever = VectorRepositoryRetriever(
        repository=vector_repo,
        runtime_context=runtime_context,
        top_k=max(1, min(dense_k, 128)),
    )
    if retrieval_mode == "dense_only":
        yield vector_retriever, None, runtime_context
        return
    bm25_top_k = runtime_context.bm25_top_k
    bm25_k = int(configuration.search_kwargs.get("bm25_k", configuration.search_kwargs.get("k", bm25_top_k)))
    keyword_retriever = SqlKeywordRetriever(
        runtime_context=runtime_context,
        top_k=bm25_k,
    )
    yield vector_retriever, keyword_retriever, runtime_context
