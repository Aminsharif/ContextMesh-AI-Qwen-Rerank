"""Debug: verify the dynamic classifier accepts ANY structurally-valid heading."""
import sys, os
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

test_headings = [
    ("Professional Experience",  "all_caps",    0.8),
    ("PROFESSIONAL EXPERIENCE",  "all_caps",    0.8),
    ("Featured Projects",        "title_case",  0.8),
    ("FEATURED PROJECTS",        "all_caps",    0.8),
    ("Education",                "title_case",  0.8),
    ("Skills",                   "title_case",  0.8),
    ("Work Experience",          "title_case",  0.8),
    ("Certifications",           "title_case",  0.8),
    ("Contact Information",      "title_case",  0.8),
    ("Technical Skills",         "title_case",  0.6),
    ("Employment History",       "title_case",  0.8),
    ("Career Summary",           "title_case",  0.8),
    ("Abstract",                 "title_case",  0.8),
    ("Introduction",             "title_case",  0.8),
    ("Related Work",             "title_case",  0.8),
    ("Conclusion",               "title_case",  0.8),
    ("Jr. Software Engineer",    "title_case",  0.2),
    ("Software Engineer",        "title_case",  0.2),
    ("Hobbies and Interests",    "title_case",  0.8),
    ("Volunteer Work",           "title_case",  0.8),
    ("Military Service",         "title_case",  0.8),
    ("Board Memberships",        "title_case",  0.8),
]

from app.ingest.section_detection.candidates import HeadingCandidate
from app.ingest.section_detection.classifier import classify, ACCEPT_CONFIDENCE, REJECT_CONFIDENCE

print(f"ACCEPT={ACCEPT_CONFIDENCE}  REJECT={REJECT_CONFIDENCE}\n")
print(f"{'Heading':<30} {'kind':<16} {'iso':>4} {'label':<30} {'conf':>6} {'proto':>5} {'status'}")
print("-" * 115)
for heading, surface_kind, isolation in test_headings:
    cand = HeadingCandidate(line_index=0, raw_text=heading, surface_kind=surface_kind, isolation_score=isolation)
    r = classify(cand)
    status = "ACCEPTED" if r.canonical_label else ("UNCERTAIN" if REJECT_CONFIDENCE <= r.confidence < ACCEPT_CONFIDENCE else "REJECTED")
    proto = "yes" if r.is_prototype_match else "no"
    print(f"  {heading:<28} {surface_kind:<16} {isolation:>4.1f} {r.canonical_label or '(none)':<30} {r.confidence:>6.4f} {proto:>5} [{status}]")
