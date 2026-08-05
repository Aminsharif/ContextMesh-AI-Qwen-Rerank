import logging
import re
import time
import uuid
import hashlib
import json
from datetime import datetime, timedelta
from pathlib import Path
from urllib.parse import urlparse

from langchain_core.documents import Document as LCDocument
from langchain_text_splitters import RecursiveCharacterTextSplitter
from sqlalchemy import desc, select, func

from app.core.config import get_settings
from app.core.database import SessionLocal
from app.core.exceptions import AppException
from app.ingest.config import WebsiteConfig
from app.ingest.embeddings import get_embeddings_model
import app.models
from app.models.child_node import ChildNode
from app.models.document_acl import DocumentAcl
from app.models.document_version import DocumentVersion
from app.models.index_promotion import IndexPromotion
from app.models.ingestion_artifact import IngestionArtifact
from app.models.indexing_job import IndexingJob
from app.models.llm_model import LLMModel
from app.models.parent_node import ParentNode
from app.models.resolved_acl_snapshot import ResolvedAclSnapshot
from app.models.settings import Setting
from app.models.usage_log import UsageLog, REQUEST_TYPE_EMBEDDING
from app.services.ingest_service import ingestion_service, load_documents_from_files
from app.services import runtime_state_store
from app.repositories.ingest_repository import IngestRepository
from app.repositories.indexing_job_repository import IndexingJobRepository
from app.repositories.vector_repository import create_vector_repository, validate_vector_store_settings
from app.worker.indexing_profiles import resolve_content_family, resolve_index_profile
from app.utils.metadata_hierarchy import apply_metadata_hierarchy


logger = logging.getLogger(__name__)

INGESTION_STAGES = (
    "raw",
    "normalized",
    "extracted",
    "structured",
    "sparse_assets",
    "dense_assets",
    "validation",
    "promotion",
)

MARKDOWN_HEADING_RE = re.compile(r"^\s{0,3}#{1,6}\s+(.+?)\s*$")
SECTION_WRAP_RE = re.compile(r"^\s*[=\-]{2,}\s*(.+?)\s*[=\-]{2,}\s*$")
NUMBERED_HEADING_RE = re.compile(r"^\s*(\d+(\.\d+){0,3})[\)\.\-:]\s+(.+?)\s*$")
UPPER_HEADING_RE = re.compile(r"^[A-Z][A-Z\s]{4,49}$")
PAGE_MARKER_RE = re.compile(r"^(?:page\s*)?\d{1,4}$", re.IGNORECASE)
ACADEMIC_NUMBERED_HEADING_RE = re.compile(r"^\d+(\.\d+)*\s+[A-Z].*$")
# NOTE: ACADEMIC_TITLE_HEADING_RE used to be a hardcoded whitelist of
# English section names. It's been removed in favor of the embedding-based
# classifier in app/ingest/section_detection/, which generalizes across
# languages, domains, and unconventional document structures without code
# changes per new corpus. The structural regexes below remain as cheap
# CANDIDATE detectors only — the classifier decides if a candidate is
# actually a section heading.
LIKELY_BIBLIO_HEADING_RE = re.compile(
    r"\b(?:pages?|proc(?:eedings)?|acl|arxiv|doi|http|www|journal|conference)\b",
    re.IGNORECASE,
)


class RawStageService:
    @staticmethod
    def record_file_artifact(db, document, job_id: str, file_path: Path) -> set[str]:
        _record_artifact(
            db=db,
            tenant_id=document.user_id,
            document_id=document.id,
            job_id=job_id,
            stage="raw",
            artifact_type="raw_object",
            object_uri=str(file_path),
        )
        return {"raw_object"}

    @staticmethod
    def record_url_artifact(db, document, job_id: str, source_url: str) -> set[str]:
        _record_artifact(
            db=db,
            tenant_id=document.user_id,
            document_id=document.id,
            job_id=job_id,
            stage="raw",
            artifact_type="source_url",
            object_uri=str(source_url),
        )
        return {"raw_object"}


class ExtractStageService:
    @staticmethod
    def persist_extracted_text(db, document, job_id: str, docs: list[LCDocument]) -> str:
        extracted_payload = "\n\n".join(str(getattr(item, "page_content", "") or "") for item in docs)
        extracted_uri = _write_stage_object(
            tenant_id=document.user_id,
            document_id=document.id,
            stage="extracted",
            suffix=f"{job_id}.txt",
            payload_text=extracted_payload,
        )
        _record_artifact(
            db=db,
            tenant_id=document.user_id,
            document_id=document.id,
            job_id=job_id,
            stage="extracted",
            artifact_type="extracted_text",
            object_uri=extracted_uri,
            checksum_sha256=_content_digest(extracted_payload),
            manifest_format="text",
            payload_bytes=len(extracted_payload.encode("utf-8")),
        )
        return extracted_uri


class NormalizeStageService:
    @staticmethod
    def persist_normalized_text(db, document, job_id: str, docs: list[LCDocument]) -> str:
        normalized_payload = "\n\n".join(str(getattr(item, "page_content", "") or "") for item in docs)
        normalized_uri = _write_stage_object(
            tenant_id=document.user_id,
            document_id=document.id,
            stage="normalized",
            suffix=f"{job_id}.txt",
            payload_text=normalized_payload,
        )
        _record_artifact(
            db=db,
            tenant_id=document.user_id,
            document_id=document.id,
            job_id=job_id,
            stage="normalized",
            artifact_type="normalized_object",
            object_uri=normalized_uri,
            checksum_sha256=_content_digest(normalized_payload),
            manifest_format="text",
            payload_bytes=len(normalized_payload.encode("utf-8")),
        )
        return normalized_uri


class ChunkStageService:
    @staticmethod
    def persist_parent_child_manifest(
        db,
        document,
        job_id: str,
        provisional_version_id: str,
        parent_rows: list[dict],
        child_rows: list[dict],
        checksum_sha256: str,
    ) -> str:
        object_uri, manifest_checksum, payload_bytes = _write_json_manifest(
            tenant_id=document.user_id,
            document_id=document.id,
            stage="sparse_assets",
            suffix=f"{job_id}_parent_child_manifest.json",
            payload={
                "document_version_id": provisional_version_id,
                "parent_count": len(parent_rows),
                "child_count": len(child_rows),
                "parent_rows": parent_rows,
                "child_rows": child_rows,
            },
        )
        _record_artifact(
            db=db,
            tenant_id=document.user_id,
            document_id=document.id,
            job_id=job_id,
            stage="sparse_assets",
            artifact_type="parent_child_rows",
            object_uri=object_uri,
            checksum_sha256=manifest_checksum or checksum_sha256,
            metadata_json={"parent_count": len(parent_rows), "child_count": len(child_rows)},
            manifest_format="json",
            payload_bytes=payload_bytes,
        )
        return object_uri


class EmbedStageService:
    @staticmethod
    def persist_vector_manifest(
        db,
        document,
        job_id: str,
        document_version_id: str,
        stored_ids: list[str],
        batch_id: str,
    ) -> str:
        vector_manifest_uri, vector_manifest_checksum, vector_manifest_bytes = _write_json_manifest(
            tenant_id=document.user_id,
            document_id=document.id,
            stage="dense_assets",
            suffix=f"{job_id}_vector_ids.json",
            payload={"ids": list(stored_ids)},
        )
        _record_artifact(
            db=db,
            tenant_id=document.user_id,
            document_id=document.id,
            job_id=job_id,
            stage="dense_assets",
            artifact_type="vector_ids",
            object_uri=vector_manifest_uri,
            manifest_format="json_array",
            payload_bytes=vector_manifest_bytes,
            checksum_sha256=vector_manifest_checksum,
            metadata_json={"stored_count": len(stored_ids), "batch_id": batch_id},
            document_version_id=document_version_id,
        )
        return vector_manifest_uri


def _build_storage_path(user_id: str, file_name: str, storage_root: str) -> Path:
    return Path(storage_root) / "users" / user_id / "documents" / "raw" / file_name


_VOWELS = frozenset("AEIOU")


def _split_lowercase_merge(token: str) -> str:
    """Split a long all-lowercase token at likely English word boundaries.

    PyPDFLoader joins per-page text without preserving line breaks, so a
    line like "Migrated and merged legacy database records into the new
    ERP with minimal operational\\ndisruption." collapses into
    "...operationaldisruption." with no separator. The merge happens
    LOWERCASE+LOWERCASE — none of our consonant/vowel structural rules
    can detect it without a real English word frequency table.

    We delegate to `wordninja`, which uses Wikipedia unigram frequencies
    to find the maximum-likelihood word split. It's a tiny dependency
    (~500KB data file) and fully generic — no per-corpus tuning, no
    hand-curated word list in the codebase.

    Conservative gating:
      * Only fires on tokens >= 12 chars — most real English words are
        shorter than that, and short merges can survive (a few extra
        joined tokens won't materially hurt retrieval).
      * Rejects splits that produce any 1-character fragment (typical
        sign of a wrong split, e.g. "Ollama" -> "O","llama").
      * Falls back to the original token if wordninja isn't installed,
        so the rest of the pipeline keeps working in stripped-down envs.
    """
    if len(token) < 12 or not token.isalpha() or not token.islower():
        return token
    try:
        import wordninja  # type: ignore
    except ImportError:
        return token
    parts = wordninja.split(token)
    if len(parts) < 2:
        return token
    if any(len(p) < 2 for p in parts):
        # 1-char fragments almost always mean wordninja got confused on a
        # proper noun ("Ollama" -> "O","llama"). Don't ship a worse split.
        return token
    return " ".join(parts)


def _split_capword_merge(token: str) -> str:
    """Same idea as `_split_lowercase_merge` but for tokens that begin
    with a single capital letter then run lowercase ("Australianclient",
    "Ollamaintegrations"). Preserves the leading capital on the first
    word so retrieval / display keeps the original casing.
    """
    if len(token) < 12 or not token.isalpha():
        return token
    if not (token[0].isupper() and token[1:].islower()):
        return token
    try:
        import wordninja  # type: ignore
    except ImportError:
        return token
    parts = wordninja.split(token.lower())
    if len(parts) < 2:
        return token
    if any(len(p) < 2 for p in parts):
        return token
    parts[0] = parts[0].capitalize()
    return " ".join(parts)


def _split_uppercase_run(token: str) -> str:
    """Heuristically split a single all-uppercase token at a likely word
    boundary, no wordlist required.

    Joined-page PDF extractors emit tokens like "SQLFEATURED" (end-of-line
    "MS SQL" + start-of-next-section "FEATURED") or "AIPROFESSIONAL"
    (paragraph-tail "AI" + heading "PROFESSIONAL"). The original text had
    a line break between the two pieces; the loader collapsed it. We
    reconstruct the boundary by finding a structural acronym/word pattern
    inside the run:

      Case A — consonant-only prefix (2-3 chars) followed by word-shape
               suffix that starts with a consonant.  "SQL" + "FEATURED".
      Case B — vowel-only prefix (2 chars) followed by word-shape suffix
               that starts with a consonant.       "AI" + "PROFESSIONAL".
      Case C — word-shape prefix followed by all-vowel suffix (2 chars).
                                                   "SKILLS" + "AI".

    "Word-shape" = at least one vowel, length >= 4, starts with a consonant
    (or starts with vowel only if the suffix length itself is the whole
    word — i.e. we accept that as a continuation rather than a new word).

    Conservative on purpose: a real long word like "PROFESSIONAL" or
    "EDUCATION" never matches any of the three patterns, so no false splits.
    Recurses on the suffix so triple merges ("AIPROFESSIONALSUMMARY" etc.)
    keep getting split until none of the patterns apply.
    """
    if len(token) < 6 or not token.isupper() or not token.isalpha():
        return token

    # Case A: consonant-only prefix + consonant-led word suffix.
    for k in (3, 2):
        if k >= len(token):
            continue
        prefix, suffix = token[:k], token[k:]
        if any(c in _VOWELS for c in prefix):
            continue
        if len(suffix) < 4 or suffix[0] in _VOWELS:
            continue
        if not any(c in _VOWELS for c in suffix):
            continue
        return f"{prefix} {_split_uppercase_run(suffix)}"

    # Case B: all-vowel prefix (e.g. "AI") + consonant-led word suffix.
    for k in (2,):
        if k >= len(token):
            continue
        prefix, suffix = token[:k], token[k:]
        if not all(c in _VOWELS for c in prefix):
            continue
        if len(suffix) < 4 or suffix[0] in _VOWELS:
            continue
        if not any(c in _VOWELS for c in suffix):
            continue
        return f"{prefix} {_split_uppercase_run(suffix)}"

    # Case C: word-shape prefix + all-vowel suffix (e.g. "SKILLSAI").
    for k in (2,):
        if k >= len(token) or len(token) - k < 4:
            continue
        prefix, suffix = token[:-k], token[-k:]
        if not all(c in _VOWELS for c in suffix):
            continue
        if not any(c in _VOWELS for c in prefix):
            continue
        return f"{_split_uppercase_run(prefix)} {suffix}"

    return token


def _normalize_camel_case(text: str) -> str:
    if not text:
        return text
    # Fix missing spaces before uppercase letters (e.g., practicesPROFESSIONAL -> practices PROFESSIONAL)
    text = re.sub(r'([a-z])([A-Z])', r'\1 \2', text)
    # Fix missing spaces between uppercase and Title case (e.g., EXPERIENCESoftware -> EXPERIENCE Software)
    text = re.sub(r'([A-Z]+)([A-Z][a-z])', r'\1 \2', text)
    # Fix missing spaces after closing brackets / parens / digits when the
    # next char is uppercase. PyPDFLoader joins lines like
    # "...University(2014)\nPROFESSIONAL COURSES..." into
    # "...University(2014)PROFESSIONAL COURSES...", losing the boundary;
    # this restores it for both letter-shape ("(2014)PROFESSIONAL") and
    # date-trailing ("2018Bizness") merges. We require AT LEAST 2 digits
    # before an uppercase letter so chemistry / version strings ("H2O",
    # "IPv6") survive untouched.
    text = re.sub(r'([\)\]\}])([A-Z])', r'\1 \2', text)
    text = re.sub(r'(\d{2,})([A-Z][a-z])', r'\1 \2', text)
    # Sentence-end period directly followed by a new sentence's capital
    # letter ("processing.Designed" / "support.ACS"). The lookbehind
    # requires the period to follow a LOWERCASE letter, so abbreviations
    # like "ASP.NET", "C#.NET", or "U.S." (uppercase-or-symbol before the
    # period) stay intact — those aren't sentence ends.
    text = re.sub(r'(?<=[a-z])(\.)([A-Z])', r'\1 \2', text)
    # Comma directly followed by another word — the same joined-line
    # artifact for list items: "Dhaka,Bangladesh" / "TFS,Git" /
    # "management,delivery". Capital and lowercase variants are both
    # treated; require 2+ lowercase letters after to avoid breaking "x,y"
    # coordinate-style tokens or single-letter list separators.
    text = re.sub(r'(,)([A-Z])', r'\1 \2', text)
    text = re.sub(r'(,)([a-z]{2,})', r'\1 \2', text)
    text = re.sub(r'(;)([A-Za-z])', r'\1 \2', text)
    # 4-digit year directly followed by a URL-stub or another word. Catches
    # "2021www.trillionbits.com" left over after URL stripping doesn't see a
    # space-separated token. Restrict to year-shaped numbers so we don't
    # touch "1024MB" or version-string variants.
    text = re.sub(r'(\b(?:19|20)\d{2})([a-zA-Z]{2,})', r'\1 \2', text)
    # URL stub directly glued to a preceding word ("Presentwww.wilka.de").
    # The URL stripper later removes "www." onward, but only if it can find
    # the prefix — when there's no separator, "Presentwww.wilka.de" stays
    # unbroken. Inserting a space here keeps the host word intact AND lets
    # the URL stripper remove the rest cleanly.
    text = re.sub(r'(?<=[a-z])(www\.)', r' \1', text)
    # Split merged all-uppercase runs ("SQLFEATURED" -> "SQL FEATURED",
    # "SKILLSAI" -> "SKILLS AI", "AIPROFESSIONAL" -> "AI PROFESSIONAL").
    # The split helper is conservative — no wordlist, just structural
    # consonant/vowel patterns — so real long words like "PROFESSIONAL",
    # "EDUCATION", "EXPERIENCE" stay intact.
    text = re.sub(
        r"\b[A-Z]{6,}\b",
        lambda m: _split_uppercase_run(m.group(0)),
        text,
    )
    # Split long lowercase / capitalised concatenations introduced by
    # joined-line PDF extractors ("operationaldisruption" -> "operational
    # disruption"; "Australianclient" -> "Australian client"). These are
    # impossible to detect with structural rules alone — both halves are
    # well-formed English shapes. We use wordninja's Wikipedia unigram
    # frequencies to pick the maximum-likelihood split, gated to >=12-char
    # tokens with no single-char fragments so we don't spoil normal text.
    text = re.sub(
        r"\b[a-z]{12,}\b",
        lambda m: _split_lowercase_merge(m.group(0)),
        text,
    )
    text = re.sub(
        r"\b[A-Z][a-z]{11,}\b",
        lambda m: _split_capword_merge(m.group(0)),
        text,
    )
    return text


def _normalize_ocr_text(text: str) -> str:
    if not isinstance(text, str):
        return ""
    value = text.replace("\r", "\n")
    value = _normalize_camel_case(value)
    # Remove PDF footer/header noise that pollutes retrieval.
    # NOTE: the URL pattern used to be `[A-Za-z]*https?://\S+`, which would
    # greedily eat letters to the LEFT of the URL — turning "Sharif - CV
    # https://..." into "Sharif - C " (the V was absorbed into the strip).
    # Match URLs only from the protocol or "www." prefix forward, and add a
    # leading space so the surrounding word boundary is preserved.
    value = re.sub(r"(?:https?://|\bwww\.)\S+", " ", value, flags=re.IGNORECASE)
    value = re.sub(r"\b\d+\s+of\s+\d+\b", " ", value, flags=re.IGNORECASE)
    value = re.sub(r"\b\d{1,2}/\d{1,2}/\d{4},?\s+\d{1,2}:\d{2}\s*(?:AM|PM)?\b", " ", value, flags=re.IGNORECASE)
    # Join OCR-split acronyms into contiguous tokens.
    def _join_spaced_acronym(match: re.Match[str]) -> str:
        token = match.group(0)
        parts = re.findall(r"[A-Za-z]", token)
        return "".join(parts)

    value = re.sub(r"\b(?:[A-Za-z]\s+){1,6}[A-Za-z]\b", _join_spaced_acronym, value)

    # Insert heading boundaries using a generic uppercase-heading heuristic.
    # The (?P<sep>...) prefix REQUIRES a real boundary before the heading:
    #   - a newline (clean line break already exists), OR
    #   - sentence-terminator preceded by lowercase/whitespace and followed
    #     by whitespace OR an uppercase letter (i.e. a true end-of-sentence,
    #     NOT an abbreviation period like "ASP.NET").
    #
    # Without this constraint, joined-page extractors (PyPDFLoader) emit
    # text like "MS SQLFEATURED PROJECTS" — where "SQL" was the end of one
    # line and "FEATURED" was the next heading — and the old regex would
    # treat "SQLFEATURED PROJECTS" as a heading run, materializing a bogus
    # "Sqlfeatured Projects" section. The lookbehind on `[a-z\s]` also
    # prevents firing on "ASP.NET MVC" (the "P" before "." is uppercase,
    # so the period is part of an abbreviation, not a sentence end), which
    # used to spawn a fake "Net Mvc" section every time it appeared in
    # technical content.
    heading_pattern = re.compile(
        r"(?P<sep>(?:\n|(?<=[a-z\s])[.!?:](?=\s|[A-Z])))"
        r"(?P<h>[A-Z][A-Z&/\-()]{2,}(?:\s+[A-Z][A-Z&/\-()]{2,}){1,7})"
        r"(?![A-Za-z0-9])"
    )

    def _insert_heading_boundary(match: re.Match[str]) -> str:
        sep = match.group("sep")
        heading = match.group("h").strip()
        words = heading.split()
        if len(words) < 2 or len(words) > 8:
            return match.group(0)
        if len(heading) > 90:
            return match.group(0)
        return f"{sep}\n{heading}\n"

    value = heading_pattern.sub(_insert_heading_boundary, value)
    value = re.sub(r"[ \t]{2,}", " ", value)
    value = re.sub(r"\n{3,}", "\n\n", value)
    return value.strip()


def _split_document_by_sections(doc: LCDocument) -> list[LCDocument]:
    """Split a document into per-section segments using the section_detection pipeline.

    Uses the same heading detection + classifier that the rest of the
    pipeline relies on — no duplicate heuristics.  Each detected heading
    starts a new segment; text before the first heading is kept in a
    segment labeled by whatever upstream metadata provided (or "main").
    """
    from app.ingest.section_detection.pipeline import detect_sections

    content = str(getattr(doc, "page_content", "") or "")
    if not content.strip():
        return []

    detections = detect_sections(content)
    if not detections:
        # No headings detected — return the whole doc as one segment.
        return [doc]

    lines = content.splitlines()
    # Sort detections by line_index to process in document order.
    detections = sorted(detections, key=lambda d: d.line_index)

    lines = content.splitlines()
    # Build (heading_text, start_line, end_line) spans.
    spans: list[tuple[str, int, int]] = []
    default_section = str((doc.metadata or {}).get("section") or "main")

    # If there's text before the first heading, capture it.
    first_heading_line = detections[0].line_index
    if first_heading_line > 0:
        spans.append((default_section, 0, first_heading_line))

    for i, det in enumerate(detections):
        start = det.line_index
        end = detections[i + 1].line_index if i + 1 < len(detections) else len(lines)
        spans.append((det.raw_text, start, end))

    split_docs: list[LCDocument] = []
    for section_name, start, end in spans:
        segment_text = "\n".join(lines[start:end]).strip()
        # Heuristic: if a section contains only its heading (or very few chars
        # beyond the heading), skip it to reduce index noise.
        non_heading_chars = len(segment_text) - len(str(section_name or "").strip())
        if non_heading_chars <= 10:  # Allow for small noise/newlines
            continue
        
        metadata = dict(doc.metadata or {})
        section_clean = _clean_section_text(section_name)
        if section_clean:
            metadata["section"] = section_clean
        split_docs.append(LCDocument(page_content=segment_text, metadata=metadata))

    return split_docs or [doc]


def _prepare_documents_for_indexing(
    docs: list, splitter: RecursiveCharacterTextSplitter
) -> list:
    excel_docs = []
    other_docs = []
    for doc in docs:
        if isinstance(getattr(doc, "page_content", None), str):
            doc.page_content = _normalize_ocr_text(doc.page_content)
            
        if doc.metadata.get("file_type") in {"excel", "csv"}:
            excel_docs.append(doc)
        else:
            other_docs.extend(_split_document_by_sections(doc))
    split_docs = splitter.split_documents(other_docs) if other_docs else []
    return excel_docs + split_docs


def _estimate_text_tokens(text: str) -> int:
    if not isinstance(text, str):
        return 0
    normalized = " ".join(text.split())
    if not normalized:
        return 0
    return max(1, (len(normalized) + 3) // 4)


def _estimate_embedding_tokens(docs: list) -> int:
    total = 0
    for doc in docs:
        total += _estimate_text_tokens(getattr(doc, "page_content", ""))
    return total


def _resolve_embedding_model_name(embedding_model, usage_model) -> str:
    if usage_model:
        configured_model = getattr(usage_model, "model", None)
        if configured_model:
            return str(configured_model)
        configured_name = getattr(usage_model, "name", None)
        if configured_name:
            return str(configured_name)
    for attr in ("model", "model_name", "deployment", "deployment_name"):
        value = getattr(embedding_model, attr, None)
        if value:
            return str(value)
    return embedding_model.__class__.__name__


def _resolve_source_type(file_type: str, source: str) -> str:
    normalized_file_type = (file_type or "").lower()
    normalized_source = (source or "").lower()
    if normalized_file_type == "url" or normalized_source.startswith(("http://", "https://")):
        return "website"
    if normalized_file_type in {"csv", "excel", "xls", "xlsx"}:
        return "tabular"
    return "file"


# Detects a numbered-list entry boundary at the start of a line. Matches
# common bibliography styles: "[1]", "[12]", "1.", "12.", "1)", "12)".
# Used by `_split_list_like_text_at_entries` to keep each reference
# entry intact instead of letting RecursiveCharacterTextSplitter cut
# mid-entry. Purely structural — no language- or domain-specific tokens.
_LIST_ENTRY_BOUNDARY_RE = re.compile(r"^\s*(?:\[\d{1,4}\]|\(\d{1,4}\)|\d{1,4}[\.\)])\s+")


def _split_list_like_text_at_entries(
    text: str,
    target_chunk_size: int,
    overlap: int,
) -> list[str] | None:
    """Pack a numbered-list section (e.g. references / bibliography / FAQ /
    numbered procedure) into chunks at ENTRY boundaries.

    The default RecursiveCharacterTextSplitter cuts on paragraph/sentence
    boundaries, which fragments bibliography entries — entry [12] gets
    split across two chunks, and the second half lands in a chunk whose
    keyword text is dominated by entries [13]-[18]. BM25/dense retrieval
    then can't find entry [12] reliably, and the answer-side LLM sees an
    incomplete list. This splitter never cuts inside an entry: it packs
    consecutive entries until the next one would exceed `target_chunk_size`,
    then starts a new chunk. Each chunk holds whole entries only.

    Returns None when the text doesn't look like a numbered list (fewer
    than 5 entry markers detected), so the caller falls back to the
    default splitter for prose. The 5-entry threshold avoids false
    positives on prose that happens to contain "1." once or twice.

    Args:
        text: full section text (heading line is fine; it'll be packed
              with the first entry's chunk so retrieval keeps the section
              label visible)
        target_chunk_size: desired chunk size in characters; matches the
              default child_chunk_size so chunk geometry is consistent.
        overlap: trailing-entry overlap between consecutive chunks (in
              entries, not chars). At least 0; capped at chunk-size//4 in
              char terms to keep retrieval anchors stable.
    """
    if not text or not text.strip():
        return None

    lines = text.splitlines()
    # Identify each line that opens a new entry. Anything between two such
    # lines (exclusive of the next opener) is the entry's body.
    entry_starts: list[int] = []
    for i, line in enumerate(lines):
        if _LIST_ENTRY_BOUNDARY_RE.match(line):
            entry_starts.append(i)

    if len(entry_starts) < 5:
        return None

    # Capture any preamble (heading + intro lines) that appears before the
    # first entry. We prepend it to the FIRST chunk so retrieval keeps the
    # section label / heading attached to the entries.
    preamble = "\n".join(lines[: entry_starts[0]]).strip()

    entries: list[str] = []
    for idx, start in enumerate(entry_starts):
        end = entry_starts[idx + 1] if idx + 1 < len(entry_starts) else len(lines)
        entry_text = "\n".join(lines[start:end]).strip()
        if entry_text:
            entries.append(entry_text)

    if not entries:
        return None

    chunk_size = max(200, int(target_chunk_size))
    # Convert the requested char overlap to "trailing entries to repeat";
    # cap at 2 entries to avoid pathological duplication on very long entries.
    avg_entry_chars = max(1, sum(len(e) for e in entries) // len(entries))
    overlap_entry_count = max(0, min(2, int(max(0, overlap)) // max(1, avg_entry_chars)))

    chunks: list[str] = []
    current: list[str] = []
    current_len = 0
    pending_preamble = preamble

    def _flush() -> None:
        nonlocal current, current_len, pending_preamble
        if not current:
            return
        body = "\n".join(current).strip()
        if pending_preamble:
            body = pending_preamble + "\n" + body
            pending_preamble = ""
        if body:
            chunks.append(body)
        current = []
        current_len = 0

    for entry in entries:
        entry_len = len(entry) + 1  # +1 for the newline separator
        # Always start a new chunk if adding this entry would exceed budget.
        # Single entries longer than the budget go into a chunk by themselves
        # (we don't split inside an entry — that's the whole point).
        if current and current_len + entry_len > chunk_size:
            _flush()
            # Carry-over: prepend the last `overlap_entry_count` entries to the
            # new chunk so anchor terms (e.g. continuation of an author surname
            # in a query) survive across chunk boundaries.
            if overlap_entry_count > 0 and chunks:
                tail_entries = chunks[-1].splitlines()
                tail_starts = [
                    j for j, ln in enumerate(tail_entries)
                    if _LIST_ENTRY_BOUNDARY_RE.match(ln)
                ]
                if len(tail_starts) >= overlap_entry_count:
                    cut = tail_starts[-overlap_entry_count]
                    carry = "\n".join(tail_entries[cut:]).strip()
                    if carry:
                        current.append(carry)
                        current_len += len(carry) + 1
        current.append(entry)
        current_len += entry_len

    _flush()
    return [c for c in chunks if c.strip()] or None


def _clean_section_text(value: str | None) -> str:
    if value is None:
        return ""
    normalized = " ".join(str(value).replace("\u200b", " ").split())
    return normalized.strip(":-#=*[]() \t\r\n")


def _is_probable_section_heading(value: str | None) -> bool:
    text = _clean_section_text(value)
    if not text:
        return False
    if len(text) < 2 or len(text) > 90:
        return False
    if text.endswith("."):
        return False
    if LIKELY_BIBLIO_HEADING_RE.search(text):
        return False
    tokens = text.split()
    if len(tokens) > 12:
        return False
    punctuation_count = sum(1 for ch in text if ch in ",;()[]{}")
    digit_count = sum(1 for ch in text if ch.isdigit())
    alpha_count = sum(1 for ch in text if ch.isalpha())
    if punctuation_count > 3:
        return False
    if alpha_count == 0:
        return False
    if digit_count > 0 and (digit_count / max(1, len(text))) > 0.25:
        return False
    return True


def _heading_depth(raw_line: str) -> int:
    line = str(raw_line or "").strip()
    match = re.match(r"^(\d+(?:\.\d+)*)\s+", line)
    if not match:
        return 0
    return max(1, len(str(match.group(1)).split(".")))


def _normalize_section_label(value: str | None) -> str:
    cleaned = _clean_section_text(value)
    if not cleaned:
        return ""
    lowered = cleaned.lower()
    lowered = re.sub(r"^\d+(\.\d+)*\s*", "", lowered)
    lowered = re.sub(r"[^a-z0-9\s]+", " ", lowered)
    lowered = " ".join(lowered.split())
    return lowered[:120]


def _extract_section_from_text(text: str) -> str:
    """Return the most relevant section heading found in `text`, or "".

    Backwards-compatible string-only return. The actual heuristic +
    embedding-classifier pipeline lives in app/ingest/section_detection/.
    Callers that need confidence info should use the pipeline directly via
    `from app.ingest.section_detection import detect_sections, was_last_classification_confident`.
    """
    if not text:
        return ""
    # Late import: section_detection eagerly loads the embedding model on
    # first classify(), which is fine inside ingest workers but should not
    # happen at module-import time for callers that never extract sections.
    from app.ingest.section_detection import detect_primary_section
    return detect_primary_section(text)


def _resolve_section(metadata: dict, page_content: str = "") -> str:
    section = metadata.get("section")
    if section:
        resolved = _clean_section_text(str(section))
        if resolved and not PAGE_MARKER_RE.match(resolved) and _is_probable_section_heading(resolved):
            return resolved
    text_section = _extract_section_from_text(page_content)
    if text_section:
        return text_section
    summary_type = metadata.get("summary_type")
    if summary_type:
        return f"summary:{summary_type}"
    sheet_name = metadata.get("sheet_name")
    row_index = metadata.get("row_index")
    if sheet_name and row_index is not None:
        return f"{sheet_name}:row_{row_index}"
    if sheet_name:
        return str(sheet_name)
    page_title = metadata.get("page_title") or metadata.get("title")
    if page_title:
        title_section = str(page_title)
        if _is_probable_section_heading(title_section):
            return title_section
    return "main"


def _resolve_content_type(metadata: dict) -> str:
    if metadata.get("summary_type"):
        return "summary"
    file_type = str(metadata.get("file_type") or "").lower()
    source_type = str(metadata.get("source_type") or "").lower()
    if file_type in {"csv", "excel", "xls", "xlsx"}:
        return "table"
    if file_type == "url" or source_type == "website":
        return "webpage"
    return "text"


def _apply_chunk_metadata(
    docs: list,
    document_id: str,
    user_id: str,
    batch_id: str,
    indexed_at: str,
    embedding_model_name: str,
    default_file_name: str,
    default_file_type: str,
    parser_version: str = "v1",
    metadata_schema_version: str = "v1",
    sparse_schema_version: str = "v1",
    retrieval_policy_version: str = "v1",
) -> None:
    chunk_ids: list[str] = []
    for doc in docs:
        metadata = doc.metadata if isinstance(doc.metadata, dict) else {}
        doc.metadata = metadata
        raw_chunk_id = metadata.get("chunk_id")
        chunk_id = str(raw_chunk_id).strip() if raw_chunk_id is not None else ""
        if not chunk_id:
            chunk_id = str(uuid.uuid4())
        chunk_ids.append(chunk_id)
    total_chunks = len(docs)
    for index, doc in enumerate(docs, start=1):
        metadata = doc.metadata
        source = str(metadata.get("source") or "")
        file_type = str(metadata.get("file_type") or default_file_type)
        metadata.setdefault("source", source)
        metadata.setdefault("file_name", default_file_name)
        metadata.setdefault("file_type", default_file_type)
        metadata.setdefault("file_id", document_id)
        metadata.setdefault("tenant_id", user_id)
        metadata["document_id"] = document_id
        metadata["user_id"] = user_id
        # document_title carries the human-facing filename into chunk metadata so
        # retrievers can match queries like "Amin Sharif mother tongue" without
        # needing a runtime JOIN to documents.file_name. Filename wins over any
        # parser-derived title that may be generic (e.g. "main").
        metadata["document_title"] = default_file_name or metadata.get("title") or ""
        metadata["index_batch_id"] = batch_id
        metadata["staging"] = True
        metadata["chunk_id"] = chunk_ids[index - 1]
        metadata["source_type"] = str(metadata.get("source_type") or _resolve_source_type(file_type, source))
        metadata["chunk_index"] = index
        metadata["prev_chunk"] = chunk_ids[index - 2] if index > 1 else ""
        metadata["next_chunk"] = chunk_ids[index] if index < total_chunks else ""
        metadata["section"] = _resolve_section(metadata, getattr(doc, "page_content", ""))
        metadata["section_normalized"] = _normalize_section_label(metadata.get("section"))
        metadata["content_type"] = _resolve_content_type(metadata)
        metadata["token_count"] = _estimate_text_tokens(getattr(doc, "page_content", ""))
        metadata["embedding_model"] = embedding_model_name
        metadata["embedding_version"] = embedding_model_name
        metadata["parser_version"] = parser_version
        metadata["metadata_schema_version"] = metadata_schema_version
        metadata["sparse_schema_version"] = sparse_schema_version
        metadata["retrieval_policy_version"] = retrieval_policy_version
        metadata["dense_asset_ready"] = True
        metadata["sparse_asset_ready"] = True
        metadata["answer_unit"] = "child"
        metadata["canonical_locator"] = str(
            metadata.get("section_path")
            or metadata.get("section")
            or metadata.get("page")
            or metadata.get("sheet_name")
            or f"chunk:{index}"
        )
        metadata["canonical_locator_v2"] = {
            "document_id": document_id,
            "chunk_index": index,
            "section_path": str(metadata.get("section_path") or metadata.get("section") or ""),
            "page": metadata.get("page"),
            "sheet_name": metadata.get("sheet_name"),
            "row_index": metadata.get("row_index"),
            "source_offset_start": metadata.get("offset_start"),
            "source_offset_end": metadata.get("offset_end"),
        }
        metadata["indexed_at"] = indexed_at
        apply_metadata_hierarchy(metadata, level="chunk")


def _resolve_embedding_usage_model(db):
    setting = (
        db.execute(select(Setting).order_by(desc(Setting.created_at)).limit(1))
        .scalars()
        .first()
    )
    if not setting or not isinstance(setting.model_config, dict):
        return None
    model_id = setting.model_config.get("embedding_model_id")
    if not isinstance(model_id, str) or not model_id.strip():
        return None
    model = (
        db.execute(select(LLMModel).where(LLMModel.id == model_id))
        .scalars()
        .first()
    )
    if not model:
        return None
    if model.model_type and model.model_type.lower() != "embedding":
        return None
    return model


def _log_embedding_usage(
    db,
    request_type: str,
    user_id: str,
    thread_id: str,
    run_id: str,
    prompt_tokens: int,
) -> None:
    model = _resolve_embedding_usage_model(db)
    if not model or not model.provider_id:
        return
    cost = None
    if model.input_cost is not None:
        cost = (prompt_tokens * model.input_cost) / 1_000_000
    usage_entry = UsageLog(
        user_id=user_id,
        thread_id=thread_id,
        run_id=run_id,
        provider_id=model.provider_id,
        model_id=model.id,
        request_type=request_type,
        prompt_tokens=prompt_tokens,
        completion_tokens=0,
        total_tokens=prompt_tokens,
        cost=cost,
    )
    db.add(usage_entry)
    db.commit()


def _content_digest(value: str) -> str:
    return hashlib.sha256(value.encode("utf-8")).hexdigest()


def _compute_child_simhash(text: str) -> int | None:
    try:
        from app.services.dedup_service import compute_simhash
        return compute_simhash(text)
    except Exception:
        return None


# Pipeline version: BUMP when ingest CODE changes in a way that should
# invalidate previously computed parents/children for the same source file.
# Mixed into the content fingerprint below — when this changes, every
# document's fingerprint also changes, so the dedup short-circuit
# stops firing and reindex creates a fresh document_version.
#
# History:
#   v1: pre-2026-04-25 (original)
#   v2: 2026-04-25  Patch B (file_name as title), Patch C (PDF
#                   chunk_size 260->900), embedding-based section
#                   detection pipeline (replaces hardcoded whitelist),
#                   section-content cleanup (strip pre-heading
#                   author block + trailing footnote/conference noise),
#   v3: 2026-05-05  Dynamic section classifier: structural signals
#                   (surface_kind + isolation_score) are now the primary
#                   acceptance gate instead of prototype cosine matching.
#                   Headings no longer need a predefined prototype entry.
_PIPELINE_VERSION = "v3"


def _document_checksums(docs: list) -> tuple[str, str]:
    material = "\n".join((getattr(item, "page_content", "") or "").strip() for item in docs)
    checksum = _content_digest(material)
    # Fingerprint mixes pipeline_version so a code change to ingest logic
    # invalidates dedup. Without this salt, the indexer short-circuits and
    # never re-runs new code on existing files (the bug we hit when trying
    # to repair Attention.pdf via reindex).
    fingerprint = _content_digest(f"{_PIPELINE_VERSION}::{len(docs)}::{checksum}")
    return checksum, fingerprint


def _record_artifact(
    db,
    tenant_id: str,
    document_id: str,
    job_id: str,
    stage: str,
    artifact_type: str,
    object_uri: str,
    checksum_sha256: str | None = None,
    metadata_json: dict | None = None,
    document_version_id: str | None = None,
    manifest_format: str | None = None,
    payload_bytes: int | None = None,
) -> None:
    db.add(
        IngestionArtifact(
            tenant_id=tenant_id,
            document_id=document_id,
            document_version_id=document_version_id,
            indexing_job_id=job_id,
            artifact_stage=stage,
            artifact_type=artifact_type,
            object_uri=object_uri,
            manifest_format=manifest_format,
            payload_bytes=payload_bytes,
            checksum_sha256=checksum_sha256,
            metadata_json=metadata_json or {},
        )
    )
    db.commit()


def _write_stage_object(
    tenant_id: str,
    document_id: str,
    stage: str,
    suffix: str,
    payload_text: str,
) -> str:
    settings = get_settings()
    root = Path(settings.FILE_UPLOAD_DIR or "storage")
    target_dir = root / "artifacts" / tenant_id / document_id / stage
    target_dir.mkdir(parents=True, exist_ok=True)
    target_path = target_dir / suffix
    target_path.write_text(payload_text, encoding="utf-8")
    return str(target_path)


def _read_stage_object(object_uri: str) -> str:
    path = Path(str(object_uri or ""))
    if not path.exists() or not path.is_file():
        return ""
    try:
        return path.read_text(encoding="utf-8")
    except Exception:
        return ""


def _write_json_manifest(
    tenant_id: str,
    document_id: str,
    stage: str,
    suffix: str,
    payload: dict,
) -> tuple[str, str, int]:
    raw = json.dumps(payload, ensure_ascii=False, default=str)
    object_uri = _write_stage_object(
        tenant_id=tenant_id,
        document_id=document_id,
        stage=stage,
        suffix=suffix,
        payload_text=raw,
    )
    return object_uri, _content_digest(raw), len(raw.encode("utf-8"))


def _load_vector_ids_from_manifest(artifact: IngestionArtifact | None) -> list[str]:
    if artifact is None:
        return []
    payload = _read_stage_object(str(artifact.object_uri or ""))
    if not payload.strip():
        return []
    try:
        parsed = json.loads(payload)
    except Exception:
        return []
    if not isinstance(parsed, dict):
        return []
    raw_ids = parsed.get("ids")
    if not isinstance(raw_ids, list):
        return []
    return [str(item) for item in raw_ids if str(item)]


def _dense_revision_id(document_id: str, document_version_id: str) -> str:
    return f"dense:{document_id}:{document_version_id}"


def _sparse_revision_id(document_id: str, document_version_id: str) -> str:
    return f"sparse:{document_id}:{document_version_id}"


def _activate_corpus_revision(
    db,
    document,
    document_version: DocumentVersion,
    vector_repo,
) -> tuple[str, str]:
    dense_revision = _dense_revision_id(document.id, document_version.id)
    sparse_revision = _sparse_revision_id(document.id, document_version.id)
    metadata = {
        "document_id": document.id,
        "document_version_id": document_version.id,
        "embedding_model_name": str(document_version.embedding_model_name or ""),
        "embedding_version": str(document_version.embedding_version or ""),
        "parser_version": str(document_version.parser_version or ""),
        "metadata_schema_version": str(document_version.metadata_schema_version or ""),
        "sparse_schema_version": str(document_version.sparse_schema_version or ""),
        "retrieval_policy_version": str(document_version.retrieval_policy_version or ""),
        "parent_count": int(document_version.parent_count or 0),
        "child_count": int(document_version.child_count or 0),
        "activated_at": datetime.utcnow().isoformat(),
    }
    previous = vector_repo.get_active_revision(document.user_id)
    if isinstance(previous, dict):
        metadata["previous_dense_revision"] = previous.get("dense_revision")
        metadata["previous_sparse_revision"] = previous.get("sparse_revision")
    vector_repo.set_active_revision(
        tenant_id=document.user_id,
        dense_revision=dense_revision,
        sparse_revision=sparse_revision,
        metadata=metadata,
    )
    revision_manifest_uri, revision_checksum, revision_bytes = _write_json_manifest(
        tenant_id=document.user_id,
        document_id=document.id,
        stage="promotion",
        suffix=f"{document_version.id}_active_revision.json",
        payload={
            "tenant_id": document.user_id,
            "document_id": document.id,
            "document_version_id": document_version.id,
            "dense_revision": dense_revision,
            "sparse_revision": sparse_revision,
            "metadata": metadata,
        },
    )
    _record_artifact(
        db=db,
        tenant_id=document.user_id,
        document_id=document.id,
        job_id=str(document_version.ingestion_job_id or "system"),
        stage="promotion",
        artifact_type="active_corpus_revision",
        object_uri=revision_manifest_uri,
        checksum_sha256=revision_checksum,
        metadata_json={"dense_revision": dense_revision, "sparse_revision": sparse_revision},
        document_version_id=document_version.id,
        manifest_format="json",
        payload_bytes=revision_bytes,
    )
    return dense_revision, sparse_revision


def _load_documents_from_stage_artifact(
    db,
    tenant_id: str,
    document_id: str,
    job_id: str,
    stage: str,
) -> list[LCDocument]:
    artifact = (
        db.execute(
            select(IngestionArtifact)
            .where(
                IngestionArtifact.tenant_id == tenant_id,
                IngestionArtifact.document_id == document_id,
                IngestionArtifact.indexing_job_id == job_id,
                IngestionArtifact.artifact_stage == stage,
            )
            .order_by(IngestionArtifact.created_at.desc())
            .limit(1)
        )
        .scalars()
        .first()
    )
    if artifact is None:
        return []
    payload = _read_stage_object(str(artifact.object_uri or ""))
    if not payload.strip():
        return []
    chunks = [part.strip() for part in payload.split("\n\n") if part and part.strip()]
    return [LCDocument(page_content=chunk, metadata={}) for chunk in chunks]


def _delta_partition_children(
    parent_rows: list[dict],
    child_docs: list,
    child_rows: list[dict],
    prev_version,
    db,
    vector_repo,
    logger=None,
) -> tuple[list, list[tuple[str, str, dict]]]:
    """Split child_docs into (embed_docs, reuse_map) for section-level delta re-indexing.

    For each parent whose content_fingerprint matches the previous promoted
    version, we skip calling the embedding API and instead clone the existing
    pgvector rows with updated metadata. Parents with a new/changed fingerprint
    are embedded normally.

    Returns:
        embed_docs  — LCDocument list that needs fresh embedding
        reuse_map   — list of (old_chunk_id, new_doc_text, new_metadata) to clone
    """
    log = logger or logging.getLogger(__name__)
    if prev_version is None or not hasattr(vector_repo, "clone_embeddings"):
        return child_docs, []

    # Load old parent fingerprints for the previous promoted version.
    try:
        old_parents = (
            db.execute(
                select(ParentNode).where(
                    ParentNode.document_version_id == prev_version.id,
                    ParentNode.content_fingerprint.isnot(None),
                )
            )
            .scalars()
            .all()
        )
    except Exception as exc:
        log.warning("delta.partition failed to load old parents: %s", exc)
        return child_docs, []

    if not old_parents:
        return child_docs, []

    # Map fingerprint → old parent_id (first match wins; duplicates are fine
    # since identical parents produce identical children).
    old_fp_to_parent_id: dict[str, str] = {
        p.content_fingerprint: p.parent_id
        for p in old_parents
        if p.content_fingerprint
    }

    # Load old child_nodes for the previous version so we can find chunk_ids.
    try:
        old_children = (
            db.execute(
                select(ChildNode).where(
                    ChildNode.document_version_id == prev_version.id,
                )
            )
            .scalars()
            .all()
        )
    except Exception as exc:
        log.warning("delta.partition failed to load old children: %s", exc)
        return child_docs, []

    # Map old parent_id → list of (chunk_id, body_text) in child order.
    old_parent_to_chunks: dict[str, list[tuple[str, str]]] = {}
    for ch in old_children:
        pid = (ch.metadata_json or {}).get("parent_id") or ch.parent_id
        chunk_id = (ch.metadata_json or {}).get("chunk_id") or ch.child_id
        body = ch.body_text or ""
        old_parent_to_chunks.setdefault(str(pid), []).append((str(chunk_id), body))

    # Determine which new parents are unchanged and which child_docs to skip.
    unchanged_parent_ids: set[str] = set()
    for pr in parent_rows:
        fp = pr.get("content_fingerprint")
        if fp and fp in old_fp_to_parent_id:
            unchanged_parent_ids.add(pr["parent_id"])

    if not unchanged_parent_ids:
        return child_docs, []

    embed_docs = []
    reuse_map: list[tuple[str, str, dict]] = []
    for doc in child_docs:
        meta = doc.metadata or {}
        parent_id = str(meta.get("parent_id") or "")
        if parent_id not in unchanged_parent_ids:
            embed_docs.append(doc)
            continue
        # Find the matching old chunk_id by position within parent.
        chunk_idx = int(meta.get("child_index_within_parent") or 1) - 1
        old_pid = old_fp_to_parent_id.get(
            next(
                (pr["content_fingerprint"] for pr in parent_rows if pr["parent_id"] == parent_id),
                None,
            ) or ""
        )
        old_chunks = old_parent_to_chunks.get(old_pid or "", [])
        if chunk_idx < len(old_chunks):
            old_chunk_id, _ = old_chunks[chunk_idx]
            reuse_map.append((old_chunk_id, doc.page_content, meta))
        else:
            # Chunk count changed within an otherwise-identical parent — embed.
            embed_docs.append(doc)

    reused = len(reuse_map)
    fresh = len(embed_docs)
    log.info("delta.partition reused=%d fresh=%d total=%d", reused, fresh, reused + fresh)
    return embed_docs, reuse_map


def _retrieval_sanity_check(parent_rows: list[dict], child_rows: list[dict]) -> tuple[bool, str]:
    if not parent_rows or not child_rows:
        return False, "retrieval_sanity_missing_rows"
    section_set = {
        str((row.get("metadata_json") or {}).get("section_path") or "").strip()
        for row in child_rows
        if isinstance(row, dict)
    }
    section_set = {value for value in section_set if value}
    if not section_set:
        return False, "retrieval_sanity_missing_sections"
    return True, "retrieval_sanity_passed"


class IndexingCancelled(Exception):
    """Raised when a cancellation flag is observed at a stage boundary.

    Treated specially by the outer retry loop: do NOT roll the job back
    into "failed", do NOT increment attempts, do NOT trigger backoff.
    The job's status is moved to "cancelled" via the same fresh-session
    pattern as the failure path.
    """


def _check_cancellation(job_id: str) -> None:
    """Raise IndexingCancelled if the cancellation flag is set for `job_id`.

    The cancel flag lives in `runtime_state_store` (Redis with in-memory
    fallback). We reuse the chat-run cancel primitive — an ingest job is
    semantically a "run" from the cancel API's point of view; UUID
    collision between job_id and chat run_id is vanishingly unlikely.
    Read failures (Redis down) are swallowed so the worker keeps making
    progress on the optimistic case rather than refusing to run.
    """
    try:
        if runtime_state_store.is_run_cancel_requested(str(job_id)):
            raise IndexingCancelled(f"cancellation requested for job {job_id}")
    except IndexingCancelled:
        raise
    except Exception:
        # Best-effort. Don't let a cache hiccup stop a healthy ingest.
        logger.debug("indexing.cancel_check_failed", exc_info=True)


_STAGE_ENTRY_TS: dict[str, float] = {}


def _set_job_stage(job_repo: IndexingJobRepository, job, stage: str) -> None:
    # Stage boundaries are the natural cancellation checkpoints. We avoid
    # checking inside hot inner loops so a half-stage doesn't get torn
    # mid-write — that's worse than letting the current stage finish.
    _check_cancellation(job.id)
    # M3: emit a timing sample for the previous stage as we leave it.
    job_id = str(getattr(job, "id", "") or "")
    prev_stage = str(getattr(job, "current_stage", "") or "")
    entry_key = f"{job_id}:{prev_stage}"
    started_at = _STAGE_ENTRY_TS.pop(entry_key, None)
    if started_at is not None and prev_stage and prev_stage != stage:
        try:
            from app.core.metrics import worker_stage_duration, worker_stage_outcome

            elapsed = max(0.0, time.time() - started_at)
            worker_stage_duration.labels(stage=prev_stage, outcome="ok").observe(elapsed)
            worker_stage_outcome.labels(stage=prev_stage, outcome="ok").inc()
        except Exception:
            logger.debug("indexing.metrics.failed", exc_info=True)
    _STAGE_ENTRY_TS[f"{job_id}:{stage}"] = time.time()
    job_repo.set_stage(job, stage=stage, commit=True)


def _stage_completion_states(job) -> dict[str, dict]:
    """Return a mutable dict view of `job.stage_completion_states`.

    Treats NULL as empty so callers don't need to None-check on every
    write. Returning a fresh dict (not the live JSONB attribute) avoids
    accidental mutation that SQLAlchemy wouldn't see as a change.
    """
    raw = getattr(job, "stage_completion_states", None) or {}
    if isinstance(raw, dict):
        return {str(k): dict(v) if isinstance(v, dict) else {} for k, v in raw.items()}
    return {}


def _mark_stage_completed(
    job_repo: IndexingJobRepository,
    job,
    stage: str,
    fingerprint: str | None,
) -> None:
    """M11: record that `stage` finished with the given source fingerprint.

    Persists into `indexing_jobs.stage_completion_states`. Subsequent
    retries can call `_stage_already_completed(job, stage, fingerprint)`
    and skip the stage when the fingerprints match. Mismatch (e.g. the
    user re-uploaded the source file) treats the prior completion as
    stale and re-runs.
    """
    states = _stage_completion_states(job)
    states[str(stage)] = {
        "completed_at": datetime.utcnow().isoformat(),
        "fingerprint": str(fingerprint or ""),
    }
    job.stage_completion_states = states
    try:
        job_repo.update(job)
    except Exception:
        # Best-effort: a failure to persist the marker should not abort
        # the indexing job. Worst case the stage re-runs on retry, which
        # is the pre-M11 behavior.
        logger.warning(
            "indexing.stage_completion.persist_failed job_id=%s stage=%s",
            getattr(job, "id", None),
            stage,
            exc_info=True,
        )


def _stage_already_completed(job, stage: str, fingerprint: str | None) -> bool:
    states = _stage_completion_states(job)
    entry = states.get(str(stage))
    if not isinstance(entry, dict):
        return False
    recorded = str(entry.get("fingerprint") or "")
    if not recorded or not fingerprint:
        # Record without a fingerprint can't be safely reused — different
        # source state could yield identical artifacts. Re-run for safety.
        return False
    return recorded == str(fingerprint)


def _advance_start_stage_from_completion(job, start_stage: str) -> str:
    """If `stage_completion_states` shows later stages already finished for
    the source fingerprint we last persisted, advance `start_stage`
    past them. Falls back to the supplied `start_stage` when the job
    has no recorded fingerprint or no matching completion entries.

    This is the "honor it" half of M11 — `_mark_stage_completed` writes
    the ledger; this reads it on restart so the worker doesn't redo
    expensive stages just because `resume_from_stage` wasn't updated
    before the previous crash.
    """
    fingerprint = str(getattr(job, "source_fingerprint", "") or "")
    if not fingerprint:
        return start_stage
    states = _stage_completion_states(job)
    if not states:
        return start_stage
    candidate_rank = _stage_rank(start_stage)
    for stage_name in INGESTION_STAGES:
        entry = states.get(stage_name)
        if not isinstance(entry, dict):
            continue
        if str(entry.get("fingerprint") or "") != fingerprint:
            continue
        completed_rank = _stage_rank(stage_name)
        # Resume at the stage AFTER the highest-ranked completion record.
        next_rank = completed_rank + 1
        if next_rank < len(INGESTION_STAGES) and next_rank > candidate_rank:
            candidate_rank = next_rank
    return INGESTION_STAGES[candidate_rank] if candidate_rank < len(INGESTION_STAGES) else start_stage


def _defer_when_tenant_overloaded(db, job, settings, worker_lease_owner: str) -> bool:
    tenant_id = str(job.tenant_id or "").strip()
    if not tenant_id:
        return False
    max_concurrent = int(
        getattr(settings, "ENTERPRISE_INGEST_MAX_CONCURRENT_JOBS_PER_TENANT", 4) or 4
    )
    if max_concurrent <= 0:
        return False
    running_jobs = (
        db.execute(
            select(func.count(IndexingJob.id)).where(
                IndexingJob.tenant_id == tenant_id,
                IndexingJob.status == "running",
                IndexingJob.id != job.id,
            )
        ).scalar_one()
        or 0
    )
    if int(running_jobs) < max_concurrent:
        return False
    now = datetime.utcnow()
    retry_after_seconds = min(30, max(5, int(getattr(settings, "ENTERPRISE_JOB_HEARTBEAT_SECONDS", 30) or 30)))
    job.status = "pending"
    job.retry_after_at = now + timedelta(seconds=retry_after_seconds)
    job.last_error_code = "backpressure_deferred"
    # Release lease so another worker can pick it later when capacity is available.
    if str(job.lease_owner or "") == str(worker_lease_owner):
        job.lease_owner = None
        job.lease_expires_at = None
    db.add(job)
    db.commit()
    logger.info(
        "indexing.backpressure.defer tenant_id=%s job_id=%s running_jobs=%s max_concurrent=%s",
        tenant_id,
        job.id,
        int(running_jobs),
        max_concurrent,
    )
    return True


def _validation_gate(
    parent_rows: list[dict],
    child_rows: list[dict],
    child_docs: list[LCDocument],
    stored_vector_count: int,
    required_artifact_types: set[str],
    acl_required: bool = True,
) -> tuple[bool, str]:
    if not parent_rows:
        return False, "missing_parent_rows"
    if not child_rows:
        return False, "missing_child_rows"
    # Near-duplicate suppressed rows are in child_rows (for audit) but not in
    # child_docs (they were filtered out before embedding). Only count active ones.
    active_child_count = sum(
        1 for r in child_rows
        if not (r.get("metadata_json") or {}).get("is_near_duplicate")
    )
    if len(child_docs) != active_child_count:
        return False, "child_row_mismatch"
    if int(stored_vector_count) != len(child_docs):
        return False, "vector_count_mismatch"
    required = {"raw_object", "normalized_object", "extracted_text", "parent_child_rows", "vector_ids"}
    if not required.issubset(required_artifact_types):
        return False, "artifact_incomplete"
    for row in child_rows:
        metadata = row.get("metadata_json") if isinstance(row, dict) else None
        if not isinstance(metadata, dict):
            return False, "child_metadata_missing"
        if not metadata.get("tenant_id") or not metadata.get("document_version_id"):
            return False, "child_metadata_incomplete"
        if acl_required and not metadata.get("acl_tags"):
            return False, "acl_missing"
    sanity_ok, sanity_reason = _retrieval_sanity_check(parent_rows, child_rows)
    if not sanity_ok:
        return False, sanity_reason
    return True, "validated"


def _stage_rank(stage: str) -> int:
    try:
        return INGESTION_STAGES.index(stage)
    except ValueError:
        return 0


def _reindex_required_by_policy(
    promoted_version: DocumentVersion | None,
    embedding_model_name: str,
    parser_version: str,
    metadata_schema_version: str,
    sparse_schema_version: str,
    retrieval_policy_version: str,
) -> bool:
    if promoted_version is None:
        return True
    checks = (
        str(promoted_version.embedding_version or "") == str(embedding_model_name or ""),
        str(promoted_version.parser_version or "") == str(parser_version or ""),
        str(promoted_version.metadata_schema_version or "") == str(metadata_schema_version or ""),
        str(promoted_version.sparse_schema_version or "") == str(sparse_schema_version or ""),
        str(promoted_version.retrieval_policy_version or "") == str(retrieval_policy_version or ""),
    )
    return not all(checks)


def _schema_compatibility_state(
    promoted_version: DocumentVersion | None,
    parser_version: str,
    metadata_schema_version: str,
    sparse_schema_version: str,
) -> str:
    if promoted_version is None:
        return "compatible"
    if str(promoted_version.parser_version or "") != str(parser_version or ""):
        return "requires_migration"
    if str(promoted_version.metadata_schema_version or "") != str(metadata_schema_version or ""):
        return "requires_migration"
    if str(promoted_version.sparse_schema_version or "") != str(sparse_schema_version or ""):
        return "requires_migration"
    return "compatible"


def _next_document_version_no(db, document_id: str) -> int:
    latest = (
        db.execute(
            select(func.max(DocumentVersion.version_no)).where(DocumentVersion.document_id == document_id)
        )
        .scalar_one()
    )
    return int(latest or 0) + 1


def _build_parent_docs_from_hierarchy(
    source_docs: list[LCDocument],
    parent_chunk_size: int,
    parent_chunk_overlap: int,
) -> list[LCDocument]:
    """M10: produce one synthetic "parent doc" per detected leaf section.

    Concatenates the source `docs` (loader output, before any chunking),
    runs `build_hierarchy()`, and emits one LCDocument per LEAF section
    (sections with no children — those are the ones whose bodies hold
    the actual prose). Each parent inherits metadata from the source doc
    that contained its first line so file_name/file_type/source survive.

    Returns a list of LCDocuments shaped exactly like what the existing
    `_build_parent_child_documents` expects, so the rest of the pipeline
    (child splitting, ACL tagging, fingerprinting) is unchanged.

    Falls back to the source docs themselves when:
      * `build_hierarchy()` returns no sections (unstructured corpus),
      * total parent count is too small/large to be plausible.
    The fallback caller still runs the legacy splitter, so the caller
    doesn't need to special-case this.
    """
    from app.ingest.section_detection import (
        build_hierarchy,
        clean_section_content,
        section_text as hierarchy_section_text,
    )

    if not source_docs:
        return []

    # Full text + line offsets so we can map a section's [start_line, end_line)
    # back to the source doc that contributed those lines (for metadata).
    full_text_parts: list[str] = []
    line_to_source: list[int] = []  # index into source_docs per line
    for source_index, doc in enumerate(source_docs):
        body = str(getattr(doc, "page_content", "") or "")
        if not body:
            continue
        if full_text_parts:
            full_text_parts.append("\n")
            line_to_source.append(source_index)
        for line in body.splitlines() or [""]:
            full_text_parts.append(line + "\n")
            line_to_source.append(source_index)
    full_text = "".join(full_text_parts).rstrip("\n")
    if not full_text.strip():
        return []

    sections = build_hierarchy(full_text)
    if not sections:
        return []

    # Emit every detected section, parents AND leaves. Each section's body
    # is `[start_line, next_heading_line)` regardless of depth (see
    # build_hierarchy), so parents do NOT duplicate their children's text —
    # a parent's body is just the intro paragraph between its heading and
    # its first child. Leaves-only filtering silently dropped those intros
    # (e.g. the "Most competitive neural sequence transduction models..."
    # paragraph that lives directly under "3 Model Architecture", or the
    # "An attention function can be described as..." paragraph under
    # "3.2 Attention").
    parent_docs: list[LCDocument] = []
    full_lines = full_text.splitlines()

    # Preamble: text BEFORE the first detected heading (e.g. title-page
    # content, abstracts in papers that don't label "Abstract" as a heading).
    # build_hierarchy starts each section at its heading line, so anything
    # above the first section.start_line would otherwise be dropped on the
    # floor.
    first_start = min(int(sec.start_line) for sec in sections)
    if first_start > 0:
        preamble = "\n".join(full_lines[:first_start]).strip()
        if preamble and len(preamble) >= 40:
            seed = source_docs[max(0, min(line_to_source[0] if line_to_source else 0, len(source_docs) - 1))]
            seed_metadata = dict(getattr(seed, "metadata", None) or {})
            seed_metadata.setdefault("section", "preamble")
            parent_docs.append(LCDocument(page_content=preamble, metadata=seed_metadata))

    for sec in sections:
        body = hierarchy_section_text(full_text, sec)
        if not body or not body.strip():
            continue
        cleaned = clean_section_content(
            body,
            raw_heading=sec.raw_heading,
            canonical_label=sec.canonical_label,
        )
        if cleaned and cleaned.strip():
            body = cleaned

        stripped = body.strip()
        # Drop only heading-only sections (no body text under the heading).
        # Computed dynamically so it survives no matter how the heading was
        # formatted: if the body equals the heading line itself (or has
        # nothing beyond it after stripping), skip — there's no content to
        # index. We deliberately do NOT apply a fixed character cutoff,
        # because short but real paragraphs (figure/table caption blocks,
        # one-line definitions) carry answers we want retrievable.
        non_heading_chars = len(stripped) - len(str(sec.raw_heading or "").strip())
        if non_heading_chars <= 0:
            continue

        # Inherit metadata from the source doc that contained the heading line.
        seed_index = line_to_source[sec.start_line] if sec.start_line < len(line_to_source) else 0
        seed = source_docs[max(0, min(seed_index, len(source_docs) - 1))]
        seed_metadata = dict(getattr(seed, "metadata", None) or {})
        seed_metadata.setdefault("section", sec.canonical_label or sec.raw_heading or "main")

        parent_docs.append(LCDocument(page_content=body, metadata=seed_metadata))

    # Plausibility guard: if hierarchy produced exactly one giant parent and
    # it's bigger than ~5x the configured parent budget, the document is
    # probably unstructured prose; fall back to the splitter.
    if len(parent_docs) <= 1 and full_text and len(full_text) > 5 * max(1, parent_chunk_size):
        return []

    return parent_docs


def _build_parent_child_documents(
    parent_docs: list,
    document_id: str,
    user_id: str,
    document_version_id: str,
    child_chunk_size: int,
    child_chunk_overlap: int,
    document_file_name: str = "",
) -> tuple[list[dict], list[LCDocument], list[dict]]:
    parent_rows: list[dict] = []
    child_docs: list[LCDocument] = []
    child_rows: list[dict] = []
    global_child_index = 0
    current_section = "main"

    def _build_keyword_text(metadata: dict, sec_path: str, chunk_preview: str = "") -> str:
        parts = [
            str(metadata.get("title") or ""),
            str(metadata.get("file_name") or ""),
            str(sec_path),
            str(metadata.get("category") or ""),
            str(metadata.get("source_type") or ""),
        ]
        # Include start/end content so sparse retrieval can match short identifiers
        # whether they appear early or late in the chunk.
        if chunk_preview:
            preview = chunk_preview[:500].replace("\n", " ").strip()
            if len(chunk_preview) > 700:
                end_snippet = chunk_preview[-200:].replace("\n", " ").strip()
                preview = preview + " " + end_snippet
            parts.append(preview)
        return " ".join(filter(None, parts)).strip()

    child_splitter = RecursiveCharacterTextSplitter(
        chunk_size=max(100, child_chunk_size),
        chunk_overlap=max(0, min(child_chunk_overlap, child_chunk_size // 2)),
    )
    for parent_index, parent_doc in enumerate(parent_docs, start=1):
        parent_id = f"{document_version_id}:p:{parent_index}"
        parent_metadata = dict(parent_doc.metadata or {})
        parent_metadata["parent_id"] = parent_id
        parent_metadata["document_version_id"] = document_version_id
        parent_metadata["parent_index"] = parent_index
        acl_tags = parent_metadata.get("acl_tags")
        if isinstance(acl_tags, list):
            normalized_acl_tags = [str(item).strip() for item in acl_tags if str(item).strip()]
        else:
            normalized_acl_tags = []
        if not normalized_acl_tags:
            normalized_acl_tags = [f"user:{user_id}", f"tenant:{user_id}"]
        parent_metadata["acl_tags"] = normalized_acl_tags
        
        parent_chunk_section = _extract_section_from_text(parent_doc.page_content or "")
        if parent_chunk_section:
            current_section = parent_chunk_section
        elif parent_metadata.get("section"):
            parent_section = _clean_section_text(str(parent_metadata.get("section")))
            if _is_probable_section_heading(parent_section):
                current_section = parent_section

        # Prefer the text-derived heading when the embedding classifier
        # produced a high-confidence canonical label (the classifier writes
        # this onto _last_classifier_label as a side channel — see
        # app/ingest/section_detection/pipeline.py). Falls back to upstream
        # metadata when the text had no recognizable heading.
        from app.ingest.section_detection import was_last_classification_confident
        if parent_chunk_section and was_last_classification_confident():
            section_path = parent_chunk_section
        else:
            section_path = str(parent_metadata.get("section") or current_section)
        parent_metadata["section"] = section_path
        parent_metadata["section_path"] = section_path
        parent_metadata["section_normalized"] = _normalize_section_label(section_path)
        parent_metadata["answer_unit"] = "parent"
        parent_metadata["canonical_locator"] = section_path or f"parent:{parent_index}"
        parent_metadata["canonical_locator_v2"] = {
            "document_id": document_id,
            "parent_index": parent_index,
            "section_path": section_path,
            "title": str(parent_metadata.get("title") or ""),
        }
        
        parent_doc.metadata = parent_metadata

        # Always prefer the human-readable filename passed in by the worker
        # (Document.file_name) over upstream metadata "title", which loaders
        # frequently populate with the storage UUID — that ends up in the
        # LLM context as `[Document N: title=b3d1ec...pdf]` and the model
        # cannot tell that's actually "Attention.pdf". metadata.file_name
        # is the loader's own filename guess; safer than `title` but still
        # second-class to the explicit document_file_name argument.
        doc_title_for_prefix = (
            str(document_file_name).strip()
            or str(parent_metadata.get("file_name") or "").strip()
            or str(parent_metadata.get("title") or "").strip()
            or "Untitled Document"
        )
        # Propagate the corrected title back into both parent and child
        # metadata so it shows up in retrieval results / LLM context.
        parent_metadata["title"] = doc_title_for_prefix
        parent_metadata["file_name"] = (
            str(document_file_name).strip()
            or str(parent_metadata.get("file_name") or "").strip()
        )
        raw_parent_text = str(getattr(parent_doc, "page_content", "") or "")

        # Strip pre-heading author/affiliation lines and trailing
        # footnote/conference/arXiv noise from canonical-section parents.
        # This is what stopped the Attention paper's Abstract parent from
        # leaking the NIPS-2017 footer into the LLM context — the parent
        # would otherwise serve "Google Brain..emails..Abstract..body..
        # Equal contribution..NIPS 2017..arXiv:1706" all as one block.
        # Only runs when the classifier was confident about the canonical
        # label; non-academic / unknown sections pass through untouched.
        from app.ingest.section_detection import (
            clean_section_content,
            last_classification_label,
            was_last_classification_confident,
        )
        if was_last_classification_confident():
            cleaned = clean_section_content(
                raw_parent_text,
                raw_heading=section_path,
                canonical_label=last_classification_label(),
            )
            # The cleanup function has its own safety valve (returns the
            # input unchanged if it would over-trim), so a same-string
            # return is the no-op signal.
            if cleaned and cleaned != raw_parent_text:
                raw_parent_text = cleaned
                # Update the LangChain parent_doc too so any downstream
                # code that re-reads page_content sees the cleaned text.
                parent_doc.page_content = cleaned

        enriched_keyword = _build_keyword_text(parent_metadata, section_path, raw_parent_text)
        
        parent_metadata["parent_text"] = raw_parent_text
        apply_metadata_hierarchy(parent_metadata, level="parent")
        parent_rows.append(
            {
                "parent_id": parent_id,
                "parent_index": parent_index,
                "section_path": section_path,
                "title": doc_title_for_prefix,
                "token_count": _estimate_text_tokens(raw_parent_text),
                "keyword_text": enriched_keyword,
                "parent_text": raw_parent_text,
                # Fingerprint of this section's text, salted by pipeline version.
                # The worker uses it during re-index to skip embedding unchanged
                # sections and clone their vectors instead.
                "content_fingerprint": _content_digest(f"{_PIPELINE_VERSION}::{raw_parent_text}"),
                "metadata_json": parent_metadata,
            }
        )
        is_tabular = str(parent_metadata.get("file_type") or "").strip().lower() in {"excel", "csv", "tabular"}
        
        if is_tabular:
            split_chunks = [parent_doc.page_content] if (parent_doc.page_content or "").strip() else []
        else:
            # Try entry-aware splitting first: when the parent body is a
            # numbered list (references, bibliography, FAQ, numbered
            # procedure...) the helper packs whole entries per chunk so
            # nothing is cut mid-entry. Returns None for prose, in which
            # case we fall back to the default char-based splitter.
            entry_chunks = _split_list_like_text_at_entries(
                parent_doc.page_content or "",
                target_chunk_size=max(100, child_chunk_size),
                overlap=max(0, child_chunk_overlap),
            )
            if entry_chunks:
                split_chunks = entry_chunks
            else:
                split_chunks = child_splitter.split_text(parent_doc.page_content or "")
            if not split_chunks and (parent_doc.page_content or "").strip():
                split_chunks = [parent_doc.page_content]
        parent_child_ids: list[str] = []
        parent_child_rows: list[dict] = []
        for child_index, chunk_text in enumerate(split_chunks, start=1):
            if not (chunk_text or "").strip():
                continue

            # Re-detect section ONLY when the chunk has a confident heading
            # of its own. The unconditional update used to overwrite a clean
            # parent-section like "Professional Experience" with whatever
            # the chunk happened to start with — date ranges ("Feb 2018 -
            # Jul 2018"), tooling lines ("Stack: C#, ASP.NET..."), etc. —
            # because `detect_primary_section` falls back to the highest-
            # confidence rejected candidate when no heading clears ACCEPT,
            # purely so callers can read the side-channel. We respect that
            # contract by only adopting the chunk's section when the
            # classifier was actually confident, otherwise the chunk
            # inherits the parent's section_path (already in current_section).
            from app.ingest.section_detection import was_last_classification_confident
            chunk_section = _extract_section_from_text(chunk_text)
            if chunk_section and was_last_classification_confident():
                current_section = chunk_section
                
            global_child_index += 1
            child_id = f"{parent_id}:c:{child_index}"
            parent_child_ids.append(child_id)
            child_metadata = dict(parent_metadata)
            child_section_path = current_section
            
            child_metadata.update(
                {
                    "child_id": child_id,
                    "parent_id": parent_id,
                    "document_id": document_id,
                    "user_id": user_id,
                    "tenant_id": user_id,
                    "document_version_id": document_version_id,
                    "chunk_id": child_id,
                    "chunk_index": global_child_index,
                    "child_index_within_parent": child_index,
                    "global_child_index": global_child_index,
                    "parent_index": parent_index,
                    "section": child_section_path,
                    "section_path": child_section_path,
                    "section_normalized": _normalize_section_label(child_section_path),
                    "answer_unit": "child",
                    "canonical_locator": child_section_path or f"parent:{parent_index}:child:{child_index}",
                    "canonical_locator_v2": {
                        "document_id": document_id,
                        "parent_index": parent_index,
                        "child_index_within_parent": child_index,
                        "global_child_index": global_child_index,
                        "section_path": child_section_path,
                        "row_index": child_metadata.get("row_index"),
                        "sheet_name": child_metadata.get("sheet_name"),
                    },
                }
            )
            apply_metadata_hierarchy(child_metadata, level="child")
            
            # Embed raw text only — do NOT pollute the vector space with structural metadata prefixes
            child_docs.append(LCDocument(page_content=chunk_text, metadata=child_metadata))
            parent_child_rows.append(
                {
                    "child_id": child_id,
                    "parent_id": parent_id,
                    "child_index_within_parent": child_index,
                    "global_child_index": global_child_index,
                    "token_count": _estimate_text_tokens(chunk_text),
                    "section_path": child_section_path,
                    # Title inherits the parent's corrected title (set above
                    # in parent_metadata), which is the human filename, not
                    # the storage UUID. Falls back through metadata.file_name
                    # if the parent fix is bypassed for any reason.
                    "title": (
                        str(doc_title_for_prefix).strip()
                        or str(child_metadata.get("file_name") or "").strip()
                        or str(child_metadata.get("title") or "").strip()
                        or "Untitled"
                    ),
                    "keyword_text": _build_keyword_text(child_metadata, child_section_path, chunk_text),
                    "body_text": chunk_text,
                    "acl_tags": child_metadata.get("acl_tags") or [],
                    "simhash": _compute_child_simhash(chunk_text),
                    "metadata_json": child_metadata,
                }
            )
        for index, child_row in enumerate(parent_child_rows):
            prev_id = parent_child_ids[index - 1] if index > 0 else ""
            next_id = parent_child_ids[index + 1] if index < len(parent_child_ids) - 1 else ""
            child_row["metadata_json"]["prev_chunk"] = prev_id
            child_row["metadata_json"]["next_chunk"] = next_id
        child_rows.extend(parent_child_rows)
        
    for index, parent_row in enumerate(parent_rows):
        prev_parent = parent_rows[index - 1]["parent_id"] if index > 0 else ""
        next_parent = parent_rows[index + 1]["parent_id"] if index < len(parent_rows) - 1 else ""
        section_path = parent_row["section_path"]
        section_group_id = _content_digest(f"{document_id}:{section_path}")
        parent_row["metadata_json"]["prev_parent_id"] = prev_parent
        parent_row["metadata_json"]["next_parent_id"] = next_parent
        parent_row["metadata_json"]["section_group_id"] = section_group_id
        
    return parent_rows, child_docs, child_rows


def _persist_parent_child_records(
    db,
    document,
    job,
    document_version_id: str,
    file_path: Path,
    normalized_object_uri: str | None,
    extracted_text_object_uri: str | None,
    embedding_model_name: str,
    parser_version: str,
    metadata_schema_version: str,
    sparse_schema_version: str,
    retrieval_policy_version: str,
    parent_rows: list[dict],
    child_rows: list[dict],
    checksum_sha256: str,
    content_fingerprint: str,
    dense_asset_ready: bool,
    sparse_asset_ready: bool,
    validation_passed: bool,
    lifecycle_stage: str,
    ingestion_stage: str,
    promotion_status: str = "staging",
    schema_compatibility: str = "compatible",
    last_failure_stage: str | None = None,
    last_failure_reason: str | None = None,
) -> DocumentVersion:
    version_no = _next_document_version_no(db, document.id)
    document_version = DocumentVersion(
        id=document_version_id,
        document_id=document.id,
        tenant_id=document.user_id,
        version_no=version_no,
        source_version_ref=str(job.id),
        version_label=f"v{version_no}",
        is_active=False,
        promotion_status=promotion_status,
        ingestion_job_id=job.id,
        checksum_sha256=checksum_sha256,
        content_fingerprint=content_fingerprint,
        raw_object_uri=str(file_path),
        normalized_object_uri=normalized_object_uri,
        extracted_text_object_uri=extracted_text_object_uri,
        embedding_model_name=embedding_model_name,
        embedding_version=embedding_model_name,
        parser_version=parser_version,
        metadata_schema_version=metadata_schema_version,
        sparse_schema_version=sparse_schema_version,
        retrieval_policy_version=retrieval_policy_version,
        lifecycle_stage=lifecycle_stage,
        ingestion_stage=ingestion_stage,
        dense_asset_ready=dense_asset_ready,
        sparse_asset_ready=sparse_asset_ready,
        validation_passed=validation_passed,
        last_failure_stage=last_failure_stage,
        last_failure_reason=last_failure_reason,
        schema_compatibility=schema_compatibility,
        parent_count=len(parent_rows),
        child_count=len(child_rows),
    )
    db.add(document_version)
    db.flush()
    
    parent_nodes = [
        ParentNode(
            parent_id=parent_row["parent_id"],
            document_version_id=document_version.id,
            document_id=document.id,
            tenant_id=document.user_id,
            parent_index=parent_row["parent_index"],
            parent_type="section",
            title=parent_row["title"],
            section_path=parent_row["section_path"],
            token_count=parent_row["token_count"],
            summary_text=parent_row["parent_text"],
            keyword_text=parent_row["keyword_text"],
            content_fingerprint=parent_row.get("content_fingerprint"),
            metadata_json=parent_row["metadata_json"],
            is_active=False,
        )
        for parent_row in parent_rows
    ]
    db.add_all(parent_nodes)
    
    child_nodes = [
        ChildNode(
            child_id=child_row["child_id"],
            parent_id=child_row["parent_id"],
            document_version_id=document_version.id,
            document_id=document.id,
            tenant_id=document.user_id,
            child_index_within_parent=child_row["child_index_within_parent"],
            global_child_index=child_row["global_child_index"],
            token_count=child_row["token_count"],
            section_path=child_row["section_path"],
            title=child_row["title"],
            keyword_text=child_row["keyword_text"],
            body_text=child_row.get("body_text"),
            acl_tags=child_row.get("acl_tags") or [],
            simhash=child_row.get("simhash"),
            metadata_json=child_row["metadata_json"],
            # Suppressed near-duplicates are persisted but never activated.
            is_active=False,
        )
        for child_row in child_rows
    ]
    db.add_all(child_nodes)
    acl_tags = [f"user:{document.user_id}", f"tenant:{document.user_id}"]
    db.add(
        ResolvedAclSnapshot(
            tenant_id=document.user_id,
            document_version_id=document_version.id,
            document_id=document.id,
            acl_hash=_content_digest("|".join(sorted(acl_tags))),
            acl_tags=acl_tags,
        )
    )
    existing_user_acl = (
        db.execute(
            select(DocumentAcl).where(
                DocumentAcl.document_id == document.id,
                DocumentAcl.principal_type == "user",
                DocumentAcl.principal_id == document.user_id,
                DocumentAcl.is_active.is_(True),
            )
        )
        .scalars()
        .first()
    )
    if existing_user_acl is None:
        db.add(
            DocumentAcl(
                tenant_id=document.user_id,
                document_id=document.id,
                principal_type="user",
                principal_id=document.user_id,
                access_level="read",
                effect="allow",
                is_active=True,
            )
        )
    existing_tenant_acl = (
        db.execute(
            select(DocumentAcl).where(
                DocumentAcl.document_id == document.id,
                DocumentAcl.principal_type == "tenant",
                DocumentAcl.principal_id == document.user_id,
                DocumentAcl.is_active.is_(True),
            )
        )
        .scalars()
        .first()
    )
    if existing_tenant_acl is None:
        db.add(
            DocumentAcl(
                tenant_id=document.user_id,
                document_id=document.id,
                principal_type="tenant",
                principal_id=document.user_id,
                access_level="read",
                effect="allow",
                is_active=True,
            )
        )
    db.commit()
    db.refresh(document_version)
    return document_version


def _activate_document_version(db, document, document_version: DocumentVersion, vector_repo=None) -> None:
    versions = (
        db.execute(select(DocumentVersion).where(DocumentVersion.document_id == document.id))
        .scalars()
        .all()
    )
    for version in versions:
        version.is_active = version.id == document_version.id
        version.promotion_status = "promoted" if version.id == document_version.id else "retired"
        version.lifecycle_stage = "promoted" if version.id == document_version.id else "retired"
        version.ingestion_stage = "promotion" if version.id == document_version.id else version.ingestion_stage
        if version.id == document_version.id:
            version.promoted_at = datetime.utcnow()
            version.validated_at = version.validated_at or datetime.utcnow()
            version.retired_at = None
            version.rolled_back_at = None
        else:
            version.retired_at = datetime.utcnow()
        db.add(version)
    parent_nodes = (
        db.execute(select(ParentNode).where(ParentNode.document_id == document.id))
        .scalars()
        .all()
    )
    for parent in parent_nodes:
        parent.is_active = parent.document_version_id == document_version.id
        db.add(parent)
    child_nodes = (
        db.execute(select(ChildNode).where(ChildNode.document_id == document.id))
        .scalars()
        .all()
    )
    for child in child_nodes:
        is_current_version = child.document_version_id == document_version.id
        is_near_dup = bool((child.metadata_json or {}).get("is_near_duplicate"))
        child.is_active = is_current_version and not is_near_dup
        db.add(child)
    promotion_notes = f"Activated version {document_version.version_no}"
    if vector_repo is not None:
        capabilities = getattr(vector_repo, "get_capabilities", lambda: None)()
        if capabilities and bool(getattr(capabilities, "supports_active_revision_switch", False)):
            try:
                dense_revision, sparse_revision = _activate_corpus_revision(
                    db=db,
                    document=document,
                    document_version=document_version,
                    vector_repo=vector_repo,
                )
                promotion_notes = (
                    f"Activated version {document_version.version_no} "
                    f"(dense_revision={dense_revision}, sparse_revision={sparse_revision})"
                )
            except Exception:
                logger.warning(
                    "indexing.activate_revision_switch_failed document_id=%s version_id=%s",
                    document.id,
                    document_version.id,
                    exc_info=True,
                )
    db.add(
        IndexPromotion(
            tenant_id=document.user_id,
            document_version_id=document_version.id,
            document_id=document.id,
            from_vector_namespace=document.id,
            to_vector_namespace=document.id,
            promotion_status="success",
            promotion_notes=promotion_notes,
            completed_at=datetime.utcnow(),
        )
    )
    document.latest_version_id = document_version.id
    db.add(document)
    db.commit()
    runtime_state_store.bump_tenant_cache_namespace(
        tenant_id=document.user_id,
        reason="auto_promotion_active_version_changed",
        document_id=document.id,
    )


def process_document_indexing(document_id: str, job_id: str) -> None:
    settings = get_settings()
    max_retries = settings.INDEX_MAX_RETRIES
    attempt = 0
    worker_lease_owner = f"worker:{uuid.uuid4()}"

    while attempt < max_retries:
        attempt += 1
        db = SessionLocal()
        try:
            document_repo = IngestRepository(db)
            job_repo = IndexingJobRepository(db)

            document = document_repo.get_by_id(document_id)
            job = job_repo.get_by_id(job_id)

            if not document:
                raise AppException("Document not found", 404, "document_not_found")
            if not job:
                raise AppException("Indexing job not found", 404, "job_not_found")
            if not job.tenant_id:
                job.tenant_id = document.user_id
                job_repo.update(job)
            start_stage = str(job.resume_from_stage or job.current_stage or "raw").strip() or "raw"
            if _stage_rank(start_stage) < 0:
                start_stage = "raw"
            # M11: advance start_stage past any stages already recorded as
            # completed for the SAME source fingerprint we last persisted.
            # `resume_from_stage` is the worker's hint; stage_completion_states
            # is the source-of-truth ledger that survives lease loss / crash.
            start_stage = _advance_start_stage_from_completion(job, start_stage)

            lease_ok = job_repo.claim_lease(
                job,
                lease_owner=worker_lease_owner,
                lease_seconds=int(getattr(settings, "ENTERPRISE_JOB_LEASE_SECONDS", 300) or 300),
            )
            if not lease_ok:
                logger.warning("indexing.lease_not_acquired document_id=%s job_id=%s", document_id, job_id)
                return
            if _defer_when_tenant_overloaded(
                db=db,
                job=job,
                settings=settings,
                worker_lease_owner=worker_lease_owner,
            ):
                time.sleep(2)
                continue
            if start_stage == "promotion":
                candidate = (
                    db.execute(
                        select(DocumentVersion).where(
                            DocumentVersion.document_id == document.id,
                            DocumentVersion.ingestion_job_id == job.id,
                            DocumentVersion.lifecycle_stage == "validated",
                            DocumentVersion.validation_passed.is_(True),
                            DocumentVersion.is_active.is_(False),
                        )
                    )
                    .scalars()
                    .first()
                )
                if candidate:
                    _activate_document_version(db, document, candidate)
                    job.status = "done"
                    job.current_stage = "promotion"
                    job.resume_from_stage = None
                    job_repo.update(job)
                    job_repo.mark_completed(job)
                    return

            document.status = "processing"
            document.progress_percent = 0
            document.error_message = None
            document_repo.update(document)

            job.status = "running"
            job_repo.update(job)
            job_repo.mark_started(job)
            _set_job_stage(job_repo, job, "raw")

            if document.source_url:
                storage_root = settings.FILE_UPLOAD_DIR or "storage"
                file_path = Path(storage_root) / document.source_url
            else:
                storage_root = settings.FILE_UPLOAD_DIR or "storage"
                file_path = _build_storage_path(document.user_id, document.file_name, storage_root)
            if not file_path.exists():
                raise AppException("Stored file not found", 404, "file_not_found")
            artifact_types_seen: set[str] = RawStageService.record_file_artifact(
                db=db,
                document=document,
                job_id=job.id,
                file_path=file_path,
            )
            job_repo.heartbeat(
                job,
                lease_owner=worker_lease_owner,
                lease_seconds=int(getattr(settings, "ENTERPRISE_JOB_LEASE_SECONDS", 300) or 300),
            )

            if _stage_rank(start_stage) >= _stage_rank("extracted"):
                docs = _load_documents_from_stage_artifact(
                    db=db,
                    tenant_id=document.user_id,
                    document_id=document.id,
                    job_id=job.id,
                    stage="extracted",
                )
                if not docs:
                    docs = load_documents_from_files([str(file_path)], document.user_id, document.id)
            else:
                docs = load_documents_from_files([str(file_path)], document.user_id, document.id)
            if not docs:
                raise AppException("No content extracted from file", 400, "no_content")
            _set_job_stage(job_repo, job, "extracted")
            extracted_uri = ExtractStageService.persist_extracted_text(
                db=db,
                document=document,
                job_id=job.id,
                docs=docs,
            )
            artifact_types_seen.add("extracted_text")
            document.progress_percent = 20
            document_repo.update(document)

            content_family = resolve_content_family(document.file_type, document.source_url)
            content_profile = resolve_index_profile(settings, content_family)
            # M10: hierarchy-driven parent split. When the flag is on AND the
            # document is structured enough for build_hierarchy() to find
            # leaf sections, use one parent per leaf section. Otherwise
            # fall through to the legacy fixed-size splitter so unstructured
            # corpora still index. Tabular formats skip this entirely
            # (their structure comes from columns, not headings).
            use_hierarchy = bool(getattr(settings, "ENTERPRISE_HIERARCHY_BUILDER_ENABLED", False))
            is_tabular_family = content_family in {"excel", "csv", "tabular"}
            hierarchy_parents: list[LCDocument] = []
            if use_hierarchy and not is_tabular_family and _stage_rank(start_stage) < _stage_rank("normalized"):
                try:
                    hierarchy_parents = _build_parent_docs_from_hierarchy(
                        source_docs=docs,
                        parent_chunk_size=content_profile.normalize_chunk_size,
                        parent_chunk_overlap=content_profile.normalize_chunk_overlap,
                    )
                except Exception:
                    # Hierarchy path is best-effort; on any failure log and fall
                    # back to the legacy splitter so a heading-detection bug
                    # never blocks an ingest job.
                    logger.warning(
                        "indexing.hierarchy_split_failed document_id=%s",
                        document.id,
                        exc_info=True,
                    )
                    hierarchy_parents = []

            if _stage_rank(start_stage) >= _stage_rank("normalized"):
                docs_transformed = _load_documents_from_stage_artifact(
                    db=db,
                    tenant_id=document.user_id,
                    document_id=document.id,
                    job_id=job.id,
                    stage="normalized",
                )
                if not docs_transformed:
                    splitter = RecursiveCharacterTextSplitter(
                        chunk_size=content_profile.normalize_chunk_size,
                        chunk_overlap=content_profile.normalize_chunk_overlap,
                        separators=["\n\n# ", "\n\n## ", "\n\n### ", "\n\n", ".\n", "\n", " ", ""],
                    )
                    docs_transformed = _prepare_documents_for_indexing(docs, splitter)
            elif hierarchy_parents:
                # Hierarchy path already produced one doc per leaf section; we
                # only need to normalize OCR artifacts on each one. Skipping
                # `_prepare_documents_for_indexing` is intentional: that helper
                # re-runs `_split_document_by_sections` and the recursive
                # splitter, which would shatter our already-section-aligned
                # parents.
                for parent_doc in hierarchy_parents:
                    if isinstance(getattr(parent_doc, "page_content", None), str):
                        parent_doc.page_content = _normalize_ocr_text(parent_doc.page_content)
                docs_transformed = list(hierarchy_parents)
                logger.info(
                    "indexing.hierarchy_split_used document_id=%s parents=%s",
                    document.id,
                    len(hierarchy_parents),
                )
            else:
                splitter = RecursiveCharacterTextSplitter(
                    chunk_size=content_profile.normalize_chunk_size,
                    chunk_overlap=content_profile.normalize_chunk_overlap,
                    separators=["\n\n# ", "\n\n## ", "\n\n### ", "\n\n", ".\n", "\n", " ", ""],
                )
                docs_transformed = _prepare_documents_for_indexing(docs, splitter)
            docs_transformed = [
                doc
                for doc in docs_transformed
                if len(doc.page_content) > 10 or doc.metadata.get("file_type") == "excel"
            ]
            total_chunks = len(docs_transformed)
            if total_chunks == 0:
                raise AppException("No chunks produced", 400, "no_chunks")
            _set_job_stage(job_repo, job, "structured")
            document.progress_percent = 40
            document_repo.update(document)

            batch_id = str(uuid.uuid4())

            try:
                validate_vector_store_settings(settings)
            except ValueError as exc:
                raise AppException("Vector store is not configured", 500, "vector_store_not_configured") from exc

            embeddings = get_embeddings_model(db)
            usage_model = _resolve_embedding_usage_model(db)
            embedding_model_name = _resolve_embedding_model_name(embeddings, usage_model)
            parser_version = str(getattr(settings, "PARSER_VERSION", "v1"))
            metadata_schema_version = str(getattr(settings, "METADATA_SCHEMA_VERSION", "v1"))
            sparse_schema_version = str(getattr(settings, "SPARSE_SCHEMA_VERSION", "v1"))
            retrieval_policy_version = str(getattr(settings, "RETRIEVAL_POLICY_VERSION", "v1"))
            retrieval_policy_version = f"{retrieval_policy_version}:{content_family}:{content_profile.version}"
            indexed_at = datetime.utcnow().isoformat()
            _apply_chunk_metadata(
                docs=docs_transformed,
                document_id=document.id,
                user_id=document.user_id,
                batch_id=batch_id,
                indexed_at=indexed_at,
                embedding_model_name=embedding_model_name,
                default_file_name=document.file_name,
                default_file_type=document.file_type,
                parser_version=parser_version,
                metadata_schema_version=metadata_schema_version,
                sparse_schema_version=sparse_schema_version,
                retrieval_policy_version=retrieval_policy_version,
            )
            _set_job_stage(job_repo, job, "normalized")
            normalized_uri = NormalizeStageService.persist_normalized_text(
                db=db,
                document=document,
                job_id=job.id,
                docs=docs_transformed,
            )
            artifact_types_seen.add("normalized_object")
            child_chunk_size = int(content_profile.child_chunk_size)
            child_chunk_overlap = int(content_profile.child_chunk_overlap)
            checksum_sha256, content_fingerprint = _document_checksums(docs_transformed)
            # M11: now that the source fingerprint exists, mark all stages
            # we've finished so far. raw/extracted/structured/normalized are
            # all derived from `docs_transformed`, so the same fingerprint
            # is the right anchor for them.
            for finished_stage in ("raw", "extracted", "structured", "normalized"):
                _mark_stage_completed(job_repo, job, finished_stage, content_fingerprint)
            job.source_checksum_sha256 = checksum_sha256
            job.source_fingerprint = content_fingerprint
            job_repo.update(job)
            previous_same_version = (
                db.execute(
                    select(DocumentVersion).where(
                        DocumentVersion.document_id == document.id,
                        DocumentVersion.content_fingerprint == content_fingerprint,
                        DocumentVersion.lifecycle_stage == "promoted",
                        DocumentVersion.soft_deleted.is_(False),
                    )
                )
                .scalars()
                .first()
            )
            latest_promoted_version = (
                db.execute(
                    select(DocumentVersion)
                    .where(
                        DocumentVersion.document_id == document.id,
                        DocumentVersion.lifecycle_stage == "promoted",
                        DocumentVersion.soft_deleted.is_(False),
                    )
                    .order_by(DocumentVersion.promoted_at.desc(), DocumentVersion.created_at.desc())
                    .limit(1)
                )
                .scalars()
                .first()
            )
            requires_reindex_by_policy = _reindex_required_by_policy(
                latest_promoted_version,
                embedding_model_name=embedding_model_name,
                parser_version=parser_version,
                metadata_schema_version=metadata_schema_version,
                sparse_schema_version=sparse_schema_version,
                retrieval_policy_version=retrieval_policy_version,
            )
            if previous_same_version:
                if requires_reindex_by_policy:
                    previous_same_version.reindex_required = True
                    db.add(previous_same_version)
                    db.commit()
                else:
                    previous_same_version.reindex_required = False
                    db.add(previous_same_version)
                    db.commit()
                document.status = "completed"
                document.progress_percent = 100
                document.error_message = None
                document.chunk_count = int(previous_same_version.child_count or 0)
                document_repo.update(document)
                _set_job_stage(job_repo, job, "promotion")
                job.status = "done"
                job_repo.update(job)
                job_repo.mark_completed(job)
                if not requires_reindex_by_policy:
                    return
            provisional_version_id = str(uuid.uuid4())
            parent_rows, child_docs, child_rows = _build_parent_child_documents(
                parent_docs=docs_transformed,
                document_id=document.id,
                user_id=document.user_id,
                document_version_id=provisional_version_id,
                child_chunk_size=child_chunk_size,
                child_chunk_overlap=child_chunk_overlap,
                document_file_name=str(getattr(document, "file_name", "") or ""),
            )
            if not child_docs:
                raise AppException("No child chunks produced", 400, "no_child_chunks")
            # Near-duplicate suppression before embedding: mark boilerplate chunks
            # (legal disclaimers, headers) that already exist as active chunks in
            # the tenant. Suppressed rows are kept in the manifest for audit but
            # excluded from embedding and never activated during promotion.
            try:
                from app.services.dedup_service import suppress_near_duplicates
                child_rows = suppress_near_duplicates(child_rows, document.user_id, db)
                suppressed_indices = {i for i, r in enumerate(child_rows) if r.get("is_near_duplicate")}
                if suppressed_indices:
                    child_docs = [doc for i, doc in enumerate(child_docs) if i not in suppressed_indices]
            except Exception as _dedup_exc:
                logger.warning("dedup.suppress failed (skipped): %s", _dedup_exc)
            _set_job_stage(job_repo, job, "sparse_assets")
            ChunkStageService.persist_parent_child_manifest(
                db=db,
                document=document,
                job_id=job.id,
                provisional_version_id=provisional_version_id,
                parent_rows=parent_rows,
                child_rows=child_rows,
                checksum_sha256=content_fingerprint,
            )
            artifact_types_seen.add("parent_child_rows")
            _mark_stage_completed(job_repo, job, "sparse_assets", content_fingerprint)
            total_chunks = len(child_docs)
            vector_repo = create_vector_repository(settings, embedding=embeddings)
            prompt_tokens = _estimate_embedding_tokens(child_docs)
            max_embed_tokens = int(getattr(settings, "ENTERPRISE_MAX_EMBED_TOKENS_PER_JOB", 2_000_000) or 2_000_000)
            if prompt_tokens > max_embed_tokens:
                raise AppException(
                    f"Embedding token budget exceeded ({prompt_tokens} > {max_embed_tokens})",
                    400,
                    "embedding_budget_exceeded",
                )
            _log_embedding_usage(
                db,
                request_type=REQUEST_TYPE_EMBEDDING,
                user_id=document.user_id,
                thread_id=document.id,
                run_id=job.id,
                prompt_tokens=prompt_tokens,
            )

            stored_ids: list[str] = []
            dense_artifact_for_resume = (
                db.execute(
                    select(IngestionArtifact)
                    .where(
                        IngestionArtifact.indexing_job_id == job.id,
                        IngestionArtifact.document_id == document.id,
                        IngestionArtifact.artifact_stage == "dense_assets",
                        IngestionArtifact.artifact_type == "vector_ids",
                    )
                    .order_by(IngestionArtifact.created_at.desc())
                    .limit(1)
                )
                .scalars()
                .first()
            )
            if _stage_rank(start_stage) >= _stage_rank("validation") and dense_artifact_for_resume:
                stored_ids = _load_vector_ids_from_manifest(dense_artifact_for_resume)
            if not stored_ids:
                batch_size = int(getattr(settings, "INDEX_BATCH_SIZE", 100) or 100)
                _set_job_stage(job_repo, job, "dense_assets")
                # Section-level delta: skip embedding unchanged parent sections
                # and clone their existing vectors instead of calling the API.
                # Falls back to full embed for non-pgvector backends.
                embed_docs, reuse_map = _delta_partition_children(
                    parent_rows=parent_rows,
                    child_docs=child_docs,
                    child_rows=child_rows,
                    prev_version=latest_promoted_version,
                    db=db,
                    vector_repo=vector_repo,
                    logger=logger,
                )
                cloned_ids = vector_repo.clone_embeddings(reuse_map)
                stored_ids.extend(cloned_ids)
                embed_total = len(embed_docs)
                for i in range(0, embed_total, batch_size):
                    batch = embed_docs[i : i + batch_size]
                    ids = vector_repo.safe_store_documents(batch)
                    stored_ids.extend(ids)
                    document.progress_percent = 40 + int(((i + len(batch)) / max(embed_total, 1)) * 55)
                    document_repo.update(document)
                    job_repo.heartbeat(
                        job,
                        lease_owner=worker_lease_owner,
                        lease_seconds=int(getattr(settings, "ENTERPRISE_JOB_LEASE_SECONDS", 300) or 300),
                    )

            validation_passed, validation_reason = _validation_gate(
                parent_rows,
                child_rows,
                child_docs,
                stored_vector_count=len(stored_ids),
                required_artifact_types=artifact_types_seen.union({"vector_ids"}),
            )
            _set_job_stage(job_repo, job, "validation")
            if not validation_passed:
                _persist_parent_child_records(
                    db=db,
                    document=document,
                    job=job,
                    document_version_id=provisional_version_id,
                    file_path=file_path,
                    normalized_object_uri=normalized_uri,
                    extracted_text_object_uri=extracted_uri,
                    embedding_model_name=embedding_model_name,
                    parser_version=parser_version,
                    metadata_schema_version=metadata_schema_version,
                    sparse_schema_version=sparse_schema_version,
                    retrieval_policy_version=retrieval_policy_version,
                    parent_rows=parent_rows,
                    child_rows=child_rows,
                    checksum_sha256=checksum_sha256,
                    content_fingerprint=content_fingerprint,
                    dense_asset_ready=bool(stored_ids),
                    sparse_asset_ready=True,
                    validation_passed=False,
                    lifecycle_stage="rolled_back",
                    ingestion_stage="validation",
                    promotion_status="partial_failed",
                    schema_compatibility=_schema_compatibility_state(
                        latest_promoted_version,
                        parser_version=parser_version,
                        metadata_schema_version=metadata_schema_version,
                        sparse_schema_version=sparse_schema_version,
                    ),
                    last_failure_stage="validation",
                    last_failure_reason=validation_reason,
                )
                raise AppException("Validation gate failed", 500, "validation_failed")

            document_version = _persist_parent_child_records(
                db=db,
                document=document,
                job=job,
                document_version_id=provisional_version_id,
                file_path=file_path,
                normalized_object_uri=normalized_uri,
                extracted_text_object_uri=extracted_uri,
                embedding_model_name=embedding_model_name,
                parser_version=parser_version,
                metadata_schema_version=metadata_schema_version,
                sparse_schema_version=sparse_schema_version,
                retrieval_policy_version=retrieval_policy_version,
                parent_rows=parent_rows,
                child_rows=child_rows,
                checksum_sha256=checksum_sha256,
                content_fingerprint=content_fingerprint,
                dense_asset_ready=True,
                sparse_asset_ready=True,
                validation_passed=True,
                lifecycle_stage="validated",
                ingestion_stage="validation",
                promotion_status="validated",
                schema_compatibility=_schema_compatibility_state(
                    latest_promoted_version,
                    parser_version=parser_version,
                    metadata_schema_version=metadata_schema_version,
                    sparse_schema_version=sparse_schema_version,
                ),
            )
            EmbedStageService.persist_vector_manifest(
                db=db,
                document=document,
                job_id=job.id,
                document_version_id=document_version.id,
                stored_ids=stored_ids,
                batch_id=batch_id,
            )
            artifact_types_seen.add("vector_ids")
            # M11: dense_assets + validation are both safe to mark here; the
            # validation gate above raised on failure, so reaching this line
            # means both are durable for this fingerprint.
            _mark_stage_completed(job_repo, job, "dense_assets", content_fingerprint)
            _mark_stage_completed(job_repo, job, "validation", content_fingerprint)
            _set_job_stage(job_repo, job, "promotion")
            if bool(getattr(settings, "ENTERPRISE_AUTO_PROMOTE_VALIDATED", False)):
                vector_repo.activate_batch(
                    document_id=document.id,
                    new_ids=stored_ids,
                    batch_id=batch_id,
                )
                _activate_document_version(db, document, document_version, vector_repo=vector_repo)
            else:
                document_version.lifecycle_stage = "validated"
                document_version.promotion_status = "validated"
                document_version.validated_at = datetime.utcnow()
                db.add(document_version)
                db.commit()
            document.progress_percent = 95
            document_repo.update(document)

            document.chunk_count = total_chunks
            document.status = "completed"
            document.progress_percent = 100
            document_repo.update(document)

            job.status = "done"
            job.resume_from_stage = None
            job_repo.update(job)
            job_repo.mark_completed(job)

            logger.info(
                "indexing.completed document_id=%s job_id=%s chunks=%s",
                document.id,
                job.id,
                total_chunks,
            )
            return
        except IndexingCancelled:
            # User-requested stop. Mark the document/job as "cancelled" and
            # return cleanly — no retries, no attempt increment, no failure
            # record (cancellation is not a failure).
            try:
                db.rollback()
            except Exception:
                logger.warning("indexing.rollback_failed document_id=%s job_id=%s", document_id, job_id, exc_info=True)
            try:
                with SessionLocal() as cancel_db:
                    document_repo = IngestRepository(cancel_db)
                    job_repo = IndexingJobRepository(cancel_db)
                    document = document_repo.get_by_id(document_id)
                    job = job_repo.get_by_id(job_id)
                    if document:
                        document.status = "cancelled"
                        document_repo.update(document)
                    if job:
                        job.status = "cancelled"
                        job.resume_from_stage = job.current_stage
                        job_repo.update(job)
            except Exception:
                logger.exception("indexing.cancel_update_failed document_id=%s job_id=%s", document_id, job_id)
            logger.info("indexing.cancelled document_id=%s job_id=%s", document_id, job_id)
            return
        except Exception as exc:
            # The pipeline commits per-stage. A failure mid-pipeline can
            # leave the session with uncommitted writes from the failing
            # stage; without an explicit rollback the failure-update
            # statements below would either piggyback those writes onto
            # the failure record OR raise a new error from a tainted
            # session. Belt-and-braces: roll back the working session,
            # then mark the failure with a FRESH session so that even if
            # rollback itself fails (e.g. lost DB connection mid-commit)
            # the failure record still lands.
            try:
                db.rollback()
            except Exception:
                logger.warning("indexing.rollback_failed document_id=%s job_id=%s", document_id, job_id, exc_info=True)
            try:
                with SessionLocal() as failure_db:
                    document_repo = IngestRepository(failure_db)
                    job_repo = IndexingJobRepository(failure_db)
                    document = document_repo.get_by_id(document_id)
                    job = job_repo.get_by_id(job_id)
                    if document:
                        document.status = "failed"
                        document.error_message = str(exc)
                        document_repo.update(document)
                    if job:
                        job.status = "failed"
                        job.last_error_code = getattr(exc, "error_code", None) if hasattr(exc, "error_code") else None
                        job.retry_after_at = datetime.utcnow() + timedelta(seconds=min(2 ** attempt, 30))
                        job.resume_from_stage = job.current_stage
                        job_repo.update(job)
                        job_repo.increment_attempts(job)
            except Exception:
                logger.exception("indexing.update_failed document_id=%s job_id=%s", document_id, job_id)

            logger.exception(
                "indexing.failed document_id=%s job_id=%s attempt=%s",
                document_id,
                job_id,
                attempt,
            )
            if attempt >= max_retries:
                raise
            backoff = min(2 ** attempt, 30)
            time.sleep(backoff)
        finally:
            db.close()


def process_url_indexing(document_id: str, job_id: str, config: dict, force_update: bool) -> None:
    settings = get_settings()
    max_retries = settings.INDEX_MAX_RETRIES
    attempt = 0
    worker_lease_owner = f"worker:{uuid.uuid4()}"

    while attempt < max_retries:
        attempt += 1
        db = SessionLocal()
        try:
            document_repo = IngestRepository(db)
            job_repo = IndexingJobRepository(db)

            document = document_repo.get_by_id(document_id)
            job = job_repo.get_by_id(job_id)

            if not document:
                raise AppException("Document not found", 404, "document_not_found")
            if not job:
                raise AppException("Indexing job not found", 404, "job_not_found")
            if document.file_type != "url":
                raise AppException("Document is not a URL", 400, "invalid_document_type")
            if not job.tenant_id:
                job.tenant_id = document.user_id
                job_repo.update(job)
            start_stage = str(job.resume_from_stage or job.current_stage or "raw").strip() or "raw"
            if _stage_rank(start_stage) < 0:
                start_stage = "raw"
            lease_ok = job_repo.claim_lease(
                job,
                lease_owner=worker_lease_owner,
                lease_seconds=int(getattr(settings, "ENTERPRISE_JOB_LEASE_SECONDS", 300) or 300),
            )
            if not lease_ok:
                logger.warning("url_indexing.lease_not_acquired document_id=%s job_id=%s", document_id, job_id)
                return
            if _defer_when_tenant_overloaded(
                db=db,
                job=job,
                settings=settings,
                worker_lease_owner=worker_lease_owner,
            ):
                time.sleep(2)
                continue
            if start_stage == "promotion":
                candidate = (
                    db.execute(
                        select(DocumentVersion).where(
                            DocumentVersion.document_id == document.id,
                            DocumentVersion.ingestion_job_id == job.id,
                            DocumentVersion.lifecycle_stage == "validated",
                            DocumentVersion.validation_passed.is_(True),
                            DocumentVersion.is_active.is_(False),
                        )
                    )
                    .scalars()
                    .first()
                )
                if candidate:
                    _activate_document_version(db, document, candidate)
                    job.status = "done"
                    job.current_stage = "promotion"
                    job.resume_from_stage = None
                    job_repo.update(job)
                    job_repo.mark_completed(job)
                    return

            document.status = "processing"
            document.progress_percent = 0
            document.error_message = None
            document_repo.update(document)

            job.status = "running"
            job_repo.update(job)
            job_repo.mark_started(job)
            _set_job_stage(job_repo, job, "raw")

            website_config = WebsiteConfig(**config)
            artifact_types_seen: set[str] = RawStageService.record_url_artifact(
                db=db,
                document=document,
                job_id=job.id,
                source_url=str(website_config.url),
            )
            document.progress_percent = 10
            document_repo.update(document)

            if _stage_rank(start_stage) >= _stage_rank("extracted"):
                docs = _load_documents_from_stage_artifact(
                    db=db,
                    tenant_id=document.user_id,
                    document_id=document.id,
                    job_id=job.id,
                    stage="extracted",
                )
                if not docs:
                    docs = ingestion_service.load_documents(website_config)
            else:
                docs = ingestion_service.load_documents(website_config)
            if not docs:
                raise AppException("No content extracted from URL", 400, "no_content")
            _set_job_stage(job_repo, job, "extracted")
            extracted_uri = ExtractStageService.persist_extracted_text(
                db=db,
                document=document,
                job_id=job.id,
                docs=docs,
            )
            artifact_types_seen.add("extracted_text")
            document.progress_percent = 20
            document_repo.update(document)

            for doc in docs:
                if isinstance(getattr(doc, "page_content", None), str):
                    doc.page_content = _normalize_ocr_text(doc.page_content)

            content_family = resolve_content_family("url", str(website_config.url))
            content_profile = resolve_index_profile(settings, content_family)
            if _stage_rank(start_stage) >= _stage_rank("normalized"):
                docs_transformed = _load_documents_from_stage_artifact(
                    db=db,
                    tenant_id=document.user_id,
                    document_id=document.id,
                    job_id=job.id,
                    stage="normalized",
                )
                if not docs_transformed:
                    splitter = RecursiveCharacterTextSplitter(
                        chunk_size=content_profile.normalize_chunk_size,
                        chunk_overlap=content_profile.normalize_chunk_overlap,
                        separators=["\n\n# ", "\n\n## ", "\n\n### ", "\n\n", ".\n", "\n", " ", ""],
                    )
                    docs_transformed = _prepare_documents_for_indexing(docs, splitter)
            else:
                splitter = RecursiveCharacterTextSplitter(
                    chunk_size=content_profile.normalize_chunk_size,
                    chunk_overlap=content_profile.normalize_chunk_overlap,
                    separators=["\n\n# ", "\n\n## ", "\n\n### ", "\n\n", ".\n", "\n", " ", ""],
                )
                docs_transformed = _prepare_documents_for_indexing(docs, splitter)
            docs_transformed = [doc for doc in docs_transformed if len(doc.page_content) > 10]
            total_chunks = len(docs_transformed)
            if total_chunks == 0:
                raise AppException("No chunks produced", 400, "no_chunks")
            _set_job_stage(job_repo, job, "structured")
            document.progress_percent = 40
            document_repo.update(document)

            batch_id = str(uuid.uuid4())
            for doc in docs_transformed:
                source_url = doc.metadata.get("source") or str(website_config.url)
                parsed = urlparse(source_url)
                doc.metadata.setdefault("source", source_url)
                doc.metadata.setdefault("title", "")
                doc.metadata["url"] = source_url
                doc.metadata["domain"] = parsed.netloc
                doc.metadata["crawl_depth"] = doc.metadata.get("crawl_depth", 1)
                doc.metadata["page_title"] = doc.metadata.get("title", "")

            try:
                validate_vector_store_settings(settings)
            except ValueError as exc:
                raise AppException("Vector store is not configured", 500, "vector_store_not_configured") from exc

            embeddings = get_embeddings_model(db)
            usage_model = _resolve_embedding_usage_model(db)
            embedding_model_name = _resolve_embedding_model_name(embeddings, usage_model)
            parser_version = str(getattr(settings, "PARSER_VERSION", "v1"))
            metadata_schema_version = str(getattr(settings, "METADATA_SCHEMA_VERSION", "v1"))
            sparse_schema_version = str(getattr(settings, "SPARSE_SCHEMA_VERSION", "v1"))
            retrieval_policy_version = str(getattr(settings, "RETRIEVAL_POLICY_VERSION", "v1"))
            retrieval_policy_version = f"{retrieval_policy_version}:{content_family}:{content_profile.version}"
            indexed_at = datetime.utcnow().isoformat()
            _apply_chunk_metadata(
                docs=docs_transformed,
                document_id=document.id,
                user_id=document.user_id,
                batch_id=batch_id,
                indexed_at=indexed_at,
                embedding_model_name=embedding_model_name,
                default_file_name=document.file_name or str(website_config.url),
                default_file_type="url",
                parser_version=parser_version,
                metadata_schema_version=metadata_schema_version,
                sparse_schema_version=sparse_schema_version,
                retrieval_policy_version=retrieval_policy_version,
            )
            _set_job_stage(job_repo, job, "normalized")
            normalized_uri = NormalizeStageService.persist_normalized_text(
                db=db,
                document=document,
                job_id=job.id,
                docs=docs_transformed,
            )
            artifact_types_seen.add("normalized_object")
            child_chunk_size = int(content_profile.child_chunk_size)
            child_chunk_overlap = int(content_profile.child_chunk_overlap)
            checksum_sha256, content_fingerprint = _document_checksums(docs_transformed)
            # M11: now that the source fingerprint exists, mark all stages
            # we've finished so far. raw/extracted/structured/normalized are
            # all derived from `docs_transformed`, so the same fingerprint
            # is the right anchor for them.
            for finished_stage in ("raw", "extracted", "structured", "normalized"):
                _mark_stage_completed(job_repo, job, finished_stage, content_fingerprint)
            job.source_checksum_sha256 = checksum_sha256
            job.source_fingerprint = content_fingerprint
            job_repo.update(job)
            previous_same_version = (
                db.execute(
                    select(DocumentVersion).where(
                        DocumentVersion.document_id == document.id,
                        DocumentVersion.content_fingerprint == content_fingerprint,
                        DocumentVersion.lifecycle_stage == "promoted",
                        DocumentVersion.soft_deleted.is_(False),
                    )
                )
                .scalars()
                .first()
            )
            latest_promoted_version = (
                db.execute(
                    select(DocumentVersion)
                    .where(
                        DocumentVersion.document_id == document.id,
                        DocumentVersion.lifecycle_stage == "promoted",
                        DocumentVersion.soft_deleted.is_(False),
                    )
                    .order_by(DocumentVersion.promoted_at.desc(), DocumentVersion.created_at.desc())
                    .limit(1)
                )
                .scalars()
                .first()
            )
            requires_reindex_by_policy = _reindex_required_by_policy(
                latest_promoted_version,
                embedding_model_name=embedding_model_name,
                parser_version=parser_version,
                metadata_schema_version=metadata_schema_version,
                sparse_schema_version=sparse_schema_version,
                retrieval_policy_version=retrieval_policy_version,
            )
            if previous_same_version:
                if requires_reindex_by_policy:
                    previous_same_version.reindex_required = True
                    db.add(previous_same_version)
                    db.commit()
                else:
                    previous_same_version.reindex_required = False
                    db.add(previous_same_version)
                    db.commit()
                document.status = "completed"
                document.progress_percent = 100
                document.error_message = None
                document.chunk_count = int(previous_same_version.child_count or 0)
                document_repo.update(document)
                _set_job_stage(job_repo, job, "promotion")
                job.status = "done"
                job_repo.update(job)
                job_repo.mark_completed(job)
                if not requires_reindex_by_policy:
                    return
            provisional_version_id = str(uuid.uuid4())
            parent_rows, child_docs, child_rows = _build_parent_child_documents(
                parent_docs=docs_transformed,
                document_id=document.id,
                user_id=document.user_id,
                document_version_id=provisional_version_id,
                child_chunk_size=child_chunk_size,
                child_chunk_overlap=child_chunk_overlap,
                document_file_name=str(getattr(document, "file_name", "") or ""),
            )
            if not child_docs:
                raise AppException("No child chunks produced", 400, "no_child_chunks")
            # Near-duplicate suppression before embedding: mark boilerplate chunks
            # (legal disclaimers, headers) that already exist as active chunks in
            # the tenant. Suppressed rows are kept in the manifest for audit but
            # excluded from embedding and never activated during promotion.
            try:
                from app.services.dedup_service import suppress_near_duplicates
                child_rows = suppress_near_duplicates(child_rows, document.user_id, db)
                suppressed_indices = {i for i, r in enumerate(child_rows) if r.get("is_near_duplicate")}
                if suppressed_indices:
                    child_docs = [doc for i, doc in enumerate(child_docs) if i not in suppressed_indices]
            except Exception as _dedup_exc:
                logger.warning("dedup.suppress failed (skipped): %s", _dedup_exc)
            _set_job_stage(job_repo, job, "sparse_assets")
            ChunkStageService.persist_parent_child_manifest(
                db=db,
                document=document,
                job_id=job.id,
                provisional_version_id=provisional_version_id,
                parent_rows=parent_rows,
                child_rows=child_rows,
                checksum_sha256=content_fingerprint,
            )
            artifact_types_seen.add("parent_child_rows")
            _mark_stage_completed(job_repo, job, "sparse_assets", content_fingerprint)
            total_chunks = len(child_docs)
            vector_repo = create_vector_repository(settings, embedding=embeddings)
            prompt_tokens = _estimate_embedding_tokens(child_docs)
            max_embed_tokens = int(getattr(settings, "ENTERPRISE_MAX_EMBED_TOKENS_PER_JOB", 2_000_000) or 2_000_000)
            if prompt_tokens > max_embed_tokens:
                raise AppException(
                    f"Embedding token budget exceeded ({prompt_tokens} > {max_embed_tokens})",
                    400,
                    "embedding_budget_exceeded",
                )
            _log_embedding_usage(
                db,
                request_type=REQUEST_TYPE_EMBEDDING,
                user_id=document.user_id,
                thread_id=document.id,
                run_id=job.id,
                prompt_tokens=prompt_tokens,
            )

            stored_ids: list[str] = []
            dense_artifact_for_resume = (
                db.execute(
                    select(IngestionArtifact)
                    .where(
                        IngestionArtifact.indexing_job_id == job.id,
                        IngestionArtifact.document_id == document.id,
                        IngestionArtifact.artifact_stage == "dense_assets",
                        IngestionArtifact.artifact_type == "vector_ids",
                    )
                    .order_by(IngestionArtifact.created_at.desc())
                    .limit(1)
                )
                .scalars()
                .first()
            )
            if _stage_rank(start_stage) >= _stage_rank("validation") and dense_artifact_for_resume:
                stored_ids = _load_vector_ids_from_manifest(dense_artifact_for_resume)
            if not stored_ids:
                batch_size = int(getattr(settings, "INDEX_BATCH_SIZE", 100) or 100)
                _set_job_stage(job_repo, job, "dense_assets")
                # Section-level delta: skip embedding unchanged parent sections
                # and clone their existing vectors instead of calling the API.
                # Falls back to full embed for non-pgvector backends.
                embed_docs, reuse_map = _delta_partition_children(
                    parent_rows=parent_rows,
                    child_docs=child_docs,
                    child_rows=child_rows,
                    prev_version=latest_promoted_version,
                    db=db,
                    vector_repo=vector_repo,
                    logger=logger,
                )
                cloned_ids = vector_repo.clone_embeddings(reuse_map)
                stored_ids.extend(cloned_ids)
                embed_total = len(embed_docs)
                for i in range(0, embed_total, batch_size):
                    batch = embed_docs[i : i + batch_size]
                    ids = vector_repo.safe_store_documents(batch)
                    stored_ids.extend(ids)
                    document.progress_percent = 40 + int(((i + len(batch)) / max(embed_total, 1)) * 55)
                    document_repo.update(document)
                    job_repo.heartbeat(
                        job,
                        lease_owner=worker_lease_owner,
                        lease_seconds=int(getattr(settings, "ENTERPRISE_JOB_LEASE_SECONDS", 300) or 300),
                    )

            validation_passed, validation_reason = _validation_gate(
                parent_rows,
                child_rows,
                child_docs,
                stored_vector_count=len(stored_ids),
                required_artifact_types=artifact_types_seen.union({"vector_ids"}),
            )
            _set_job_stage(job_repo, job, "validation")
            if not validation_passed:
                _persist_parent_child_records(
                    db=db,
                    document=document,
                    job=job,
                    document_version_id=provisional_version_id,
                    file_path=Path(str(website_config.url)),
                    normalized_object_uri=normalized_uri,
                    extracted_text_object_uri=extracted_uri,
                    embedding_model_name=embedding_model_name,
                    parser_version=parser_version,
                    metadata_schema_version=metadata_schema_version,
                    sparse_schema_version=sparse_schema_version,
                    retrieval_policy_version=retrieval_policy_version,
                    parent_rows=parent_rows,
                    child_rows=child_rows,
                    checksum_sha256=checksum_sha256,
                    content_fingerprint=content_fingerprint,
                    dense_asset_ready=bool(stored_ids),
                    sparse_asset_ready=True,
                    validation_passed=False,
                    lifecycle_stage="rolled_back",
                    ingestion_stage="validation",
                    promotion_status="partial_failed",
                    schema_compatibility=_schema_compatibility_state(
                        latest_promoted_version,
                        parser_version=parser_version,
                        metadata_schema_version=metadata_schema_version,
                        sparse_schema_version=sparse_schema_version,
                    ),
                    last_failure_stage="validation",
                    last_failure_reason=validation_reason,
                )
                raise AppException("Validation gate failed", 500, "validation_failed")

            document_version = _persist_parent_child_records(
                db=db,
                document=document,
                job=job,
                document_version_id=provisional_version_id,
                file_path=Path(str(website_config.url)),
                normalized_object_uri=normalized_uri,
                extracted_text_object_uri=extracted_uri,
                embedding_model_name=embedding_model_name,
                parser_version=parser_version,
                metadata_schema_version=metadata_schema_version,
                sparse_schema_version=sparse_schema_version,
                retrieval_policy_version=retrieval_policy_version,
                parent_rows=parent_rows,
                child_rows=child_rows,
                checksum_sha256=checksum_sha256,
                content_fingerprint=content_fingerprint,
                dense_asset_ready=True,
                sparse_asset_ready=True,
                validation_passed=True,
                lifecycle_stage="validated",
                ingestion_stage="validation",
                promotion_status="validated",
                schema_compatibility=_schema_compatibility_state(
                    latest_promoted_version,
                    parser_version=parser_version,
                    metadata_schema_version=metadata_schema_version,
                    sparse_schema_version=sparse_schema_version,
                ),
            )
            EmbedStageService.persist_vector_manifest(
                db=db,
                document=document,
                job_id=job.id,
                document_version_id=document_version.id,
                stored_ids=stored_ids,
                batch_id=batch_id,
            )
            artifact_types_seen.add("vector_ids")
            # M11: dense_assets + validation are both safe to mark here; the
            # validation gate above raised on failure, so reaching this line
            # means both are durable for this fingerprint.
            _mark_stage_completed(job_repo, job, "dense_assets", content_fingerprint)
            _mark_stage_completed(job_repo, job, "validation", content_fingerprint)
            _set_job_stage(job_repo, job, "promotion")
            if bool(getattr(settings, "ENTERPRISE_AUTO_PROMOTE_VALIDATED", False)):
                vector_repo.activate_batch(
                    document_id=document.id,
                    new_ids=stored_ids,
                    batch_id=batch_id,
                )
                _activate_document_version(db, document, document_version, vector_repo=vector_repo)
            else:
                document_version.lifecycle_stage = "validated"
                document_version.promotion_status = "validated"
                document_version.validated_at = datetime.utcnow()
                db.add(document_version)
                db.commit()
            document.progress_percent = 95
            document_repo.update(document)

            document.chunk_count = total_chunks
            document.status = "completed"
            document.progress_percent = 100
            document_repo.update(document)

            job.status = "done"
            job.resume_from_stage = None
            job_repo.update(job)
            job_repo.mark_completed(job)

            logger.info(
                "url_indexing.completed document_id=%s job_id=%s chunks=%s",
                document.id,
                job.id,
                document.chunk_count,
            )
            return
        except IndexingCancelled:
            # User-requested cancel for a URL ingest. Mirror the document
            # pipeline's cancel branch: mark cancelled, return cleanly,
            # no retries / no attempts increment.
            try:
                db.rollback()
            except Exception:
                logger.warning("url_indexing.rollback_failed document_id=%s job_id=%s", document_id, job_id, exc_info=True)
            try:
                with SessionLocal() as cancel_db:
                    document_repo = IngestRepository(cancel_db)
                    job_repo = IndexingJobRepository(cancel_db)
                    document = document_repo.get_by_id(document_id)
                    job = job_repo.get_by_id(job_id)
                    if document:
                        document.status = "cancelled"
                        document_repo.update(document)
                    if job:
                        job.status = "cancelled"
                        job.resume_from_stage = job.current_stage
                        job_repo.update(job)
            except Exception:
                logger.exception("url_indexing.cancel_update_failed document_id=%s job_id=%s", document_id, job_id)
            logger.info("url_indexing.cancelled document_id=%s job_id=%s", document_id, job_id)
            return
        except Exception as exc:
            # See process_document_indexing() for the rationale on why the
            # rollback + fresh-session pattern matters here too. The URL
            # pipeline shares the same per-stage commit shape, so the same
            # failure mode applies: a stage that raises mid-commit can
            # taint the session and break the failure-update path.
            try:
                db.rollback()
            except Exception:
                logger.warning("url_indexing.rollback_failed document_id=%s job_id=%s", document_id, job_id, exc_info=True)
            try:
                with SessionLocal() as failure_db:
                    document_repo = IngestRepository(failure_db)
                    job_repo = IndexingJobRepository(failure_db)
                    document = document_repo.get_by_id(document_id)
                    job = job_repo.get_by_id(job_id)
                    if document:
                        document.status = "failed"
                        document.error_message = str(exc)
                        document_repo.update(document)
                    if job:
                        job.status = "failed"
                        job.last_error_code = getattr(exc, "error_code", None) if hasattr(exc, "error_code") else None
                        job.retry_after_at = datetime.utcnow() + timedelta(seconds=min(2 ** attempt, 30))
                        job.resume_from_stage = job.current_stage
                        job_repo.update(job)
                        job_repo.increment_attempts(job)
            except Exception:
                logger.exception("url_indexing.update_failed document_id=%s job_id=%s", document_id, job_id)

            logger.exception(
                "url_indexing.error document_id=%s job_id=%s attempt=%s",
                document_id,
                job_id,
                attempt,
            )
            if attempt >= max_retries:
                raise
            backoff = min(2**attempt, 30)
            time.sleep(backoff)
        finally:
            db.close()
