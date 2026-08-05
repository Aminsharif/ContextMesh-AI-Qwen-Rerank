
from app.worker.indexing import _build_parent_child_documents
from langchain_core.documents import Document

parent_doc = Document(
    page_content='The Q3 Strategy has been finalized. We are moving from AWS to GCP.',
    metadata={
        'file_name': 'Strategy-Master.pdf',
        'title': '2027 Goals',
        'section': 'Cloud Infrastructure',
        'file_type': 'pdf',
        'category': 'Internal'
    }
)

parent_rows, child_docs, child_rows = _build_parent_child_documents(
    parent_docs=[parent_doc],
    document_id='doc1',
    user_id='user',
    document_version_id='v1',
    child_chunk_size=100,
    child_chunk_overlap=10,
)

print('\n==== METADATA INJECTION VERIFICATION ====')
if child_docs:
    print('First Child Page Content:')
    print(child_docs[0].page_content)
    print('\nKeyword Text:')
    print(child_rows[0]['keyword_text'])

