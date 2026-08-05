"""Canonical section concepts + their prototype phrases.

Each concept gets several synonym phrases. At classifier load time we
embed every phrase, then average the embeddings per concept to produce
ONE centroid per concept. Classification = max cosine across centroids.

Why phrases instead of single words: single-token embeddings on
SentenceTransformer-style models are noisy. Short phrases that name the
concept give a more stable centroid.

Why this list specifically:
  - Covers the structural shape of academic papers, technical reports,
    user manuals, and policy documents — the four families we expect.
  - Synonyms are deliberately language-flexible (we currently use English
    only but the centroid approach extends trivially to multilingual
    embeddings if you swap the model).
  - Adding a new concept is a one-tuple change here; no code edits.
"""

# concept_label -> list of synonym phrases used to build the centroid.
# Keep concepts short and meaningful: the cosine match is between the
# candidate heading and these centroids.
PROTOTYPE_CONCEPTS: dict[str, list[str]] = {
    "abstract": [
        "abstract",
        "summary of the paper",
        "paper abstract",
    ],
    "introduction": [
        "introduction",
        "background and motivation",
        "overview of the work",
    ],
    "related_work": [
        "related work",
        "prior work",
        "literature review",
        "background research",
    ],
    "method": [
        "method",
        "methodology",
        "approach",
        "experimental setup",
        "materials and methods",
    ],
    "results": [
        "results",
        "experimental results",
        "findings",
        "evaluation results",
    ],
    "discussion": [
        "discussion",
        "analysis",
        "discussion and analysis",
    ],
    "conclusion": [
        "conclusion",
        "concluding remarks",
        "summary and future work",
    ],
    "references": [
        "references",
        "bibliography",
        "citations",
    ],
    "appendix": [
        "appendix",
        "supplementary material",
        "supporting information",
    ],
    "acknowledgments": [
        "acknowledgments",
        "acknowledgements",
        "thanks",
    ],
    # Document/manual-flavored concepts so non-academic docs also match.
    "overview": [
        "overview",
        "executive summary",
        "at a glance",
    ],
    "configuration": [
        "configuration",
        "settings",
        "setup instructions",
    ],
    "troubleshooting": [
        "troubleshooting",
        "common issues",
        "known problems",
    ],
    "api_reference": [
        "api reference",
        "endpoints",
        "function reference",
    ],
}
