"""Score labeled views through the same local endpoint the dashboard uses."""

import argparse
from collections import Counter
import json
from pathlib import Path
from urllib.request import Request, urlopen


CATEGORIES = {"Paper", "Can", "Plastic", "General waste", "unsupported"}
ENDPOINT = "http://127.0.0.1:8765/api/detect"


def score_views(manifest, confidence):
    rows = json.loads(manifest.read_text(encoding="utf-8-sig"))
    counts = Counter()
    by_object = {}
    views = []
    for row in rows:
        category = row["category"]
        if category not in CATEGORIES:
            raise ValueError(f"Unknown reference category {category!r} for {row['file']}.")
        photo = manifest.parent / row["file"]
        request = Request(ENDPOINT, data=photo.read_bytes(),
                          headers={"X-Min-Confidence": str(confidence), "Content-Type": "application/octet-stream"})
        with urlopen(request, timeout=30) as response:
            result = json.load(response)
        boxes = result["detections"]
        prediction = boxes[0]["category"] if result["status"] == "single" and len(boxes) == 1 else None
        if category == "unsupported":
            outcome = "false_accept" if prediction else "correct_rejection"
        elif prediction is None:
            outcome = "abstained"
        else:
            outcome = "correct" if prediction == category else "wrong"
        counts[outcome] += 1
        by_object.setdefault(str(row["object"]), Counter())[outcome] += 1
        views.append({**row, "prediction": prediction, "status": result["status"], "outcome": outcome})
    return {"dataset": manifest.parent.name, "count": len(rows), "totals": counts,
            "by_object": by_object, "views": views}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("manifests", type=Path, nargs="+", help="JSON arrays with file, object and category fields")
    parser.add_argument("--confidence", type=float, default=0.38)
    parser.add_argument("--output", type=Path, help="Save individual predictions alongside the summary")
    args = parser.parse_args()
    if not 0.18 <= args.confidence <= 1:
        parser.error("--confidence must be between 0.18 and 1")
    reports = []
    for manifest in args.manifests:
        report = score_views(manifest, args.confidence)
        print(json.dumps({k: v for k, v in report.items() if k != "views"}), flush=True)
        reports.append(report)
    if args.output:
        args.output.write_text(json.dumps({"confidence": args.confidence, "reports": reports}, indent=2),
                               encoding="utf-8")


if __name__ == "__main__":
    main()
