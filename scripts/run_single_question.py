import argparse
import asyncio
import sys
from pathlib import Path
import time
import uuid

# Add the project root to sys.path to resolve the 'app' module
project_root = str(Path(__file__).parent.parent.absolute())
if project_root not in sys.path:
    sys.path.append(project_root)


from sqlalchemy import desc

from app.agent.graph.graph import graph
from app.core.database import SessionLocal
from app.models.retrieval_log import RetrievalLog
from langchain_core.messages import AIMessage, HumanMessage


def _latest_tenant_id() -> str | None:
    db = SessionLocal()
    try:
        row = db.query(RetrievalLog).order_by(desc(RetrievalLog.created_at)).first()
        if row is None:
            return None
        return str(row.tenant_id or "").strip() or None
    finally:
        db.close()


async def _run(question: str, tenant_id: str) -> None:
    thread_id = str(uuid.uuid4())
    cfg = {
        "configurable": {
            "thread_id": thread_id,
            "user_id": tenant_id,
            "retriever_provider": "pgvector",
        }
    }
    started = time.perf_counter()
    output = await graph.ainvoke({"messages": [HumanMessage(content=question)]}, config=cfg)
    latency_ms = int((time.perf_counter() - started) * 1000)
    messages = output.get("messages") if isinstance(output, dict) else []
    answer = ""
    for msg in reversed(messages or []):
        if isinstance(msg, AIMessage):
            answer = str(getattr(msg, "content", "") or "")
            break
    if not answer and messages:
        last = messages[-1]
        answer = str(getattr(last, "content", last))
    retrieved_count = output.get("retrieved_count") if isinstance(output, dict) else None
    print(f"tenant_id: {tenant_id}")
    print(f"thread_id: {thread_id}")
    print(f"latency_ms: {latency_ms}")
    print(f"retrieved_count: {retrieved_count}")
    print("answer:")
    # Avoid Windows console codec crashes on uncommon unicode characters.
    safe_answer = str(answer).encode("cp1252", errors="replace").decode("cp1252", errors="replace")
    print(safe_answer)


def main() -> None:
    parser = argparse.ArgumentParser(description="Run one live graph question.")
    parser.add_argument("--question", required=True)
    parser.add_argument("--tenant-id", default=None)
    args = parser.parse_args()

    tenant_id = args.tenant_id or _latest_tenant_id()
    if not tenant_id:
        raise RuntimeError("No tenant_id found. Provide --tenant-id explicitly.")
    asyncio.run(_run(question=args.question, tenant_id=tenant_id))


if __name__ == "__main__":
    main()
