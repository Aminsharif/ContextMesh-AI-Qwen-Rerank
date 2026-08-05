"""Debug: test the NEW _split_document_by_sections using detect_sections pipeline."""
import sys, os
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

text_path = r"D:\chatbot_project\ContextMesh-AI\files\artifacts\d4f8a53d-41e8-45d6-8223-b9015b11940c\0d05a2d0-73c8-4040-aed4-c01a1add1bf4\normalized\9723e275-2f15-4263-b78e-c14bb7d68d06.txt"
with open(text_path, "r", encoding="utf-8") as f:
    content = f.read()

from app.ingest.section_detection.pipeline import detect_sections

print("=== Headings detected by the section_detection pipeline ===\n")
detections = detect_sections(content)
detections = sorted(detections, key=lambda d: d.line_index)
for d in detections:
    print(f"  LINE {d.line_index+1:3d}: '{d.raw_text}'  label={d.canonical_label}  conf={d.confidence:.4f}  kind={d.surface_kind}")

print(f"\n=== Simulated NEW _split_document_by_sections() segments ===\n")
lines = content.splitlines()
spans = []
if detections and detections[0].line_index > 0:
    spans.append(("main", 0, detections[0].line_index))
for i, det in enumerate(detections):
    start = det.line_index
    end = detections[i + 1].line_index if i + 1 < len(detections) else len(lines)
    spans.append((det.raw_text, start, end))

for i, (heading, start, end) in enumerate(spans):
    segment_text = "\n".join(lines[start:end]).strip()
    preview = segment_text[:150].replace("\n", " | ")
    print(f"  SEGMENT {i}: section='{heading}'")
    print(f"    lines {start+1}-{end}, chars={len(segment_text)}")
    print(f"    preview: {preview}...")
    print()

# Specifically check where the "Jr. Software Engineer" content lands
target = "Jr. Software Engineer"
for i, (heading, start, end) in enumerate(spans):
    segment_text = "\n".join(lines[start:end])
    if target in segment_text:
        print(f"  >>> '{target}' found in SEGMENT {i}: section='{heading}' <<<")
