"""Bake waste prompts into local YOLOE weights, reusing the BusGuard text encoder."""

import argparse
import os
from pathlib import Path

from ultralytics import YOLOE

from archived_openvocab import PROMPTS, WEIGHTS


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("source", type=Path, help="Folder containing yoloe-26s-seg.pt and mobileclip2_b.ts")
    args = parser.parse_args()
    source = args.source.resolve()
    for name in ("yoloe-26s-seg.pt", "mobileclip2_b.ts"):
        if not (source / name).is_file():
            parser.error(f"Missing {source / name}")

    # The upstream text encoder resolves its .ts file from the working directory.
    os.chdir(source)
    detector = YOLOE(str(source / "yoloe-26s-seg.pt"))
    detector.set_classes(list(PROMPTS))
    WEIGHTS.parent.mkdir(exist_ok=True)
    temporary = WEIGHTS.with_suffix(".tmp.pt")
    detector.save(str(temporary))
    temporary.replace(WEIGHTS)
    print(f"Saved {len(PROMPTS)} waste and review labels to {WEIGHTS}")


if __name__ == "__main__":
    main()
