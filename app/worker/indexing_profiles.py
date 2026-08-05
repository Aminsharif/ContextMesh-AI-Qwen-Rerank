import json
from dataclasses import dataclass
from typing import Any


@dataclass(frozen=True)
class ContentFamilyIndexProfile:
    family: str
    version: str
    normalize_chunk_size: int
    normalize_chunk_overlap: int
    child_chunk_size: int
    child_chunk_overlap: int
    enable_section_heuristics: bool = True
    boost_citation_terms: bool = False
    tabular_mode: bool = False


_DEFAULT_PROFILES: dict[str, ContentFamilyIndexProfile] = {
    "pdf": ContentFamilyIndexProfile(
        family="pdf",
        # PDF child chunk size raised 260 -> 900 (overlap 60 -> 150) on
        # 2026-04-25. Old 260-char chunks fragmented academic-paper sections
        # like "Abstract" across ~10 chunks, none of which individually
        # contained a coherent abstract — the LLM saw mid-sentence fragments
        # and answered "context does not contain an abstract" even when it
        # objectively did. ~900 chars fits a typical paper section in 2-3
        # coherent chunks while staying well under the cross-encoder
        # reranker's 512-token effective window. Bump version so previously
        # indexed docs are flagged for reindex by _reindex_required_by_policy.
        version="v2",
        normalize_chunk_size=2600,
        normalize_chunk_overlap=220,
        child_chunk_size=900,
        child_chunk_overlap=150,
        enable_section_heuristics=True,
        boost_citation_terms=True,
        tabular_mode=False,
    ),
    "web": ContentFamilyIndexProfile(
        family="web",
        version="v1",
        normalize_chunk_size=2400,
        normalize_chunk_overlap=180,
        child_chunk_size=240,
        child_chunk_overlap=50,
        enable_section_heuristics=True,
        boost_citation_terms=False,
        tabular_mode=False,
    ),
    "csv": ContentFamilyIndexProfile(
        family="csv",
        version="v1",
        normalize_chunk_size=1800,
        normalize_chunk_overlap=80,
        child_chunk_size=180,
        child_chunk_overlap=30,
        enable_section_heuristics=False,
        boost_citation_terms=False,
        tabular_mode=True,
    ),
    "excel": ContentFamilyIndexProfile(
        family="excel",
        version="v1",
        normalize_chunk_size=1800,
        normalize_chunk_overlap=80,
        child_chunk_size=180,
        child_chunk_overlap=30,
        enable_section_heuristics=False,
        boost_citation_terms=False,
        tabular_mode=True,
    ),
    "text": ContentFamilyIndexProfile(
        family="text",
        version="v1",
        normalize_chunk_size=2500,
        normalize_chunk_overlap=200,
        child_chunk_size=250,
        child_chunk_overlap=50,
        enable_section_heuristics=True,
        boost_citation_terms=False,
        tabular_mode=False,
    ),
}


def resolve_content_family(file_type: str | None, source_url: str | None = None) -> str:
    normalized = str(file_type or "").strip().lower()
    if normalized in {"pdf"}:
        return "pdf"
    if normalized in {"url", "html", "htm"}:
        return "web"
    if normalized in {"csv"}:
        return "csv"
    if normalized in {"excel", "xls", "xlsx"}:
        return "excel"
    if str(source_url or "").lower().startswith(("http://", "https://")):
        return "web"
    return "text"


def _int_or_default(value: Any, default: int, minimum: int = 1) -> int:
    try:
        parsed = int(value)
    except (TypeError, ValueError):
        return default
    return max(minimum, parsed)


def resolve_index_profile(settings, family: str) -> ContentFamilyIndexProfile:
    key = str(family or "").strip().lower() or "text"
    base = _DEFAULT_PROFILES.get(key, _DEFAULT_PROFILES["text"])
    fallback_version = str(getattr(settings, "INDEXING_PROFILE_DEFAULT_VERSION", "v1") or "v1")
    overrides_raw = getattr(settings, "INDEXING_PROFILE_OVERRIDES_JSON", None)
    if not overrides_raw:
        if base.version == "v1" and fallback_version != "v1":
            return ContentFamilyIndexProfile(
                family=base.family,
                version=fallback_version,
                normalize_chunk_size=base.normalize_chunk_size,
                normalize_chunk_overlap=base.normalize_chunk_overlap,
                child_chunk_size=base.child_chunk_size,
                child_chunk_overlap=base.child_chunk_overlap,
                enable_section_heuristics=base.enable_section_heuristics,
                boost_citation_terms=base.boost_citation_terms,
                tabular_mode=base.tabular_mode,
            )
        return base
    try:
        payload = json.loads(str(overrides_raw))
    except Exception:
        return base
    if not isinstance(payload, dict):
        return base
    profile_override = payload.get(key)
    if not isinstance(profile_override, dict):
        return base
    return ContentFamilyIndexProfile(
        family=key,
        version=str(profile_override.get("version") or fallback_version),
        normalize_chunk_size=_int_or_default(
            profile_override.get("normalize_chunk_size"),
            base.normalize_chunk_size,
        ),
        normalize_chunk_overlap=_int_or_default(
            profile_override.get("normalize_chunk_overlap"),
            base.normalize_chunk_overlap,
            minimum=0,
        ),
        child_chunk_size=_int_or_default(
            profile_override.get("child_chunk_size"),
            base.child_chunk_size,
        ),
        child_chunk_overlap=_int_or_default(
            profile_override.get("child_chunk_overlap"),
            base.child_chunk_overlap,
            minimum=0,
        ),
        enable_section_heuristics=bool(
            profile_override.get("enable_section_heuristics", base.enable_section_heuristics)
        ),
        boost_citation_terms=bool(
            profile_override.get("boost_citation_terms", base.boost_citation_terms)
        ),
        tabular_mode=bool(profile_override.get("tabular_mode", base.tabular_mode)),
    )
