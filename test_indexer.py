
from langchain_text_splitters import RecursiveCharacterTextSplitter
from app.services.ingest_service import load_documents_from_files
from app.worker.indexing import _prepare_documents_for_indexing, _build_parent_child_documents, _extract_section_from_text

docs = load_documents_from_files(
    ['d:/chatbot_project/ContextMesh-AI/files/files/users/d4f8a53d-41e8-45d6-8223-b9015b11940c/documents/raw/b36ec2062ed84a9185a8ebdec089acae.pdf'], 
    'user', 
    'doc'
)

print('Loaded from files:', len(docs))
splitter = RecursiveCharacterTextSplitter(
    chunk_size=2500,
    chunk_overlap=200,
    separators=['\n\n# ', '\n\n## ', '\n\n### ', '\n\n', '.\n', '\n', ' ', ''],
)
docs_transformed = _prepare_documents_for_indexing(docs[:2], splitter)

parent_rows, child_docs, child_rows = _build_parent_child_documents(
    parent_docs=docs_transformed,
    document_id='doc',
    user_id='user',
    document_version_id='v1',
    child_chunk_size=250,
    child_chunk_overlap=50,
)

print('Total children:', len(child_docs))
for i, d in enumerate(child_docs[:15]):
    text = d.page_content.encode('ascii', errors='ignore').decode()[:80].replace('\n', ' ')
    section = d.metadata.get('section')
    print('Child', i, '| Sec:', section, '| Text:', text)

