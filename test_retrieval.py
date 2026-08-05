
import asyncio
from app.agent.retrieval import make_hybrid_retrievers
from app.core.config import get_settings
from langchain_core.runnables import RunnableConfig

settings = get_settings()

async def main():
    config = RunnableConfig(configurable={'retriever_provider': 'pgvector', 'user_id': 'user'})
    with make_hybrid_retrievers(config) as (vector_retriever, bm25_retriever):
        v_docs = await vector_retriever.ainvoke('abstract', config)
        b_docs = await bm25_retriever.ainvoke('abstract', config)
        
        print('BM25 docs:', len(b_docs))
        for i, d in enumerate(b_docs):
            print('B', i, ':', d.page_content.encode('ascii', errors='ignore').decode()[:100])
            
        print('Vector docs:', len(v_docs))
        for i, d in enumerate(v_docs):
            print('V', i, ':', d.page_content.encode('ascii', errors='ignore').decode()[:100])

asyncio.run(main())

