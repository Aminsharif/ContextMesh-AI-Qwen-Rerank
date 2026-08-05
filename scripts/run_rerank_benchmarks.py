import argparse
import json
import sys
from pathlib import Path

# Add the project root to sys.path to resolve the 'app' module
project_root = str(Path(__file__).parent.parent.absolute())
if project_root not in sys.path:
    sys.path.append(project_root)


from app.agent.graph.graph import run_rerank_quality_benchmark


def main() -> None:
    parser = argparse.ArgumentParser(description="Run rerank quality benchmark suite.")
    parser.add_argument("--input", required=True, help="Path to benchmark cases JSON file.")
    parser.add_argument("--k", type=int, default=5, help="Top-K cutoff for Recall@K and nDCG@K.")
    parser.add_argument("--output", default="", help="Optional output JSON path.")
    args = parser.parse_args()

    input_path = Path(args.input)
    payload = json.loads(input_path.read_text(encoding="utf-8"))
    if not isinstance(payload, dict):
        raise ValueError("Benchmark input must be a JSON object")
    cases = payload.get("cases")
    if not isinstance(cases, list):
        raise ValueError("Benchmark input must include `cases` list")

    report = run_rerank_quality_benchmark(cases=cases, k=int(args.k))
    output_text = json.dumps(report, indent=2, ensure_ascii=False)
    if str(args.output or "").strip():
        Path(args.output).write_text(output_text, encoding="utf-8")
    print(output_text)


if __name__ == "__main__":
    main()
