"""Reranker abstraction following the same pattern as app/agent/providers/.

A RerankClient wraps a provider/model pair (resolved from llm_providers
+ llm_models tables via settings.model_config) and exposes a single
`rerank(query, documents)` method used by the graph's rerank_documents node.

Supported providers:
  - cohere:      POST {base_url}/v1/rerank (dedicated rerank API)
  - huggingface: POST {base_url}/models/{model_name} (cross-encoder format)
  - openai/groq: POST {base_url}/v1/chat/completions (pointwise scoring)

If model_config does not contain reranker_provider_id / reranker_model_id,
create_reranker() returns None and the graph falls back to local BGE.
"""

from __future__ import annotations

import json
import logging
import urllib.request
import urllib.error
from typing import TYPE_CHECKING

from app.core.config import get_settings

if TYPE_CHECKING:
    from langchain_core.documents import Document

logger = logging.getLogger(__name__)


class RerankClient:
    """Client that scores documents against a query via a provider API."""

    def __init__(self, provider_key: str, model: str, api_key: str | None, base_url: str | None) -> None:
        self._provider = provider_key
        self._model = model
        self._api_key = api_key
        self._base_url = base_url.rstrip("/") if base_url else None
        self._settings = get_settings()
        self._timeout = float(getattr(self._settings, "LLM_REQUEST_TIMEOUT_SECONDS", 30) or 30)

    # ── public API ──────────────────────────────────────────────────────

    def rerank(self, query: str, documents: list["Document"], top_n: int = 8) -> list[tuple["Document", float]]:
        """Score documents against query, returning (doc, score) sorted desc."""
        texts = [doc.page_content or "" for doc in documents]
        scores = self._call_api(query, texts, top_n)
        scored = sorted(
            [(documents[i], scores[i]) for i in range(len(texts))],
            key=lambda x: x[1],
            reverse=True,
        )
        return scored

    # ── internal dispatch ───────────────────────────────────────────────

    def _call_api(self, query: str, documents: list[str], top_n: int) -> list[float]:
        if self._provider == "cohere":
            return self._cohere_rerank(query, documents, top_n)
        if self._provider == "huggingface":
            return self._huggingface_rerank(query, documents, top_n)
        # openai, groq: chat-completions pointwise scoring
        return self._chat_pointwise_rerank(query, documents, top_n)

    def _cohere_rerank(self, query: str, documents: list[str], top_n: int) -> list[float]:
        url = self._cohere_rerank_url()
        body = {
            "model": self._model,
            "query": query,
            "documents": documents,
            "top_n": min(top_n, len(documents)),
        }
        data = self._post_json(url, body)
        # Cohere returns {"results": [{"index": 0, "relevance_score": 0.98}, ...]}
        results = data.get("results", []) if isinstance(data, dict) else []
        score_map: dict[int, float] = {}
        for r in results:
            idx = r.get("index")
            score = r.get("relevance_score", 0)
            if isinstance(idx, int) and 0 <= idx < len(documents):
                score_map[idx] = float(score)
        return [score_map.get(i, 0.0) for i in range(len(documents))]

    def _huggingface_rerank(self, query: str, documents: list[str], top_n: int) -> list[float]:
        url = self._huggingface_rerank_url()
        body = {
            "inputs": {
                "source_sentence": query,
                "sentences": documents,
            },
        }
        data = self._post_json(url, body)
        # HF cross-encoder returns a flat list of scores: [0.98, 0.12, ...]
        if isinstance(data, dict):
            # Some models return dict with a "scores" key
            data = data.get("scores", data)
        if isinstance(data, list):
            return [float(s) for s in data]
        return [0.0 for _ in documents]

    def _chat_pointwise_rerank(self, query: str, documents: list[str], top_n: int) -> list[float]:
        scores: list[float] = []
        for doc_text in documents:
            score = self._score_single(query, doc_text)
            scores.append(score)
        return scores

    def _score_single(self, query: str, doc_text: str) -> float:
        url = self._chat_url()
        body = {
            "model": self._model,
            "messages": [
                {
                    "role": "system",
                    "content": (
                        "You are a relevance scorer. Rate how relevant the document "
                        "is to the query on a scale of 0 to 1. Reply with ONLY a "
                        "number, nothing else."
                    ),
                },
                {
                    "role": "user",
                    "content": f"Query: {query}\n\nDocument: {doc_text}\n\nRelevance score (0-1):",
                },
            ],
            "max_tokens": 5,
            "temperature": 0,
        }
        try:
            data = self._post_json(url, body)
            if isinstance(data, dict):
                choices = data.get("choices", [])
                if choices and isinstance(choices[0], dict):
                    message = choices[0].get("message", {})
                    content = message.get("content", "") if isinstance(message, dict) else ""
                    if content:
                        return self._parse_score(content)
        except Exception:
            logger.warning("rerank.pointwise_score_failed for query and doc")
        return 0.0

    def _parse_score(self, text: str) -> float:
        import re

        match = re.search(r"(\d+\.?\d*)", str(text))
        if match:
            val = float(match.group(1))
            if val > 1:
                val = val / 10.0
            return max(0.0, min(1.0, val))
        return 0.0

    # ── URL builders ─────────────────────────────────────────────────────

    def _cohere_rerank_url(self) -> str:
        base = self._base_url or "https://api.cohere.ai"
        return f"{base}/v1/rerank"

    def _huggingface_rerank_url(self) -> str:
        # Only use base_url directly if it's a dedicated Inference Endpoint
        # (not the default https://huggingface.co hub). Otherwise route to
        # https://api-inference.huggingface.co/models/{model_name}.
        _default_hub_urls = {"https://huggingface.co", "https://api-inference.huggingface.co"}
        if self._base_url and self._base_url.rstrip("/") not in _default_hub_urls:
            return self._base_url.rstrip("/")
        return f"https://api-inference.huggingface.co/models/{self._model}"

    def _chat_url(self) -> str:
        base = self._base_url or ""
        if self._provider == "openai" and not base:
            base = "https://api.openai.com"
        return f"{base}/v1/chat/completions"

    # ── HTTP helpers ─────────────────────────────────────────────────────

    def _post_json(self, url: str, body: dict) -> dict | list | None:
        headers: dict[str, str] = {"content-type": "application/json"}
        if self._api_key:
            headers["Authorization"] = f"Bearer {self._api_key}"
        data = json.dumps(body).encode("utf-8")
        req = urllib.request.Request(url, headers=headers, data=data, method="POST")
        try:
            with urllib.request.urlopen(req, timeout=self._timeout) as resp:
                payload = resp.read()
                return json.loads(payload)
        except urllib.error.HTTPError as exc:
            error_body = exc.read().decode("utf-8", errors="replace")
            logger.warning(
                "rerank.http_error provider=%s url=%s status=%s body=%s",
                self._provider, url, exc.code, error_body[:500],
            )
            raise
        except urllib.error.URLError as exc:
            logger.exception("rerank.url_error provider=%s url=%s", self._provider, url)
            raise
