"""Shared embeddings construction.

Both `app/agent/embeddings.py` (env-driven, retrieval path) and
`app/ingest/embeddings.py` (DB-Settings-driven, ingest path) need to
build a HuggingFace embeddings model with a graceful CPU fallback. The
two used to carry near-identical copies of `_make_huggingface_embeddings`,
which drifted (e.g. one path getting a new retry policy while the other
didn't). M6 consolidates the shared piece here; provider-specific routing
stays in the two callers because they resolve config from different
sources.
"""

from __future__ import annotations

import logging

from langchain_huggingface import HuggingFaceEmbeddings

from app.core.device import resolve_torch_device


logger = logging.getLogger(__name__)


def make_huggingface_embeddings(model_name: str) -> HuggingFaceEmbeddings:
    """Construct a HuggingFaceEmbeddings, falling back to CPU on failure.

    Resolves the device once per call (`resolve_torch_device()` caches the
    result internally). If the accelerator path fails at construction —
    driver mismatch, OOM at load, sentence-transformers compatibility
    issue — we retry on CPU so the calling pipeline stays alive. Only a
    plain CPU failure is allowed to propagate.
    """
    device = resolve_torch_device()
    try:
        return HuggingFaceEmbeddings(
            model_name=model_name,
            model_kwargs={"device": device},
        )
    except Exception:
        if device == "cpu":
            raise
        logger.warning(
            "HuggingFaceEmbeddings failed on device=%s; retrying on cpu",
            device,
            exc_info=True,
        )
        return HuggingFaceEmbeddings(
            model_name=model_name,
            model_kwargs={"device": "cpu"},
        )
