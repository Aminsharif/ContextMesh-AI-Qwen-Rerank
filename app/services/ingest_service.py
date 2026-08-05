import logging
import re
import hashlib
import json
import shutil
from numbers import Integral
from datetime import date, datetime
from pathlib import Path
from urllib.parse import urlparse
from uuid import uuid4

from fastapi import UploadFile
import csv
import pandas as pd
from langchain_community.document_loaders import (
    CSVLoader,
    PyPDFLoader,
    RecursiveUrlLoader,
    SitemapLoader,
    TextLoader,
    UnstructuredExcelLoader,
    UnstructuredPDFLoader,
    UnstructuredPowerPointLoader,
    UnstructuredWordDocumentLoader,
    WebBaseLoader,
)
from langchain_text_splitters import RecursiveCharacterTextSplitter
from bs4 import BeautifulSoup, SoupStrainer
from langchain_core.documents import Document as LCDocument
from sqlalchemy import delete, func, select
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.core.exceptions import AppException
from app.ingest.config import IndexingStrategy, WebsiteConfig
from app.ingest.parser import langchain_docs_extractor
from app.models.document import Document
from app.models.document_acl import DocumentAcl
from app.models.document_version import DocumentVersion
from app.models.index_promotion import IndexPromotion
from app.models.indexing_job import IndexingJob
from app.models.ingestion_artifact import IngestionArtifact
from app.models.parent_node import ParentNode
from app.models.child_node import ChildNode
from app.models.resolved_acl_snapshot import ResolvedAclSnapshot
from app.models.retrieval_log import RetrievalLog
from app.models.usage_log import UsageLog, REQUEST_TYPE_EMBEDDING
from app.queue.redis_queue import enqueue_document_indexing, enqueue_url_indexing
from app.repositories.ingest_repository import IngestRepository
from app.repositories.indexing_job_repository import IndexingJobRepository
from app.repositories.vector_repository import create_vector_repository, validate_vector_store_settings
from app.schemas.ingest import IngestionRequest
from app.services import runtime_state_store
from app.worker.indexing_profiles import resolve_content_family, resolve_index_profile

ALLOWED_EXTENSIONS = {".pdf", ".docx", ".txt", ".xlsx", ".doc", ".xls", ".csv", ".pptx", ".ppt"}

MARKDOWN_HEADING_RE = re.compile(r"^\s{0,3}#{1,6}\s+(.+?)\s*$")
SECTION_WRAP_RE = re.compile(r"^\s*[=\-]{2,}\s*(.+?)\s*[=\-]{2,}\s*$")
NUMBERED_HEADING_RE = re.compile(r"^\s*(\d+(\.\d+){0,3})[\)\.\-:]\s+(.+?)\s*$")
UPPER_HEADING_RE = re.compile(r"^[A-Z][A-Z\s]{4,49}$")
ACADEMIC_NUMBERED_HEADING_RE = re.compile(r"^\d+\s+[A-Z].*$")
ACADEMIC_TITLE_HEADING_RE = re.compile(r"^[A-Z][A-Za-z\s]{3,50}$")
PAGE_MARKER_RE = re.compile(r"^(?:page\s*)?\d{1,4}$", re.IGNORECASE)
HTML_HEADING_RE = re.compile(r"<h[1-4][^>]*>(.*?)</h[1-4]>", re.IGNORECASE | re.DOTALL)


def _load_vector_ids_from_artifact_manifest(artifact: IngestionArtifact | None) -> list[str]:
    if artifact is None:
        return []
    object_uri = str(getattr(artifact, "object_uri", "") or "")
    if not object_uri:
        return []
    path = Path(object_uri)
    if not path.exists() or not path.is_file():
        return []
    try:
        payload = json.loads(path.read_text(encoding="utf-8"))
    except Exception:
        return []
    if not isinstance(payload, dict):
        return []
    raw_ids = payload.get("ids")
    if not isinstance(raw_ids, list):
        return []
    return [str(item) for item in raw_ids if str(item)]


def _dense_revision_id(document_id: str, document_version_id: str) -> str:
    return f"dense:{document_id}:{document_version_id}"


def _sparse_revision_id(document_id: str, document_version_id: str) -> str:
    return f"sparse:{document_id}:{document_version_id}"


def _file_type_from_path(path: Path) -> str:
    ext = path.suffix.lower().lstrip(".")
    if ext in {"xls", "xlsx"}:
        return "excel"
    return ext


def _looks_like_real_table(rows: list[list]) -> bool:
    """True iff `rows` plausibly represents an actual tabular block.

    pdfplumber's text strategy will happily wrap regular paragraphs as
    "tables" (one cell per line), so we filter:
      - require at least 2 rows
      - require at least one row with >= 2 non-empty cells in distinct
        columns (i.e. the layout actually has columns, not just stacked
        prose)
      - cells must average short — long cells indicate paragraphs that
        accidentally aligned with column boundaries.
    Returns False for anything that fails these — those rows go back into
    the page's text via PyMuPDF, so no content is lost.
    """
    if not rows or len(rows) < 2:
        return False
    multi_col_rows = 0
    total_chars = 0
    total_cells = 0
    for row in rows:
        if not row:
            continue
        non_empty = [c for c in row if c and str(c).strip()]
        if len(non_empty) >= 2:
            multi_col_rows += 1
        for c in non_empty:
            total_chars += len(str(c))
            total_cells += 1
    if multi_col_rows < 2:
        return False
    avg_cell_len = total_chars / max(1, total_cells)
    return avg_cell_len <= 60


def _table_to_markdown(rows: list[list], label: str) -> str:
    """Render a table as a fenced markdown block prefixed with `label`.

    The label is included as a header line so retrieval can match queries
    like "Table 1" without depending on the original PDF text positioning.
    """
    if not rows:
        return ""
    max_cols = max((len(r) for r in rows if r), default=0)
    if max_cols == 0:
        return ""
    norm: list[list[str]] = []
    for row in rows:
        if not row:
            continue
        cells = [(str(c).replace("\n", " ").strip() if c is not None else "") for c in row]
        cells += [""] * (max_cols - len(cells))
        norm.append(cells)
    if not norm:
        return ""
    header = norm[0]
    body = norm[1:]
    out = [label]
    out.append("| " + " | ".join(header) + " |")
    out.append("| " + " | ".join(["---"] * max_cols) + " |")
    for row in body:
        out.append("| " + " | ".join(row) + " |")
    return "\n".join(out)


class _RichPDFLoader:
    """PDF loader that captures text + tables + figure markers per page.

    Why this exists: PyPDFLoader emits one Document per page using pypdf's
    flat text walk, which interleaves multi-column layouts and never
    surfaces tables with whitespace-only column rules (e.g. the Attention
    paper's Table 1 / Table 2). UnstructuredPDFLoader(strategy="hi_res")
    would do better, but it depends on `pi_heif` and `detectron2` which
    are not installed in every deployment, so the loader falls back to
    PyPDFLoader and the figure/table content is dropped on the floor.

    This loader uses:
      - PyMuPDF for primary text extraction (better column reading order
        and Unicode handling than pypdf).
      - pdfplumber to detect tables; only blocks that pass
        `_looks_like_real_table` are emitted to avoid treating prose as
        tables. Detected tables are rendered as markdown and appended
        to the page text so they survive chunking.
      - Image counting via PyMuPDF: we cannot extract raster-only figure
        labels without OCR, but we annotate "[Page N: M figure(s)]" so
        downstream chunks know there's a figure with caption text nearby.

    Falls back to PyPDFLoader if pymupdf or pdfplumber aren't importable
    so the rest of the codebase keeps working in minimal environments.
    """

    def __init__(self, path: str):
        self.path = str(path)

    def load(self) -> list[LCDocument]:
        try:
            import pymupdf  # type: ignore
            import pdfplumber  # type: ignore
        except Exception as exc:  # noqa: BLE001 — best-effort fallback
            logging.getLogger(__name__).warning(
                "RichPDFLoader: pymupdf/pdfplumber unavailable (%s); "
                "falling back to PyPDFLoader",
                exc,
            )
            return PyPDFLoader(self.path).load()

        documents: list[LCDocument] = []
        mu_doc = pymupdf.open(self.path)
        try:
            with pdfplumber.open(self.path) as pl_doc:
                for pidx in range(len(mu_doc)):
                    page = mu_doc[pidx]
                    page_text = page.get_text("text") or ""

                    table_blocks: list[str] = []
                    if pidx < len(pl_doc.pages):
                        pl_page = pl_doc.pages[pidx]
                        # Try lines-strategy first (works for ruled tables),
                        # then fall back to text-strategy for whitespace-only
                        # tables — but always run real-table filter so we
                        # don't pollute chunks with prose.
                        candidate_tables: list[list[list]] = []
                        try:
                            for t in (pl_page.find_tables() or []):
                                rows = t.extract() or []
                                if rows:
                                    candidate_tables.append(rows)
                        except Exception:
                            candidate_tables = []
                        if not candidate_tables:
                            try:
                                text_tables = pl_page.extract_tables(table_settings={
                                    "vertical_strategy": "text",
                                    "horizontal_strategy": "text",
                                    "snap_tolerance": 4,
                                    "join_tolerance": 4,
                                }) or []
                                for rows in text_tables:
                                    if rows:
                                        candidate_tables.append(rows)
                            except Exception:
                                pass
                        ti = 0
                        for rows in candidate_tables:
                            if not _looks_like_real_table(rows):
                                continue
                            ti += 1
                            md = _table_to_markdown(
                                rows, label=f"Table[p{pidx + 1}.{ti}]"
                            )
                            if md:
                                table_blocks.append(md)

                    images = page.get_images() or []
                    image_marker = ""
                    if images:
                        image_marker = (
                            f"\n\n[Page {pidx + 1}: {len(images)} figure/image(s) "
                            f"present; refer to the surrounding caption text.]"
                        )

                    pieces: list[str] = []
                    if page_text.strip():
                        pieces.append(page_text)
                    if table_blocks:
                        pieces.append("\n\n".join(table_blocks))
                    if image_marker:
                        pieces.append(image_marker)

                    full = "\n\n".join(pieces).strip()
                    if not full:
                        continue
                    documents.append(
                        LCDocument(
                            page_content=full,
                            metadata={
                                "source": self.path,
                                "page": pidx,
                                "page_number": pidx + 1,
                                "images_on_page": len(images),
                                "tables_on_page": len(table_blocks),
                            },
                        )
                    )
        finally:
            mu_doc.close()
        if not documents:
            # PDF had no extractable text via pymupdf — last-ditch fallback.
            return PyPDFLoader(self.path).load()
        return documents


def _build_loader(path: Path):
    ext = path.suffix.lower()
    if ext == ".pdf":
        # RichPDFLoader is the primary PDF path: it captures table content
        # and image markers that PyPDFLoader silently drops. UnstructuredPDFLoader
        # is no longer the default because it requires `pi_heif` /
        # `detectron2` and silently falls back to flat-text extraction
        # when those aren't installed, which was hiding the missing-table /
        # missing-figure-caption bug.
        return _RichPDFLoader(str(path))
    if ext in {".doc", ".docx"}:
        return UnstructuredWordDocumentLoader(str(path))
    if ext in {".ppt", ".pptx"}:
        return UnstructuredPowerPointLoader(str(path))
    if ext in {".xls", ".xlsx"}:
        return UnstructuredExcelLoader(str(path))
    if ext == ".csv":
        return CSVLoader(str(path))
    return TextLoader(str(path), encoding="utf-8")


def _clean_section_text(value: str | None) -> str:
    if value is None:
        return ""
    normalized = " ".join(str(value).replace("\u200b", " ").split())
    return normalized.strip(":-#=*[]() \t\r\n")


def _section_from_line(line: str) -> str:
    candidate = _clean_section_text(line)
    if not candidate:
        return ""
    if PAGE_MARKER_RE.match(candidate):
        return ""
    markdown_match = MARKDOWN_HEADING_RE.match(candidate)
    if markdown_match:
        return _clean_section_text(markdown_match.group(1))
    wrapped_match = SECTION_WRAP_RE.match(candidate)
    if wrapped_match:
        return _clean_section_text(wrapped_match.group(1))
    numbered_match = NUMBERED_HEADING_RE.match(candidate)
    if numbered_match:
        return _clean_section_text(numbered_match.group(3))
    if ACADEMIC_NUMBERED_HEADING_RE.match(candidate):
        collapsed = re.sub(r"^\d+(\.\d+)*\s+", "", candidate)
        return _clean_section_text(collapsed)
    if UPPER_HEADING_RE.match(candidate):
        return _clean_section_text(candidate.title())
    if ACADEMIC_TITLE_HEADING_RE.match(candidate):
        return _clean_section_text(candidate)
    if 1 <= len(candidate.split()) <= 10 and len(candidate) <= 80 and candidate.endswith(":"):
        return _clean_section_text(candidate[:-1])
    return ""


def _extract_font_size_from_metadata(metadata: dict) -> float | None:
    value = metadata.get("font_size")
    try:
        if value is not None:
            return float(value)
    except Exception:
        pass
    html = metadata.get("text_as_html")
    if isinstance(html, str):
        match = re.search(r"font-size\s*:\s*([0-9]+(?:\.[0-9]+)?)", html, re.IGNORECASE)
        if match:
            try:
                return float(match.group(1))
            except Exception:
                return None
    return None


def _is_bold_from_metadata(metadata: dict) -> bool:
    if bool(metadata.get("is_bold")):
        return True
    emphasized = metadata.get("emphasized_text_contents")
    if isinstance(emphasized, list) and emphasized:
        return True
    html = metadata.get("text_as_html")
    if isinstance(html, str):
        if re.search(r"<\s*(?:b|strong)\b", html, re.IGNORECASE):
            return True
        weight_match = re.search(r"font-weight\s*:\s*([0-9]+|bold)", html, re.IGNORECASE)
        if weight_match:
            value = weight_match.group(1).lower()
            if value == "bold":
                return True
            try:
                return int(value) >= 600
            except Exception:
                return False
    return False


def _pdf_section_detection_stats(docs: list[LCDocument]) -> dict[str, float]:
    sizes: list[float] = []
    for doc in docs:
        metadata = doc.metadata if isinstance(doc.metadata, dict) else {}
        size = _extract_font_size_from_metadata(metadata)
        if size is not None and size > 0:
            sizes.append(size)
    if not sizes:
        return {"avg_font_size": 0.0}
    return {"avg_font_size": sum(sizes) / len(sizes)}


def _extract_section_from_text(text: str) -> str:
    if not text:
        return ""
    lines = [line.strip() for line in text.splitlines() if line and line.strip()]
    for line in lines[:80]:
        section = _section_from_line(line)
        if section:
            return section
    return ""


def _extract_html_sections(soup: BeautifulSoup) -> tuple[str, list[str]]:
    headings: list[str] = []
    for tag_name in ("h1", "h2", "h3", "h4"):
        for tag in soup.find_all(tag_name):
            text = _clean_section_text(tag.get_text(" ", strip=True))
            if text:
                headings.append(text)
    deduped = list(dict.fromkeys(headings))
    return (deduped[0] if deduped else ""), deduped


def _extract_docx_headings(path: Path) -> list[str]:
    try:
        from docx import Document as DocxDocument
    except Exception:
        return []
    try:
        document = DocxDocument(str(path))
    except Exception:
        return []
    headings: list[str] = []
    for paragraph in document.paragraphs:
        text = _clean_section_text(paragraph.text)
        if not text:
            continue
        style_name = (getattr(paragraph.style, "name", "") or "").strip().lower()
        is_heading_style = style_name.startswith("heading")
        is_numbered = bool(NUMBERED_HEADING_RE.match(text))
        run_font_sizes = [run.font.size.pt for run in paragraph.runs if getattr(run.font, "size", None)]
        has_bold = any(bool(run.bold) for run in paragraph.runs)
        has_large_font = any(size and size >= 13 for size in run_font_sizes)
        if is_heading_style or is_numbered or ((has_bold or has_large_font) and len(text.split()) <= 14):
            headings.append(text)
    return list(dict.fromkeys(headings))


def _detect_section_for_document(
    doc: LCDocument,
    file_type: str,
    docx_headings: list[str] | None = None,
    pdf_stats: dict[str, float] | None = None,
) -> str:
    metadata = doc.metadata if isinstance(doc.metadata, dict) else {}
    if metadata.get("section"):
        section_value = _clean_section_text(str(metadata.get("section")))
        if section_value and not PAGE_MARKER_RE.match(section_value):
            return section_value
    if file_type == "url":
        for key in ("h1", "page_title", "title"):
            value = metadata.get(key)
            cleaned = _clean_section_text(str(value)) if value is not None else ""
            if cleaned:
                return cleaned
        html = metadata.get("html")
        if isinstance(html, str):
            html_match = HTML_HEADING_RE.search(html)
            if html_match:
                soup = BeautifulSoup(html_match.group(1), "lxml")
                heading = _clean_section_text(soup.get_text(" ", strip=True))
                if heading:
                    return heading
    if file_type in {"doc", "docx"} and docx_headings:
        content_lower = (doc.page_content or "").lower()
        for heading in docx_headings:
            if heading.lower() in content_lower:
                return heading
        if docx_headings:
            return docx_headings[0]
    if file_type == "pdf":
        avg_font_size = float((pdf_stats or {}).get("avg_font_size") or 0.0)
        font_size = _extract_font_size_from_metadata(metadata) or 0.0
        is_bold = _is_bold_from_metadata(metadata)
        candidate = _section_from_line(doc.page_content or "")
        if candidate and not PAGE_MARKER_RE.match(candidate):
            if (font_size > avg_font_size and is_bold) or ACADEMIC_NUMBERED_HEADING_RE.match((doc.page_content or "").strip()):
                return candidate
            category = str(metadata.get("category") or "").strip().lower()
            if category in {"title", "header", "heading", "section-header"}:
                return candidate
    if file_type in {"pdf", "doc", "docx", "txt", "ppt", "pptx", "url"}:
        category = str(metadata.get("category") or "").strip().lower()
        if category in {"title", "header", "heading", "section-header"}:
            direct = _clean_section_text(doc.page_content)
            if direct and not PAGE_MARKER_RE.match(direct):
                return direct
        text_section = _extract_section_from_text(doc.page_content or "")
        if text_section and not PAGE_MARKER_RE.match(text_section):
            return text_section
    return ""


def _normalize_cell_value(value):
    if pd.isna(value):
        return None
    if isinstance(value, str):
        trimmed = value.strip()
        return trimmed if trimmed else None
    if isinstance(value, (datetime, date)):
        return value.isoformat()
    if hasattr(value, "item"):
        try:
            return value.item()
        except Exception:
            pass
    return value


def _normalize_dataframe(df: pd.DataFrame) -> pd.DataFrame:
    normalized = df.copy()
    normalized.columns = [str(col).strip() for col in normalized.columns]
    return normalized


def _detect_header_row(raw_df: pd.DataFrame) -> int:
    if raw_df.empty:
        return 0
    max_rows = min(10, len(raw_df.index))
    best_index = 0
    best_score = -1.0
    strict_candidates: list[int] = []
    scored_candidates: list[tuple[int, float]] = []
    for idx in range(max_rows):
        row = raw_df.iloc[idx]
        values = [_normalize_cell_value(value) for value in row.tolist()]
        non_null = [value for value in values if value not in (None, "")]
        non_null_count = len(non_null)
        if non_null_count == 0:
            continue
        text_count = sum(1 for value in non_null if isinstance(value, str))
        alpha_cells = sum(
            1
            for value in non_null
            if isinstance(value, str) and any(char.isalpha() for char in value)
        )
        numeric_count = sum(1 for value in non_null if isinstance(value, (int, float)))
        text_ratio = text_count / non_null_count
        alpha_ratio = alpha_cells / non_null_count
        numeric_ratio = numeric_count / non_null_count
        unique_count = len(set(non_null))
        score = text_ratio * 2.0 + unique_count * 0.1 + non_null_count * 0.05 - numeric_ratio * 0.5
        if alpha_ratio >= 0.6 and numeric_ratio <= 0.3 and non_null_count >= 3:
            strict_candidates.append(idx)
        if alpha_ratio >= 0.4 and non_null_count >= 2:
            scored_candidates.append((idx, score))
        if score > best_score:
            best_score = score
            best_index = idx
    if best_score <= 0:
        return 0
    if strict_candidates:
        for idx in strict_candidates:
            next_idx = idx + 1
            while next_idx < max_rows:
                next_row = raw_df.iloc[next_idx]
                next_values = [_normalize_cell_value(value) for value in next_row.tolist()]
                next_non_null = [value for value in next_values if value not in (None, "")]
                if not next_non_null:
                    next_idx += 1
                    continue
                next_numeric = sum(
                    1 for value in next_non_null if isinstance(value, (int, float))
                )
                next_text = sum(
                    1 for value in next_non_null if isinstance(value, str)
                )
                next_numeric_ratio = next_numeric / len(next_non_null)
                next_text_ratio = next_text / len(next_non_null)
                if next_numeric_ratio >= 0.3 or next_text_ratio <= 0.6:
                    return idx
                break
        return strict_candidates[0]
    if scored_candidates:
        candidate_scores = [score for _, score in scored_candidates]
        threshold = max(candidate_scores) * 0.9
        for idx, score in scored_candidates:
            if score >= threshold:
                return idx
    return best_index


def _make_unique_headers(headers: list[str]) -> list[str]:
    seen: dict[str, int] = {}
    unique_headers: list[str] = []
    for header in headers:
        base = header or "Column"
        count = seen.get(base, 0) + 1
        seen[base] = count
        name = base if count == 1 else f"{base}_{count}"
        unique_headers.append(name)
    return unique_headers


def _apply_detected_header(raw_df: pd.DataFrame) -> pd.DataFrame:
    if raw_df.empty:
        return raw_df
    header_row_index = _detect_header_row(raw_df)
    header_row = raw_df.iloc[header_row_index]
    header_values = [_normalize_cell_value(value) for value in header_row.tolist()]
    headers = [
        str(value).strip() if value not in (None, "") else f"Column_{index + 1}"
        for index, value in enumerate(header_values)
    ]
    headers = _make_unique_headers(headers)
    first_data_row_index = None
    for idx in range(header_row_index + 1, len(raw_df.index)):
        row_values = [_normalize_cell_value(value) for value in raw_df.iloc[idx].tolist()]
        if any(value not in (None, "") for value in row_values):
            first_data_row_index = idx
            break
    logging.getLogger(__name__).info(
        "ingest.detected_header header_row=%s first_data_row=%s columns=%s rows=%s",
        header_row_index + 1,
        (first_data_row_index + 1) if first_data_row_index is not None else None,
        len(headers),
        len(raw_df.index),
    )
    data_df = raw_df.iloc[header_row_index + 1 :]
    data_df.columns = headers
    return data_df


def _filter_documents_by_domain(documents: list[LCDocument], allowed_domains: list[str] | None) -> list[LCDocument]:
    if not allowed_domains:
        return documents
    filtered = []
    normalized_domains = [domain.lower().lstrip(".") for domain in allowed_domains]
    for doc in documents:
        source = doc.metadata.get("source") or ""
        parsed = urlparse(source)
        host = parsed.netloc.lower()
        if any(host == domain or host.endswith(f".{domain}") for domain in normalized_domains):
            filtered.append(doc)
    return filtered


def _build_recursive_loader(url: str, max_depth: int, extractor, exclude_dirs: list[str]):
    try:
        return RecursiveUrlLoader(
            url=url,
            max_depth=max_depth,
            extractor=extractor,
            use_async=True,
            exclude_dirs=exclude_dirs,
        )
    except TypeError:
        return RecursiveUrlLoader(url=url)


def _detect_csv_format(path: Path) -> tuple[str, str]:
    sample_bytes = path.read_bytes()[:4096]
    detected_encoding = None
    decoded_sample = None
    for encoding in ("utf-8", "utf-8-sig", "latin-1"):
        try:
            decoded_sample = sample_bytes.decode(encoding)
            detected_encoding = encoding
            break
        except UnicodeDecodeError:
            continue
    if decoded_sample is None:
        detected_encoding = "latin-1"
        decoded_sample = sample_bytes.decode("latin-1", errors="replace")
    sniffer = csv.Sniffer()
    delimiter = ","
    try:
        dialect = sniffer.sniff(decoded_sample, delimiters=[",", ";", "|", "\t"])
        delimiter = dialect.delimiter
    except Exception:
        delimiter = ","
    return detected_encoding, delimiter


def _load_csv_dataframe(path: Path) -> pd.DataFrame:
    encoding, delimiter = _detect_csv_format(path)
    raw_df = pd.read_csv(
        path,
        encoding=encoding,
        delimiter=delimiter,
        engine="python",
        header=None,
        encoding_errors="replace",
        on_bad_lines="skip",
    )
    return raw_df


def _normalize_csv_dataframe(df: pd.DataFrame) -> pd.DataFrame:
    normalized = _normalize_dataframe(df)
    for col in normalized.columns:
        normalized[col] = normalized[col].apply(_normalize_cell_value)
    for col in normalized.columns:
        series = normalized[col]
        if series.dtype == object:
            normalized[col] = pd.to_numeric(series, errors="ignore")
    return normalized


def _csv_rows_to_documents(
    df: pd.DataFrame,
    base_metadata: dict,
) -> list[LCDocument]:
    documents: list[LCDocument] = []
    columns = list(df.columns)
    for position, (row_index, row) in enumerate(df.iterrows()):
        row_values = {col: _normalize_cell_value(row[col]) for col in columns}
        if all(value in (None, "") for value in row_values.values()):
            continue
        content_lines = [f"{col}: {value}" for col, value in row_values.items() if value not in (None, "")]
        if not content_lines:
            continue
        row_number = row_index + 1 if isinstance(row_index, Integral) else position + 1
        content = "\n".join([f"Row: {row_number}", *content_lines])
        metadata = {
            **base_metadata,
            "row_index": row_number,
            "source": "csv",
            "columns": columns,
        }
        for col, value in row_values.items():
            key = col
            if key in metadata:
                key = f"col_{key}"
            metadata[key] = value
        documents.append(LCDocument(page_content=content, metadata=metadata))
    return documents


def _chunk_large_documents(
    documents: list[LCDocument],
    chunk_size: int,
    chunk_overlap: int,
    token_threshold: int = 1000,
) -> list[LCDocument]:
    splitter = RecursiveCharacterTextSplitter(
        chunk_size=chunk_size,
        chunk_overlap=chunk_overlap,
    )
    chunked: list[LCDocument] = []
    for doc in documents:
        if len(doc.page_content.split()) <= token_threshold:
            chunked.append(doc)
            continue
        chunks = splitter.split_text(doc.page_content)
        for index, chunk in enumerate(chunks, start=1):
            metadata = dict(doc.metadata)
            metadata["chunk_index"] = index
            chunked.append(LCDocument(page_content=chunk, metadata=metadata))
    return chunked


def _load_csv_documents(
    path: Path,
    user_id: str,
    document_id: str,
) -> list[LCDocument]:
    settings = get_settings()
    profile = resolve_index_profile(settings, resolve_content_family("csv"))
    max_bytes = settings.FILE_UPLOAD_MAX_MB * 1024 * 1024
    if path.stat().st_size > max_bytes:
        raise AppException("CSV exceeds upload size limit", 413, "file_too_large")
    raw_df = _load_csv_dataframe(path)
    header_df = _apply_detected_header(raw_df)
    normalized = _normalize_csv_dataframe(header_df)
    base_metadata = {
        "document_id": document_id,
        "file_id": document_id,
        "user_id": user_id,
        "tenant_id": user_id,
        "file_name": path.name,
        "file_type": "csv",
        "file_size": path.stat().st_size,
        "source": str(path),
    }
    documents = _csv_rows_to_documents(normalized, base_metadata)
    documents = _chunk_large_documents(
        documents,
        chunk_size=profile.normalize_chunk_size,
        chunk_overlap=profile.normalize_chunk_overlap,
    )
    for doc in documents:
        metadata = doc.metadata if isinstance(doc.metadata, dict) else {}
        metadata["content_family"] = profile.family
        metadata["profile_version"] = profile.version
        doc.metadata = metadata
    return documents


def _excel_sheet_to_documents(
    sheet_name: str,
    df: pd.DataFrame,
    base_metadata: dict,
) -> list[LCDocument]:
    documents: list[LCDocument] = []
    if df.empty:
        return documents
    columns = list(df.columns)
    for position, (row_index, row) in enumerate(df.iterrows()):
        row_values = {col: _normalize_cell_value(row[col]) for col in columns}
        if all(value in (None, "") for value in row_values.values()):
            continue
        content_lines = [f"{col}: {value}" for col, value in row_values.items() if value not in (None, "")]
        if not content_lines:
            continue
        row_number = row_index + 1 if isinstance(row_index, Integral) else position + 1
        content = "\n".join([f"Sheet: {sheet_name}", f"Row: {row_number}", *content_lines])
        metadata = {
            **base_metadata,
            "sheet_name": sheet_name,
            "row_index": row_number,
        }
        for col, value in row_values.items():
            key = col
            if key in metadata:
                key = f"col_{key}"
            metadata[key] = value
        documents.append(LCDocument(page_content=content, metadata=metadata))
    return documents


def _excel_sheet_summary_documents(
    sheet_name: str,
    df: pd.DataFrame,
    base_metadata: dict,
) -> list[LCDocument]:
    documents: list[LCDocument] = []
    columns = list(df.columns)
    row_count = len(df.index)
    sheet_summary = "\n".join(
        [
            "Sheet Summary",
            f"Sheet: {sheet_name}",
            f"Rows: {row_count}",
            f"Columns: {', '.join(columns)}",
        ]
    )
    documents.append(
        LCDocument(
            page_content=sheet_summary,
            metadata={**base_metadata, "sheet_name": sheet_name, "summary_type": "sheet"},
        )
    )
    column_lines = []
    for col in columns:
        series = df[col]
        non_null = series.notna().sum()
        dtype = str(series.dtype)
        column_lines.append(f"{col}: dtype={dtype}, non_null={non_null}")
    column_summary = "\n".join(
        ["Column Summary", f"Sheet: {sheet_name}", *column_lines]
    )
    documents.append(
        LCDocument(
            page_content=column_summary,
            metadata={**base_metadata, "sheet_name": sheet_name, "summary_type": "columns"},
        )
    )
    return documents


def _load_excel_documents(
    path: Path,
    user_id: str,
    document_id: str,
) -> list[LCDocument]:
    settings = get_settings()
    profile = resolve_index_profile(settings, resolve_content_family("excel"))
    engine = "xlrd" if path.suffix.lower() == ".xls" else "openpyxl"
    sheets = pd.read_excel(path, sheet_name=None, engine=engine, header=None)
    documents: list[LCDocument] = []
    base_metadata = {
        "document_id": document_id,
        "user_id": user_id,
        "file_name": path.name,
        "file_type": "excel",
        "file_size": path.stat().st_size,
        "source": str(path),
    }
    for sheet_name, raw_df in sheets.items():
        header_df = _apply_detected_header(raw_df)
        df = _normalize_dataframe(header_df)
        if df.empty:
            continue
        documents.extend(_excel_sheet_to_documents(sheet_name, df, base_metadata))
        documents.extend(_excel_sheet_summary_documents(sheet_name, df, base_metadata))
    documents = _chunk_large_documents(
        documents,
        chunk_size=profile.normalize_chunk_size,
        chunk_overlap=profile.normalize_chunk_overlap,
    )
    for doc in documents:
        metadata = doc.metadata if isinstance(doc.metadata, dict) else {}
        metadata["content_family"] = profile.family
        metadata["profile_version"] = profile.version
        doc.metadata = metadata
    return documents


def load_documents_from_files(
    file_paths: list[str],
    user_id: str,
    document_id: str,
):
    documents = []
    for file_path in file_paths:
        path = Path(file_path)
        if not path.exists():
            continue
        file_type = _file_type_from_path(path)
        docx_headings = _extract_docx_headings(path) if file_type == "docx" else []
        if file_type == "excel":
            items = _load_excel_documents(path, user_id, document_id)
            documents.extend(items)
            continue
        if file_type == "csv":
            items = _load_csv_documents(path, user_id, document_id)
            documents.extend(items)
            continue
        loader = _build_loader(path)
        try:
            items = loader.load()
        except Exception as exc:
            if file_type != "pdf":
                raise
            logging.getLogger(__name__).warning(
                "PDF unstructured load failed, falling back to PyPDFLoader: %s",
                exc,
            )
            items = PyPDFLoader(str(path)).load()
        pdf_stats = _pdf_section_detection_stats(items) if file_type == "pdf" else None
        for doc in items:
            doc.metadata["document_id"] = document_id
            doc.metadata["user_id"] = user_id
            doc.metadata["file_name"] = path.name
            doc.metadata["file_type"] = file_type
            doc.metadata["file_size"] = path.stat().st_size
            doc.metadata.setdefault("source", str(path))
            section = _detect_section_for_document(
                doc,
                file_type,
                docx_headings=docx_headings,
                pdf_stats=pdf_stats,
            )
            if section:
                doc.metadata["section"] = section
        documents.extend(items)
    return documents


class IngestionService:
    @staticmethod
    def metadata_extractor(meta: dict, soup: BeautifulSoup) -> dict:
        title = soup.find("title")
        description = soup.find("meta", attrs={"name": "description"})
        html = soup.find("html")
        primary_heading, headings = _extract_html_sections(soup)
        heading_payload = {f"h{index + 1}": value for index, value in enumerate(headings[:4])}
        return {
            "source": meta.get("loc", ""),
            "title": title.get_text() if title else "",
            "description": description.get("content", "") if description else "",
            "language": html.get("lang", "") if html else "",
            "section": primary_heading or "",
            **heading_payload,
            **meta,
        }

    def _extract_domain_from_url(self, url: str) -> str:
        parsed = urlparse(url)
        return parsed.netloc.replace("www.", "").replace(".", "_")

    def _create_index_name(self, url: str, strategy: IndexingStrategy, index_name: str | None) -> str:
        if index_name:
            return index_name
        domain = self._extract_domain_from_url(url)
        return f"{domain}_{strategy}"

    def _candidate_sitemaps(self, url: str) -> list[str]:
        parsed = urlparse(url)
        base_domain = f"{parsed.scheme}://{parsed.netloc}"
        common_paths = [
            "/sitemap.xml",
            "/sitemap_index.xml",
            "/sitemap",
            "/sitemap.php",
            "/sitemap.txt",
            "/sitemap.xml.gz",
            "/sitemap1.xml",
            "/post-sitemap.xml",
            "/page-sitemap.xml",
            "/wp-sitemap.xml",
        ]
        candidates = [f"{base_domain}{path}" for path in common_paths]
        if parsed.path and parsed.path != "/":
            base_path = parsed.path.rsplit("/", 1)[0]
            for path in common_paths:
                candidates.append(f"{base_domain}{base_path}{path}")
        return list(dict.fromkeys(candidates))

    def load_documents(self, config: WebsiteConfig):
        documents: list = []
        if config.strategy == IndexingStrategy.SITEMAP:
            for sitemap_url in self._candidate_sitemaps(str(config.url)):
                try:
                    loader = SitemapLoader(
                        sitemap_url,
                        filter_urls=config.filter_urls or [str(config.url)],
                        parsing_function=langchain_docs_extractor,
                        default_parser="lxml",
                        bs_kwargs={
                            "parse_only": SoupStrainer(
                                name=("article", "title", "html", "lang", "content", "main", "body")
                            ),
                        },
                        meta_function=self.metadata_extractor,
                        continue_on_failure=True,
                        requests_per_second=2,
                    )
                    documents = loader.load()
                except Exception as exc:
                    logging.getLogger(__name__).warning(
                        "ingest.sitemap_failed url=%s error=%s", sitemap_url, exc
                    )
                    documents = []
                if documents:
                    break
            if not documents:
                config.strategy = IndexingStrategy.RECURSIVE

        if config.strategy == IndexingStrategy.RECURSIVE:
            parsed = urlparse(str(config.url))
            exclude_dirs = config.exclude_patterns or [
                "*/login*",
                "*/signup*",
                "*/logout*",
                "*/admin*",
                "*/wp-admin*",
            ]
            loader = _build_recursive_loader(
                url=str(config.url),
                max_depth=config.max_depth or 2,
                extractor=langchain_docs_extractor,
                exclude_dirs=exclude_dirs,
            )
            documents = loader.load()
            documents = _filter_documents_by_domain(documents, config.allowed_domains)

        if not documents:
            loader = WebBaseLoader([str(config.url)])
            documents = loader.load()

        for doc in documents:
            doc.metadata.setdefault("source", str(config.url))
            doc.metadata.setdefault("file_type", "url")
            section = _detect_section_for_document(doc, "url")
            if section:
                doc.metadata["section"] = section
        return documents

    def ingest_website(self, config: WebsiteConfig, force_update: bool = False) -> dict:
        docs = self.load_documents(config)
        splitter = RecursiveCharacterTextSplitter(
            chunk_size=config.chunk_size or 4000,
            chunk_overlap=config.chunk_overlap or 200,
        )
        docs_transformed = splitter.split_documents(docs) if docs else []
        docs_transformed = [doc for doc in docs_transformed if len(doc.page_content) > 10]
        return {
            "num_documents": len(docs),
            "num_chunks": len(docs_transformed),
            "force_update": force_update,
        }


ingestion_service = IngestionService()


def _validate_pdf_has_text(path: Path) -> None:
    loader = PyPDFLoader(str(path))
    docs = loader.load()
    has_text = any(doc.page_content and doc.page_content.strip() for doc in docs)
    if not has_text:
        raise AppException("PDF contains no extractable text", 400, "pdf_no_text")


class IngestService:
    def __init__(self, db: Session):
        self.db = db
        self.document_repo = IngestRepository(db)
        self.job_repo = IndexingJobRepository(db)
        self.logger = logging.getLogger(__name__)
        self.settings = get_settings()

    def _storage_limit_bytes(self) -> int:
        return int(self.settings.ENTERPRISE_TENANT_MAX_STORAGE_MB or 0) * 1024 * 1024

    def _current_storage_bytes(self, user_id: str) -> int:
        value = self.db.execute(
            select(func.coalesce(func.sum(Document.file_size), 0)).where(Document.user_id == user_id)
        ).scalar_one()
        return int(value or 0)

    def _current_monthly_embedding_tokens(self, user_id: str) -> int:
        month_start = datetime.utcnow().replace(day=1, hour=0, minute=0, second=0, microsecond=0)
        value = self.db.execute(
            select(func.coalesce(func.sum(UsageLog.prompt_tokens), 0)).where(
                UsageLog.user_id == user_id,
                UsageLog.request_type == REQUEST_TYPE_EMBEDDING,
                UsageLog.created_at >= month_start,
            )
        ).scalar_one()
        return int(value or 0)

    def _assert_ingest_budget(self, user_id: str, file_size_bytes: int) -> None:
        max_storage = self._storage_limit_bytes()
        if max_storage > 0 and (self._current_storage_bytes(user_id) + int(file_size_bytes)) > max_storage:
            raise AppException("Tenant storage quota exceeded", 429, "tenant_storage_quota_exceeded")
        monthly_tokens = self._current_monthly_embedding_tokens(user_id)
        max_tokens = int(self.settings.ENTERPRISE_TENANT_MAX_MONTHLY_INGEST_TOKENS or 0)
        if max_tokens > 0 and monthly_tokens >= max_tokens:
            raise AppException("Tenant embedding budget exhausted", 429, "tenant_embedding_budget_exhausted")

    def _stable_job_key(self, user_id: str, scope: str, payload: str) -> str:
        digest = hashlib.sha256(f"{user_id}|{scope}|{payload}".encode("utf-8")).hexdigest()
        return f"{scope}:{digest}"

    def _pre_promotion_sanity_check(self, user_id: str, document_id: str, target_version: DocumentVersion) -> None:
        parent_count = int(
            self.db.execute(
                select(func.count(ParentNode.id)).where(
                    ParentNode.document_id == document_id,
                    ParentNode.document_version_id == target_version.id,
                )
            ).scalar_one()
            or 0
        )
        child_count = int(
            self.db.execute(
                select(func.count(ChildNode.id)).where(
                    ChildNode.document_id == document_id,
                    ChildNode.document_version_id == target_version.id,
                )
            ).scalar_one()
            or 0
        )
        if parent_count <= 0 or child_count <= 0:
            raise AppException("Promotion sanity check failed: missing parent/child nodes", 409, "promotion_sanity_missing_nodes")
        dense_artifact = (
            self.db.execute(
                select(IngestionArtifact).where(
                    IngestionArtifact.document_version_id == target_version.id,
                    IngestionArtifact.artifact_stage == "dense_assets",
                    IngestionArtifact.artifact_type == "vector_ids",
                )
            )
            .scalars()
            .first()
        )
        vector_count = 0
        if dense_artifact:
            vector_count = len(_load_vector_ids_from_artifact_manifest(dense_artifact))
        if vector_count > 0 and vector_count < child_count:
            raise AppException("Promotion sanity check failed: vector/child count mismatch", 409, "promotion_sanity_vector_count_mismatch")
        retrieval_smoke_count = int(
            self.db.execute(
                select(func.count(ChildNode.id)).where(
                    ChildNode.document_id == document_id,
                    ChildNode.document_version_id == target_version.id,
                    ChildNode.keyword_text.is_not(None),
                )
            ).scalar_one()
            or 0
        )
        if retrieval_smoke_count <= 0:
            raise AppException("Promotion sanity check failed: retrieval smoke test failed", 409, "promotion_sanity_retrieval_smoke_failed")

    async def upload_document(self, user_id: str, upload: UploadFile) -> tuple[Document, IndexingJob]:
        filename = Path(upload.filename or "").name
        if not filename:
            raise AppException("File name is required", 400, "invalid_file")
        file_ext = Path(filename).suffix.lower()
        if file_ext not in ALLOWED_EXTENSIONS:
            raise AppException("Unsupported file type", 400, "unsupported_file")

        max_bytes = self.settings.FILE_UPLOAD_MAX_MB * 1024 * 1024
        storage_root = self.settings.FILE_UPLOAD_DIR or "storage"
        user_dir = Path(storage_root) / "files" / "users" / user_id / "documents" / "raw"
        user_dir.mkdir(parents=True, exist_ok=True)
        stored_name = f"{uuid4().hex}{file_ext}"
        relative_path = Path("files") / "users" / user_id / "documents" / "raw" / stored_name
        destination = user_dir / stored_name

        total_bytes = 0
        sha256 = hashlib.sha256()
        try:
            with destination.open("wb") as handle:
                while True:
                    chunk = await upload.read(1024 * 1024)
                    if not chunk:
                        break
                    total_bytes += len(chunk)
                    if total_bytes > max_bytes:
                        raise AppException("File exceeds upload size limit", 413, "file_too_large")
                    handle.write(chunk)
                    sha256.update(chunk)
            if file_ext == ".pdf":
                _validate_pdf_has_text(destination)
        except AppException:
            if destination.exists():
                destination.unlink(missing_ok=True)
            raise
        except Exception as exc:
            if destination.exists():
                destination.unlink(missing_ok=True)
            self.logger.exception("document.upload error user_id=%s file=%s", user_id, filename)
            raise AppException("Failed to store file", 500, "file_store_failed") from exc
        file_checksum = sha256.hexdigest()
        self._assert_ingest_budget(user_id, total_bytes)
        idempotency_key = self._stable_job_key(user_id, "index", file_checksum)
        existing_job = self.job_repo.get_active_by_idempotency_key(user_id, idempotency_key)
        if existing_job:
            existing_document = self.document_repo.get_by_id(existing_job.document_id)
            if destination.exists():
                destination.unlink(missing_ok=True)
            if existing_document:
                return existing_document, existing_job

        document = Document(
            user_id=user_id,
            file_name=filename,
            file_type=file_ext.lstrip("."),
            file_size=total_bytes,
            source_url=str(relative_path).replace("\\", "/"),
            status="queued",
            progress_percent=0,
        )
        document = self.document_repo.create(document)
        realtime_limit = int(self.settings.ENTERPRISE_REALTIME_MAX_FILE_MB or 8) * 1024 * 1024
        realtime_mode = total_bytes <= realtime_limit
        job_type = "realtime_index" if realtime_mode else "batch_index"
        priority = 1 if realtime_mode else 3

        job = IndexingJob(
            document_id=document.id,
            tenant_id=user_id,
            job_type=job_type,
            priority=priority,
            status="pending",
            attempts=0,
            idempotency_key=idempotency_key,
            source_checksum_sha256=file_checksum,
            resume_from_stage="raw",
        )
        job = self.job_repo.create(job)
        enqueue_document_indexing(document_id=document.id, job_id=job.id, priority=job.priority)
        self.logger.info("document.upload queued document_id=%s job_id=%s", document.id, job.id)
        return document, job

    def ingest_url(self, user_id: str, request: IngestionRequest) -> tuple[Document, IndexingJob]:
        url = str(request.url)
        if not url:
            raise AppException("URL is required", 400, "invalid_url")

        parsed = urlparse(url)
        if not parsed.scheme or not parsed.netloc:
            raise AppException("Invalid URL", 400, "invalid_url")
        stable_url = parsed._replace(fragment="", query="").geturl()
        url_key = self._stable_job_key(user_id, "url", f"{stable_url}|{request.strategy}")
        existing_job = self.job_repo.get_active_by_idempotency_key(user_id, url_key)
        if existing_job:
            existing_document = self.document_repo.get_by_id(existing_job.document_id)
            if existing_document:
                return existing_document, existing_job

        document = Document(
            user_id=user_id,
            file_name=url,
            file_type="url",
            file_size=0,
            source_url=url,
            status="queued",
            progress_percent=0,
        )
        document = self.document_repo.create(document)

        job = IndexingJob(
            document_id=document.id,
            tenant_id=user_id,
            job_type="url",
            priority=2,
            status="pending",
            attempts=0,
            idempotency_key=url_key,
            source_checksum_sha256=hashlib.sha256(stable_url.encode("utf-8")).hexdigest(),
            resume_from_stage="raw",
        )
        job = self.job_repo.create(job)

        name = request.name or f"Website_{document.id[:8]}"
        index_name = ingestion_service._create_index_name(
            str(request.url),
            request.strategy,
            request.index_name,
        )
        config = WebsiteConfig(
            url=request.url,
            user_id=user_id,
            name=name,
            index_name=index_name,
            strategy=request.strategy,
            filter_urls=request.filter_urls,
            allowed_domains=request.allowed_domains,
            exclude_patterns=request.exclude_patterns,
            max_depth=request.max_depth,
            chunk_size=request.chunk_size or 4000,
            chunk_overlap=request.chunk_overlap or 200,
        )

        enqueue_url_indexing(
            document_id=document.id,
            job_id=job.id,
            config=config.model_dump(mode="json"),
            force_update=bool(request.force_update),
        )
        self.logger.info("document.ingest_url queued document_id=%s job_id=%s", document.id, job.id)
        return document, job

    def get_status(self, user_id: str, document_id: str) -> Document:
        document = self.document_repo.get_by_id(document_id)
        if not document:
            raise AppException("Document not found", 404, "document_not_found")
        if document.user_id != user_id:
            raise AppException("Forbidden", 403, "forbidden")
        return document

    def list_document_versions(self, user_id: str, document_id: str) -> list[DocumentVersion]:
        document = self.document_repo.get_by_id(document_id)
        if not document:
            raise AppException("Document not found", 404, "document_not_found")
        if document.user_id != user_id:
            raise AppException("Forbidden", 403, "forbidden")
        versions = (
            self.db.execute(
                select(DocumentVersion).where(
                    DocumentVersion.document_id == document_id,
                    DocumentVersion.tenant_id == user_id,
                    DocumentVersion.soft_deleted.is_(False),
                ).order_by(DocumentVersion.version_no.desc(), DocumentVersion.created_at.desc())
            )
            .scalars()
            .all()
        )
        return list(versions)

    def reindex_document(self, user_id: str, document_id: str) -> tuple[Document, IndexingJob]:
        document = self.document_repo.get_by_id(document_id)
        if not document:
            raise AppException("Document not found", 404, "document_not_found")
        if document.user_id != user_id:
            raise AppException("Forbidden", 403, "forbidden")

        active_job = self.job_repo.get_active_by_document_id(document_id)
        if active_job:
            raise AppException("Indexing already in progress", 409, "indexing_in_progress")

        if document.file_type == "url":
            document.status = "queued"
            document.progress_percent = 0
            document.error_message = None
            self.document_repo.update(document)

            job = IndexingJob(
                document_id=document.id,
                tenant_id=user_id,
                job_type="url_reindex",
                priority=2,
                status="pending",
                attempts=0,
                idempotency_key=self._stable_job_key(user_id, "url_reindex", document.id),
                resume_from_stage="raw",
            )
            job = self.job_repo.create(job)

            name = f"Website_{document.id[:8]}"
            index_name = f"{name}_{user_id}"
            source_url = document.source_url or document.file_name
            config = WebsiteConfig(
                url=source_url,
                user_id=user_id,
                name=name,
                index_name=index_name,
            )
            enqueue_url_indexing(
                document_id=document.id,
                job_id=job.id,
                config=config.model_dump(mode="json"),
                force_update=True,
            )
            self.logger.info("document.reindex_url queued document_id=%s job_id=%s", document.id, job.id)
            return document, job

        try:
            validate_vector_store_settings(self.settings)
        except ValueError as exc:
            raise AppException("Vector store is not configured", 500, "vector_store_not_configured") from exc

        document.status = "queued"
        document.progress_percent = 0
        document.error_message = None
        self.document_repo.update(document)

        job = IndexingJob(
            document_id=document.id,
            tenant_id=user_id,
            job_type="reindex",
            priority=2,
            status="pending",
            attempts=0,
            idempotency_key=self._stable_job_key(user_id, "reindex", document.id),
            resume_from_stage="raw",
        )
        job = self.job_repo.create(job)

        enqueue_document_indexing(document_id=document.id, job_id=job.id, priority=job.priority)
        self.logger.info("document.reindex queued document_id=%s job_id=%s", document.id, job.id)
        return document, job

    def promote_document_version(self, user_id: str, document_id: str, target_version_id: str) -> Document:
        document = self.document_repo.get_by_id(document_id)
        if not document:
            raise AppException("Document not found", 404, "document_not_found")
        if document.user_id != user_id:
            raise AppException("Forbidden", 403, "forbidden")
        target_version = (
            self.db.execute(
                select(DocumentVersion).where(
                    DocumentVersion.id == target_version_id,
                    DocumentVersion.document_id == document_id,
                    DocumentVersion.tenant_id == user_id,
                    DocumentVersion.validation_passed.is_(True),
                    DocumentVersion.soft_deleted.is_(False),
                )
            )
            .scalars()
            .first()
        )
        if not target_version:
            raise AppException("Validated target version not found", 404, "validated_target_version_not_found")
        self._pre_promotion_sanity_check(user_id, document_id, target_version)
        try:
            validate_vector_store_settings(self.settings)
            vector_repo = create_vector_repository(self.settings)
            dense_artifact = (
                self.db.execute(
                    select(IngestionArtifact).where(
                        IngestionArtifact.document_version_id == target_version.id,
                        IngestionArtifact.artifact_stage == "dense_assets",
                        IngestionArtifact.artifact_type == "vector_ids",
                    )
                )
                .scalars()
                .first()
            )
            batch_id = ""
            vector_ids: list[str] = []
            if dense_artifact and isinstance(dense_artifact.metadata_json, dict):
                batch_id = str(dense_artifact.metadata_json.get("batch_id") or "")
                vector_ids = _load_vector_ids_from_artifact_manifest(dense_artifact)
            if batch_id:
                vector_repo.activate_batch(document_id=document_id, new_ids=vector_ids, batch_id=batch_id)
            capabilities = vector_repo.get_capabilities()
            if bool(getattr(capabilities, "supports_active_revision_switch", False)):
                vector_repo.set_active_revision(
                    tenant_id=user_id,
                    dense_revision=_dense_revision_id(document_id, target_version.id),
                    sparse_revision=_sparse_revision_id(document_id, target_version.id),
                    metadata={
                        "document_id": document_id,
                        "document_version_id": target_version.id,
                        "action": "promote_document_version",
                        "embedding_version": str(target_version.embedding_version or ""),
                        "metadata_schema_version": str(target_version.metadata_schema_version or ""),
                        "sparse_schema_version": str(target_version.sparse_schema_version or ""),
                        "child_count": int(target_version.child_count or 0),
                    },
                )
        except Exception as exc:
            self.logger.exception("document.promote.vector_activation_failed document_id=%s", document_id)
            raise AppException("Failed to activate promoted version assets", 500, "promote_vector_activation_failed") from exc
        versions = (
            self.db.execute(
                select(DocumentVersion).where(
                    DocumentVersion.document_id == document_id,
                    DocumentVersion.tenant_id == user_id,
                )
            )
            .scalars()
            .all()
        )
        for version in versions:
            if version.id == target_version.id:
                version.is_active = True
                version.lifecycle_stage = "promoted"
                version.promotion_status = "promoted"
                version.promoted_at = datetime.utcnow()
                version.retired_at = None
                version.rolled_back_at = None
            else:
                if bool(version.legal_hold):
                    continue
                version.is_active = False
                version.lifecycle_stage = "retired"
                version.promotion_status = "retired"
                version.retired_at = datetime.utcnow()
            self.db.add(version)
        parent_nodes = (
            self.db.execute(select(ParentNode).where(ParentNode.document_id == document_id))
            .scalars()
            .all()
        )
        for parent in parent_nodes:
            parent.is_active = parent.document_version_id == target_version.id
            self.db.add(parent)
        child_nodes = (
            self.db.execute(select(ChildNode).where(ChildNode.document_id == document_id))
            .scalars()
            .all()
        )
        for child in child_nodes:
            child.is_active = child.document_version_id == target_version.id
            self.db.add(child)
        self.db.add(
            IndexPromotion(
                tenant_id=user_id,
                document_version_id=target_version.id,
                document_id=document_id,
                from_vector_namespace=document_id,
                to_vector_namespace=document_id,
                promotion_status="success",
                promotion_notes=f"Promoted version {target_version.version_no}",
                completed_at=datetime.utcnow(),
            )
        )
        document.latest_version_id = target_version.id
        document.status = "completed"
        document.error_message = None
        self.document_repo.update(document)
        self.db.commit()
        runtime_state_store.bump_tenant_cache_namespace(
            tenant_id=user_id,
            reason="promotion_active_version_changed",
            document_id=document_id,
        )
        return document

    def rollback_document_version(self, user_id: str, document_id: str, target_version_id: str) -> Document:
        document = self.document_repo.get_by_id(document_id)
        if not document:
            raise AppException("Document not found", 404, "document_not_found")
        if document.user_id != user_id:
            raise AppException("Forbidden", 403, "forbidden")
        target_version = (
            self.db.execute(
                select(DocumentVersion).where(
                    DocumentVersion.id == target_version_id,
                    DocumentVersion.document_id == document_id,
                    DocumentVersion.tenant_id == user_id,
                    DocumentVersion.soft_deleted.is_(False),
                )
            )
            .scalars()
            .first()
        )
        if not target_version:
            raise AppException("Target version not found", 404, "target_version_not_found")
        if not target_version.validation_passed:
            raise AppException("Target version is not validated", 409, "target_version_not_validated")
        versions = (
            self.db.execute(
                select(DocumentVersion).where(
                    DocumentVersion.document_id == document_id,
                    DocumentVersion.tenant_id == user_id,
                )
            )
            .scalars()
            .all()
        )
        for version in versions:
            if version.id == target_version.id:
                version.is_active = True
                version.lifecycle_stage = "promoted"
                version.promotion_status = "promoted"
                version.promoted_at = datetime.utcnow()
                version.rolled_back_at = None
                version.retired_at = None
                version.reindex_required = False
            else:
                if bool(version.legal_hold):
                    continue
                version.is_active = False
                if version.version_no > target_version.version_no:
                    version.lifecycle_stage = "rolled_back"
                    version.promotion_status = "rolled_back"
                    version.rolled_back_at = datetime.utcnow()
                else:
                    version.lifecycle_stage = "retired"
                    version.promotion_status = "retired"
                    version.retired_at = datetime.utcnow()
            self.db.add(version)
        try:
            validate_vector_store_settings(self.settings)
            vector_repo = create_vector_repository(self.settings)
            capabilities = vector_repo.get_capabilities()
            if bool(getattr(capabilities, "supports_active_revision_switch", False)):
                vector_repo.rollback_active_revision(
                    tenant_id=user_id,
                    dense_revision=_dense_revision_id(document_id, target_version.id),
                    sparse_revision=_sparse_revision_id(document_id, target_version.id),
                    reason=f"rollback_to_version_{target_version.version_no}",
                )
        except Exception:
            self.logger.warning(
                "document.rollback.revision_switch_failed document_id=%s target_version_id=%s",
                document_id,
                target_version.id,
                exc_info=True,
            )
        parent_nodes = (
            self.db.execute(select(ParentNode).where(ParentNode.document_id == document_id))
            .scalars()
            .all()
        )
        for parent in parent_nodes:
            parent.is_active = parent.document_version_id == target_version.id
            self.db.add(parent)
        child_nodes = (
            self.db.execute(select(ChildNode).where(ChildNode.document_id == document_id))
            .scalars()
            .all()
        )
        for child in child_nodes:
            child.is_active = child.document_version_id == target_version.id
            self.db.add(child)
        self.db.add(
            IndexPromotion(
                tenant_id=user_id,
                document_version_id=target_version.id,
                document_id=document_id,
                from_vector_namespace=document_id,
                to_vector_namespace=document_id,
                promotion_status="rolled_back",
                promotion_notes=f"Rolled back to version {target_version.version_no}",
                completed_at=datetime.utcnow(),
            )
        )
        document.latest_version_id = target_version.id
        document.status = "completed"
        document.error_message = None
        self.document_repo.update(document)
        self.db.commit()
        runtime_state_store.bump_tenant_cache_namespace(
            tenant_id=user_id,
            reason="rollback_active_version_changed",
            document_id=document_id,
        )
        return document

    def list_documents(
        self,
        user_id: str,
        search: str | None,
        status: str | None,
        limit: int,
        offset: int,
        sort: str,
        order: str,
    ) -> tuple[list[Document], int]:
        return self.document_repo.list_documents(user_id, search, status, limit, offset, sort, order)

    def get_stats(self, user_id: str) -> dict:
        total_files = self.db.execute(
            select(func.count(Document.id)).where(Document.user_id == user_id)
        ).scalar_one()
        total_chunks = self.db.execute(
            select(func.coalesce(func.sum(Document.chunk_count), 0)).where(Document.user_id == user_id)
        ).scalar_one()
        storage_bytes = self.db.execute(
            select(func.coalesce(func.sum(Document.file_size), 0)).where(Document.user_id == user_id)
        ).scalar_one()
        last_indexed_at = self.db.execute(
            select(func.max(Document.updated_at)).where(
                Document.user_id == user_id,
                Document.status == "completed",
            )
        ).scalar_one_or_none()
        return {
            "total_files": int(total_files or 0),
            "total_chunks": int(total_chunks or 0),
            "storage_bytes": int(storage_bytes or 0),
            "last_indexed_at": last_indexed_at,
        }

    def get_enterprise_ops_dashboard(self, user_id: str) -> dict:
        version_rows = (
            self.db.execute(
                select(DocumentVersion.lifecycle_stage, func.count(DocumentVersion.id))
                .where(DocumentVersion.tenant_id == user_id, DocumentVersion.soft_deleted.is_(False))
                .group_by(DocumentVersion.lifecycle_stage)
            )
            .all()
        )
        version_health = {str(stage or "unknown"): int(count or 0) for stage, count in version_rows}
        job_rows = (
            self.db.execute(
                select(IndexingJob.status, func.count(IndexingJob.id))
                .where(IndexingJob.tenant_id == user_id)
                .group_by(IndexingJob.status)
            )
            .all()
        )
        job_health = {str(stage or "unknown"): int(count or 0) for stage, count in job_rows}
        promotion_queue = int(
            self.db.execute(
                select(func.count(DocumentVersion.id)).where(
                    DocumentVersion.tenant_id == user_id,
                    DocumentVersion.validation_passed.is_(True),
                    DocumentVersion.is_active.is_(False),
                    DocumentVersion.lifecycle_stage == "validated",
                )
            ).scalar_one()
            or 0
        )
        daily_queries = int(
            self.db.execute(
                select(func.count(RetrievalLog.id)).where(
                    RetrievalLog.tenant_id == user_id,
                    RetrievalLog.created_at >= datetime.utcnow().replace(hour=0, minute=0, second=0, microsecond=0),
                )
            ).scalar_one()
            or 0
        )
        return {
            "version_health": version_health,
            "job_health": job_health,
            "promotion_queue": promotion_queue,
            "tenant_usage": {
                "storage_bytes": self._current_storage_bytes(user_id),
                "monthly_embedding_tokens": self._current_monthly_embedding_tokens(user_id),
                "daily_queries": daily_queries,
            },
        }

    def apply_retention_policy(self, user_id: str) -> dict:
        now = datetime.utcnow()
        hot_days = int(self.settings.ENTERPRISE_HOT_STORAGE_RETENTION_DAYS or 30)
        warm_days = int(self.settings.ENTERPRISE_WARM_STORAGE_RETENTION_DAYS or 90)
        versions = (
            self.db.execute(
                select(DocumentVersion).where(
                    DocumentVersion.tenant_id == user_id,
                    DocumentVersion.soft_deleted.is_(False),
                )
            )
            .scalars()
            .all()
        )
        changed = 0
        moved_artifacts = 0
        storage_root = Path(self.settings.FILE_UPLOAD_DIR or "storage")
        cold_root = storage_root / "cold_artifacts"
        for version in versions:
            if bool(version.legal_hold):
                continue
            age_days = (now - (version.created_at or now)).days
            desired = "hot"
            if age_days > warm_days:
                desired = "cold"
            elif age_days > hot_days:
                desired = "warm"
            if str(version.storage_tier or "hot") != desired:
                old_tier = str(version.storage_tier or "hot")
                version.storage_tier = desired
                self.db.add(version)
                changed += 1
                if desired == "cold" and old_tier != "cold":
                    artifacts = (
                        self.db.execute(
                            select(IngestionArtifact).where(
                                IngestionArtifact.document_version_id == version.id,
                                IngestionArtifact.tenant_id == user_id,
                            )
                        )
                        .scalars()
                        .all()
                    )
                    for artifact in artifacts:
                        src = Path(str(artifact.object_uri or ""))
                        if not src.exists() or not src.is_file():
                            continue
                        relative_name = src.name
                        target_dir = cold_root / user_id / str(version.document_id) / str(version.id)
                        target_dir.mkdir(parents=True, exist_ok=True)
                        dst = target_dir / relative_name
                        shutil.move(str(src), str(dst))
                        artifact.object_uri = str(dst)
                        artifact.metadata_json = {
                            **(artifact.metadata_json if isinstance(artifact.metadata_json, dict) else {}),
                            "storage_tier": "cold",
                            "moved_at": now.isoformat(),
                        }
                        self.db.add(artifact)
                        moved_artifacts += 1
        self.db.commit()
        return {"updated_versions": changed, "evaluated_versions": len(versions), "moved_artifacts": moved_artifacts}

    def build_disaster_recovery_plan(self, user_id: str, document_id: str | None = None) -> dict:
        query = select(DocumentVersion.id, DocumentVersion.document_id, DocumentVersion.lifecycle_stage).where(
            DocumentVersion.tenant_id == user_id
        )
        if document_id:
            query = query.where(DocumentVersion.document_id == document_id)
        rows = self.db.execute(query).all()
        document_ids = sorted({str(row[1]) for row in rows})
        commands = []
        for doc_id in document_ids:
            commands.append(f"python -m app.scripts.rebuild_index --document-id {doc_id} --resume-from raw")
        return {
            "document_ids": document_ids,
            "commands": commands,
            "steps": [
                "Pause ingestion workers and freeze manual promotions",
                "Restore artifacts from backups into storage/artifacts",
                "Run rebuild commands for impacted documents",
                "Run retention policy and lineage checks",
                "Promote validated versions after sanity validation",
            ],
        }

    def delete_document(self, user_id: str, document_id: str, is_admin: bool = False) -> None:
        document = self.document_repo.get_by_id(document_id)
        if not document:
            raise AppException("Document not found", 404, "document_not_found")
        if document.user_id != user_id and not is_admin:
            raise AppException("Forbidden", 403, "forbidden")
        legal_hold_count = int(
            self.db.execute(
                select(func.count(DocumentVersion.id)).where(
                    DocumentVersion.document_id == document_id,
                    DocumentVersion.legal_hold.is_(True),
                    DocumentVersion.soft_deleted.is_(False),
                )
            ).scalar_one()
            or 0
        )
        if legal_hold_count > 0:
            raise AppException("Document is under legal hold", 409, "document_under_legal_hold")

        if document.file_type != "url":
            if document.source_url:
                storage_root = self.settings.FILE_UPLOAD_DIR or "storage"
                file_path = Path(storage_root) / document.source_url
            else:
                storage_root = self.settings.FILE_UPLOAD_DIR or "storage"
                file_path = (
                    Path(storage_root)
                    / "users"
                    / document.user_id
                    / "documents"
                    / "raw"
                    / document.file_name
                )
            if file_path.exists():
                file_path.unlink(missing_ok=True)

        # Remove the per-document artifact tree written during ingestion.
        # Every pipeline stage (extracted/normalized/chunk_manifest/vector_manifest)
        # writes under {FILE_UPLOAD_DIR}/artifacts/{tenant_id}/{document_id}/
        # via worker/indexing.py:_write_stage_object. Without this rmtree the
        # ingestion_artifacts rows get deleted below but the files on disk
        # stay forever — observed bug. Done unconditionally because URL-type
        # documents (no local raw file) still produce artifacts.
        storage_root = self.settings.FILE_UPLOAD_DIR or "storage"
        artifact_dir = (
            Path(storage_root) / "artifacts" / document.user_id / document_id
        )
        if artifact_dir.exists():
            try:
                shutil.rmtree(artifact_dir)
            except OSError as exc:
                # FS issues shouldn't block the DB-side delete: the data
                # layer is the source of truth and the orphan files can
                # be reaped offline.
                self.logger.warning(
                    "document.delete.artifact_cleanup_failed document_id=%s path=%s error=%s",
                    document_id,
                    str(artifact_dir),
                    exc,
                )

        try:
            validate_vector_store_settings(self.settings)
            vector_repo = create_vector_repository(self.settings)
        except ValueError:
            vector_repo = None
        if vector_repo:
            try:
                vector_repo.delete_documents_by_document_id(document_id)
            except Exception as exc:
                self.logger.exception(
                    "document.delete vector_cleanup_error document_id=%s provider=%s error=%s",
                    document_id,
                    (self.settings.VECTOR_STORE_PROVIDER or "pgvector").lower(),
                    exc,
                )
        try:
            self.db.execute(delete(IngestionArtifact).where(IngestionArtifact.document_id == document_id))
            self.db.execute(delete(ChildNode).where(ChildNode.document_id == document_id))
            self.db.execute(delete(ParentNode).where(ParentNode.document_id == document_id))
            self.db.execute(
                delete(ResolvedAclSnapshot).where(ResolvedAclSnapshot.document_id == document_id)
            )
            self.db.execute(delete(IndexPromotion).where(IndexPromotion.document_id == document_id))
            self.db.execute(delete(DocumentAcl).where(DocumentAcl.document_id == document_id))
            self.db.execute(delete(DocumentVersion).where(DocumentVersion.document_id == document_id))
            self.db.execute(delete(IndexingJob).where(IndexingJob.document_id == document_id))
            self.db.execute(delete(Document).where(Document.id == document_id))
            self.db.commit()
            self.logger.info(
                "document.delete.completed document_id=%s actor_id=%s admin=%s",
                document_id,
                user_id,
                is_admin,
            )
        except Exception as exc:
            self.db.rollback()
            self.logger.exception(
                "document.delete.db_cleanup_failed document_id=%s actor_id=%s admin=%s",
                document_id,
                user_id,
                is_admin,
            )
            raise AppException("Failed to delete document", 500, "document_delete_failed") from exc

    def rename_document(self, user_id: str, document_id: str, new_file_name: str) -> Document:
        document = self.document_repo.get_by_id(document_id)
        if not document:
            raise AppException("Document not found", 404, "document_not_found")
        if document.user_id != user_id:
            raise AppException("Forbidden", 403, "forbidden")

        safe_name = Path(new_file_name).name
        if not safe_name:
            raise AppException("File name is required", 400, "invalid_file_name")
        if safe_name == document.file_name:
            return document

        current_ext = Path(document.file_name).suffix
        new_ext = Path(safe_name).suffix
        if not new_ext and current_ext:
            safe_name = f"{safe_name}{current_ext}"

        document.file_name = safe_name
        return self.document_repo.update(document)
