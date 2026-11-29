"""Rebuild the fixed waste-photo benchmark from its provenance manifest."""

import argparse
import hashlib
import io
import json
import os
import time
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from urllib.request import Request, urlopen

from PIL import Image, ImageOps


HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
DATA = ROOT / "vision" / ".runtime" / "waste400"
CATEGORIES = ("Paper", "Can", "Plastic", "General waste")


def digest(data):
    return hashlib.sha256(data).hexdigest()


def download(url):
    for attempt in range(3):
        try:
            request = Request(url, headers={"User-Agent": "CampusWasteBenchmark/1.0"})
            with urlopen(request, timeout=40) as response:
                return response.read()
        except OSError:
            if attempt == 2:
                raise
            time.sleep(attempt + 1)


def make_input(raw, record):
    """Preserve full-frame RealWaste JPEGs; crop only the annotated TACO item."""
    if record["crop_xyxy"] is None:
        return raw
    with Image.open(io.BytesIO(raw)) as source:
        frame = ImageOps.exif_transpose(source) if record["exif_transpose"] else source
        crop = frame.convert("RGB").crop(tuple(record["crop_xyxy"]))
        crop.thumbnail((640, 640), Image.Resampling.LANCZOS)
        output = io.BytesIO()
        crop.save(output, format="JPEG", quality=92, subsampling=0, optimize=False)
    return output.getvalue()


def materialize(record, verify_only):
    destination = (ROOT / record["path"]).resolve()
    if not destination.is_relative_to(DATA / "images"):
        raise ValueError("Unexpected benchmark output path")
    if destination.exists() and digest(destination.read_bytes()) == record["sha256"]:
        return
    if verify_only:
        raise ValueError(f"Missing or changed benchmark input: {destination}")
    raw = download(record["url"])
    if digest(raw) != record["source_sha256"]:
        raise ValueError(f"Changed upstream image: {record['source_id']}")
    image = make_input(raw, record)
    if digest(image) != record["sha256"]:
        raise ValueError(f"Image conversion differs from manifest: {record['source_id']}")
    destination.parent.mkdir(parents=True, exist_ok=True)
    temporary = destination.with_suffix(".part")
    temporary.write_bytes(image)
    os.replace(temporary, destination)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--verify-only", action="store_true")
    parser.add_argument("--workers", type=int, default=5)
    args = parser.parse_args()
    records = json.loads((HERE / "manifest.json").read_text(encoding="utf-8"))
    if Counter(r["category"] for r in records) != {category: 100 for category in CATEGORIES}:
        raise ValueError("Expected exactly 100 inputs per category")
    if any(len({r[key] for r in records}) != 400 for key in ("path", "source_id", "source_sha256", "sha256")):
        raise ValueError("Duplicate benchmark photo, path or source ID")
    with ThreadPoolExecutor(max_workers=max(1, min(args.workers, 12))) as pool:
        list(pool.map(lambda record: materialize(record, args.verify_only), records))
    print("Verified 400 distinct inputs, 100 per category.")


if __name__ == "__main__":
    main()
