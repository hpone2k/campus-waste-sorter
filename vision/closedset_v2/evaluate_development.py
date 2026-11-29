"""Matched routing on immutable development groups and the four public dashboard references."""

import argparse
from collections import Counter, defaultdict
import json
from pathlib import Path
import statistics
import time
from PIL import Image

from vision.closedset.detector import WasteDetector as OriginalDetector
from vision.closedset.network import CATEGORIES
from vision.closedset.train_classifier import HERE, ROOT, original, read_rows, region
from vision.closedset.validate_development import REFERENCES
from .candidate import WasteDetector as CandidateDetector
from .train import FIELD_CANS, FIELD_CONTROLS, FIELD_PACK_CALIB, RUNTIME


def examples(partition, panel):
    if partition == "references":
        for name, path in REFERENCES.items():
            with Image.open(ROOT / "design-preview" / path) as src:
                image = src.convert("RGB")
            for turn in range(4):
                yield "Dashboard", f"{path}@{turn}", name, image
                image = image.transpose(Image.Transpose.ROTATE_90)
    else:
        if partition == "legacy":
            rows = read_rows(HERE / "val.json")
        elif partition == "field":
            grouped = read_rows(FIELD_CANS) + read_rows(FIELD_CONTROLS)
            rows = [r for r in grouped if r["split"] == "val"] + read_rows(FIELD_PACK_CALIB)
        else:
            if not panel:
                raise ValueError("Pass --can-panel for the ground development assessment")
            rows = read_rows(panel)
        for row in rows:
            yield row["source"], row["source_id"], row["category"], region(original(row), row, False)


def run(version, partitions, panel):
    model = OriginalDetector() if version == "v1" else CandidateDetector()
    RUNTIME.mkdir(parents=True, exist_ok=True)
    for name in partitions:
        details = []
        by_category = defaultdict(Counter)
        by_source = defaultdict(Counter)
        for source, source_id, target, image in examples(name, panel):
            start = time.monotonic()
            items, status = model.detect_scene(image)
            elapsed = round((time.monotonic() - start) * 1000, 1)
            one = items[0] if status == "single" and len(items) == 1 else {}
            result = one.get("category", status)
            actual = target if target in CATEGORIES else "none"
            correct = actual == result
            by_category[actual][result] += 1
            by_source[source + " / " + actual][result] += 1
            details.append(dict(source=source, source_id=source_id, target=actual, result=result, correct=correct,
                                reason=one.get("routing_reason"), probability=one.get("model_confidence"), ms=elapsed))
        summary = dict(
            correct=sum(r["correct"] for r in details), n=len(details),
            category=by_category, source_category=by_source,
            median_warm_ms=round(statistics.median([r["ms"] for r in details][1:]), 1),
        )
        output = RUNTIME / f"development-{version}-{name}.json"
        output.write_text(json.dumps(dict(summary=summary, rows=details), indent=1))
        print(version, name, json.dumps(summary), flush=True)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("version", choices=("v1", "v2"))
    parser.add_argument("partitions", nargs="+", choices=("legacy", "field", "references", "ground"))
    parser.add_argument("--can-panel", type=Path)
    args = parser.parse_args()
    run(args.version, args.partitions, args.can_panel)
