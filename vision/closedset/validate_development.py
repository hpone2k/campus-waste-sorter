"""Run model-development checks only: grouped validation and the website's four published fixtures."""

import json
import statistics
import time
from collections import Counter

from PIL import Image

if __package__:
    from .detector import WasteDetector
    from .network import CATEGORIES
    from .train_classifier import HERE, ROOT, RUNTIME, original, read_rows, region
else:
    from closedset.detector import WasteDetector
    from closedset.network import CATEGORIES
    from closedset.train_classifier import (
        HERE,
        ROOT,
        RUNTIME,
        original,
        read_rows,
        region,
    )

REFERENCES = {
    "Can": "vision-sample.jpg",
    "Paper": "test-photos/newspaper.jpg",
    "Plastic": "test-photos/plastic-bottle.jpg",
    "General waste": "test-photos/orange-peel.jpg",
}


def run(path):
    assert path.resolve() == (HERE / "val.json").resolve(), (
        "Use the internal grouped validation manifest"
    )
    model = WasteDetector()
    reference = []
    rows = []
    elapsed = []
    for category, name in REFERENCES.items():
        im = Image.open(ROOT / "design-preview" / name).convert("RGB")
        for k in range(4):
            t = time.monotonic()
            items, status = model.detect_scene(im)
            elapsed.append(time.monotonic() - t)
            reference.append(
                dict(expected=category, turn=k, status=status, items=items)
            )
            print(
                "reference",
                category,
                k,
                status,
                [(x["category"], x["confidence"], x["routing_reason"]) for x in items],
                flush=True,
            )
            im = im.transpose(Image.Transpose.ROTATE_90)
    for idx, row in enumerate(read_rows(path)):
        im = region(original(row), row, False)
        t = time.monotonic()
        items, status = model.detect_scene(im)
        elapsed.append(time.monotonic() - t)
        one = items[0] if status == "single" and len(items) == 1 else {}
        expected = row["category"]
        correct = (
            (one.get("category") == expected)
            if expected in CATEGORIES
            else status == "none"
        )
        rows.append(
            dict(
                source_id=row["source_id"],
                expected=expected,
                category=one.get("category"),
                reason=one.get("routing_reason"),
                status=status,
                correct=correct,
            )
        )
        if (idx + 1) % 100 == 0:
            print("verified", idx + 1, flush=True)
    report = dict(
        references=reference,
        validation=rows,
        median_warm_ms=round(statistics.median(elapsed[1:]) * 1000),
    )
    (RUNTIME / "development-routing.json").write_text(json.dumps(report, indent=1))
    print(
        "complete",
        len(rows),
        "correct",
        sum(v["correct"] for v in rows),
        "reasons",
        Counter(v["reason"] for v in rows),
        flush=True,
    )


if __name__ == "__main__":
    run(HERE / "val.json")
