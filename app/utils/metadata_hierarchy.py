from __future__ import annotations

from typing import Any


def _clean_text(value: Any) -> str:
    if value is None:
        return ""
    return " ".join(str(value).split()).strip()


def _infer_level(metadata: dict[str, Any]) -> str:
    if _clean_text(metadata.get("child_id") or metadata.get("chunk_id")).count(":c:") > 0:
        return "child"
    if _clean_text(metadata.get("child_id")):
        return "child"
    if _clean_text(metadata.get("parent_id")):
        return "parent"
    return "chunk"


def _build_hierarchy_path(
    document_id: str,
    document_version_id: str,
    section_path: str,
    parent_id: str,
    child_id: str,
) -> str:
    parts = []
    if document_id:
        parts.append(f"document:{document_id}")
    if document_version_id:
        parts.append(f"version:{document_version_id}")
    parts.append(f"section:{section_path or 'main'}")
    if parent_id:
        parts.append(f"parent:{parent_id}")
    if child_id:
        parts.append(f"child:{child_id}")
    return " > ".join(parts)


def apply_metadata_hierarchy(
    metadata: dict[str, Any] | None,
    level: str | None = None,
) -> dict[str, Any]:
    payload = metadata if isinstance(metadata, dict) else {}
    document_id = _clean_text(payload.get("document_id") or payload.get("file_id"))
    document_version_id = _clean_text(payload.get("document_version_id"))
    parent_id = _clean_text(payload.get("parent_id"))
    child_id = _clean_text(payload.get("child_id") or payload.get("chunk_id"))
    section_path = _clean_text(payload.get("section_path") or payload.get("section") or "main") or "main"
    hierarchy_level = _clean_text(level) or _infer_level(payload)

    payload["section_path"] = section_path
    payload["hierarchy_version"] = 1
    payload["hierarchy_level"] = hierarchy_level
    payload["hierarchy_document_id"] = document_id
    payload["hierarchy_document_version_id"] = document_version_id
    payload["hierarchy_section_path"] = section_path
    payload["hierarchy_parent_id"] = parent_id
    payload["hierarchy_child_id"] = child_id
    payload["hierarchy_path"] = _build_hierarchy_path(
        document_id=document_id,
        document_version_id=document_version_id,
        section_path=section_path,
        parent_id=parent_id,
        child_id=child_id,
    )
    return payload

