"""Shared torch-device resolution for embeddings and rerank model loading.

Always returns a usable device string; never raises. Used by:
  - app/agent/graph/graph.py     (BGE cross-encoder reranker)
  - app/ingest/embeddings.py     (HuggingFaceEmbeddings, ingest path)
  - app/agent/embeddings.py      (HuggingFaceEmbeddings, retrieval-time path)

Resolution order: CUDA -> MPS -> CPU. The TORCH_DEVICE env var pins the
choice (use TORCH_DEVICE=cpu to force CPU on a GPU host, e.g. for
reproducibility tests). If torch is missing or both accelerators raise on
probe, "cpu" is returned so callers can keep running.
"""

from __future__ import annotations

import logging
import os
from functools import lru_cache

logger = logging.getLogger(__name__)

_VALID_DEVICES = ("cpu", "cuda", "mps")


def _probe_device() -> str:
    try:
        import torch  # type: ignore
    except Exception:
        return "cpu"

    try:
        if torch.cuda.is_available():
            return "cuda"
    except Exception:
        logger.debug("torch.cuda.is_available() raised; treating CUDA as unavailable", exc_info=True)

    mps_backend = getattr(getattr(torch, "backends", None), "mps", None)
    if mps_backend is not None:
        try:
            if mps_backend.is_available():
                return "mps"
        except Exception:
            logger.debug("torch.backends.mps.is_available() raised; treating MPS as unavailable", exc_info=True)

    return "cpu"


@lru_cache(maxsize=1)
def resolve_torch_device() -> str:
    pinned = os.getenv("TORCH_DEVICE", "").strip().lower()
    if pinned:
        if pinned in _VALID_DEVICES:
            return pinned
        logger.warning("TORCH_DEVICE=%r is not one of %s; ignoring and auto-detecting", pinned, _VALID_DEVICES)
    return _probe_device()


def reset_device_cache() -> None:
    resolve_torch_device.cache_clear()
