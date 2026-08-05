"""Check which section each target content line falls under."""
import sys; sys.path.insert(0, '.')
text = open(r'D:\chatbot_project\ContextMesh-AI\files\artifacts\d4f8a53d-41e8-45d6-8223-b9015b11940c\0d05a2d0-73c8-4040-aed4-c01a1add1bf4\normalized\9723e275-2f15-4263-b78e-c14bb7d68d06.txt','r',encoding='utf-8').read()
targets = [
    'management web solution for Malaysian client',
    'Jr. Software Engineer',
    'Bizness Roots (Web ERP): developed Help Center module using ASP',
    'Knowledge AI-Fast API',
]
from app.ingest.section_detection.pipeline import detect_sections
dets = sorted(detect_sections(text), key=lambda d: d.line_index)
lines = text.splitlines()
for t in targets:
    for line_idx, line in enumerate(lines):
        if t in line:
            section = 'main'
            for d in dets:
                if d.line_index <= line_idx:
                    section = d.raw_text
                else:
                    break
            print(f'Content: "{t}"')
            print(f'  -> line {line_idx+1}, section: "{section}"')
            break
