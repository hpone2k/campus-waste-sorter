"""Score frozen photo inputs through the same HTTP route as the dashboard."""

import argparse
from collections import Counter
import csv
import hashlib
import json
from pathlib import Path
from statistics import median
import time
from urllib.error import HTTPError
from urllib.request import Request, urlopen


ROOT = Path(__file__).resolve().parents[2]
CLASSES = ("Paper", "Can", "Plastic", "General waste")
FIELDS = ("source", "source_id", "sha256", "category", "prediction", "outcome", "status",
          "score", "elapsed_ms", "object", "elevation_sequence", "target_degrees")


def predict(endpoint, raw, confidence):
    request = Request(endpoint, data=raw, headers={
        "Content-Type": "application/octet-stream", "X-Min-Confidence": str(confidence),
        "X-Category-Confidence": json.dumps(dict.fromkeys(CLASSES, confidence)),
    })
    for attempt in range(5):
        try:
            with urlopen(request, timeout=90) as response:
                result = json.load(response)
            break
        except HTTPError as exc:
            if exc.code != 429 or attempt == 4:
                raise
            time.sleep(1 + attempt)
    if result["category_confidence"] != dict.fromkeys(CLASSES, confidence):
        raise ValueError("The server did not use the requested thresholds.")
    boxes = result["detections"]
    if result["status"] == "single" and len(boxes) == 1:
        item = boxes[0]
        if item["category"] not in CLASSES or item["confidence"] < confidence:
            raise ValueError(f"Unexpected accepted detection {item}")
        return result, item["category"], item["confidence"]
    return result, "", ""


def summarize(entries):
    totals = Counter(entry["outcome"] for entry in entries)
    return {"total": len(entries), **{k: totals[k] for k in
            ("correct", "wrong", "review", "correct_rejection", "false_accept")}}


def load_manifest(path, per_class):
    rows = json.loads(path.read_text(encoding="utf-8-sig"))
    if not rows or not all(row["category"] in (*CLASSES, "unsupported") for row in rows):
        raise ValueError("Expected labeled records.")
    if per_class and Counter(row["category"] for row in rows) != dict.fromkeys(CLASSES, per_class):
        raise ValueError("Unexpected main evaluation class counts.")
    if len({(r["source"], str(r["source_id"])) for r in rows}) != len(rows):
        raise ValueError("Repeated source photo ID.")
    if len({r["sha256"].lower() for r in rows}) != len(rows):
        raise ValueError("Repeated image bytes.")
    for row in rows:
        photo = (ROOT / row["path"]).read_bytes()
        if hashlib.sha256(photo).hexdigest() != row["sha256"].lower():
            raise ValueError(f"Image fingerprint changed: {row['source_id']}")
    return rows


def evaluate(args):
    rows = load_manifest(args.manifest, args.per_class)
    entries = []
    version = None
    for count, row in enumerate(rows, 1):
        raw = (ROOT / row["path"]).read_bytes()
        result, prediction, score = predict(args.endpoint, raw, args.confidence)
        if version is None:
            version = result["model"]
        if version != result["model"]:
            raise ValueError("Server changed model during evaluation.")
        if row["category"] == "unsupported":
            outcome = "false_accept" if prediction else "correct_rejection"
        elif not prediction:
            outcome = "review"
        else:
            outcome = "correct" if row["category"] == prediction else "wrong"
        entries.append({**{k: row.get(k, "") for k in FIELDS}, "prediction": prediction,
                        "outcome": outcome, "score": score, "elapsed_ms": result["elapsed_ms"],
                        "status": result["status"]})
        if count % 50 == 0:
            print(f"{args.output.stem}: {count}/{len(rows)} photos", flush=True)
    args.output.parent.mkdir(exist_ok=True, parents=True)
    csv_path = args.output.with_suffix(".csv")
    with csv_path.open("w", encoding="utf-8", newline="") as f:
        writer = csv.DictWriter(f, FIELDS)
        writer.writeheader()
        writer.writerows(entries)
    report = {"model": version, "confidence": args.confidence,
              "manifest_sha256": hashlib.sha256(args.manifest.read_bytes()).hexdigest(),
              "predictions": csv_path.name, "totals": summarize(entries),
              "median_inference_ms": median(e["elapsed_ms"] for e in entries)}
    for field in ("category", "source"):
        report["by_" + field] = {value: summarize([e for e in entries if e[field] == value])
                                 for value in sorted({e[field] for e in entries})}
    args.output.write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
    print(json.dumps(report["totals"]), flush=True)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("manifest", type=Path)
    parser.add_argument("--output", type=Path, required=True, help="Summary JSON (also writes predictions CSV)")
    parser.add_argument("--confidence", type=float, default=.38)
    parser.add_argument("--per-class", type=int, help="Require this exact count of unique photos per bin")
    parser.add_argument("--endpoint", default="http://127.0.0.1:8765/api/detect")
    evaluate(parser.parse_args())
