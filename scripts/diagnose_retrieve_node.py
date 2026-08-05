"""Simulate the retrieve_documents node to see what lands in retrieved_docs."""
import asyncio
import os
from dotenv import load_dotenv
load_dotenv()

from langchain_core.runnables import RunnableConfig
from langchain_core.messages import HumanMessage

# Silence the stream_writer — it requires a runnable context we're not in.
import app.agent.graph.graph as g
g.get_stream_writer = lambda: (lambda *a, **k: None)

from app.agent.graph.graph import retrieve_documents

TENANT_ID = "d4f8a53d-41e8-45d6-8223-b9015b11940c"
QUERY = "what is amin sharif Professional Courses & Certifications"


def _contains_cert_bullet(text_: str) -> tuple[bool, list[str]]:
    if not text_:
        return False, []
    lower = text_.lower()
    found = []
    for marker in ["lang chain academy", "i neuron", "idb-bisew", "ambient agents",
                   "foundation: introduction", "quickstart: lang chain",
                   "full stack data science", "html5 with java script",
                   "microsoft certification"]:
        if marker in lower:
            found.append(marker)
    return bool(found), found


async def main():
    cfg: RunnableConfig = {
        "configurable": {
            "user_id": TENANT_ID,
            "retriever_provider": "hybrid",
            "search_kwargs": {"k": 20},
            "thread_id": "diagnostic",
        }
    }
    state: dict = {
        "messages": [HumanMessage(content=QUERY)],
        "queries": [QUERY],
    }
    print(f"Query: {QUERY!r}\n")
    result = await retrieve_documents(state, cfg)
    docs = result.get("retrieved_docs", [])
    print(f"retrieved_docs count: {len(docs)}\n")
    for i, d in enumerate(docs, 1):
        meta = d.metadata or {}
        section = meta.get("section") or meta.get("section_path") or ""
        title = meta.get("document_title") or meta.get("title") or ""
        ident = meta.get("parent_id") or meta.get("chunk_id") or ""
        has_certs, found = _contains_cert_bullet(d.page_content or "")
        marker = f"  <== CERTS: {found}" if has_certs else ""
        preview = (d.page_content or "")[:140].replace("\n", " | ")
        print(f"[{i}] title={title[:30]!r} section={section!r} id={ident[:50]!r}")
        print(f"    len={len(d.page_content or '')}  body={preview!r}{marker}")
        print()


if __name__ == "__main__":
    asyncio.run(main())
