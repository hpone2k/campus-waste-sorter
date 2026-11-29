"""Measure localization of each benchmark TACO target in its uncropped, camera-sized scene."""

import argparse
import csv
import hashlib
import io
import json
from pathlib import Path

from PIL import Image, ImageOps
from build import DATA, HERE, download
from score import predict


def iou(a, b):
    overlap = max(0, min(a[2], b[2]) - max(a[0], b[0])) * max(0, min(a[3], b[3]) - max(a[1], b[1]))
    union = (a[2]-a[0])*(a[3]-a[1]) + (b[2]-b[0])*(b[3]-b[1]) - overlap
    return overlap / union if union > 0 else 0


def evaluate(args):
    manifest = json.loads((HERE / "manifest.json").read_text(encoding="utf-8"))
    annotation_path = DATA / "cache/taco.json"
    if not annotation_path.exists():
        annotation_path.parent.mkdir(parents=True, exist_ok=True)
        annotation_path.write_bytes(download("https://raw.githubusercontent.com/pedropro/TACO/master/data/annotations.json"))
    metadata = json.loads(annotation_path.read_bytes())
    annotations = {r["id"]: r for r in metadata["annotations"]}
    source_images = {r["id"]: r for r in metadata["images"]}
    entries = []
    for row in manifest:
        if row["source"] != "TACO":
            continue
        ann = annotations[row["annotation_id"]]
        src = source_images[ann["image_id"]]
        path = DATA / "cache/taco-source" / (str(src["id"]) + ".jpg")
        raw = path.read_bytes() if path.exists() else download(row["url"])
        if hashlib.sha256(raw).hexdigest() != row["source_sha256"]:
            raise ValueError(f"Original scene changed: {row['source_id']}")
        with Image.open(io.BytesIO(raw)) as image:
            image = (ImageOps.exif_transpose(image) if row["exif_transpose"] else image).convert("RGB")
            image.thumbnail((640, 640), Image.Resampling.LANCZOS)
            stream = io.BytesIO()
            image.save(stream, "JPEG", quality=90)
        result, _, _ = predict(args.endpoint, stream.getvalue(), args.confidence)
        x, y, w, h = ann["bbox"]
        sw, sh = src["width"], src["height"]
        box = (x / sw, y / sh, (x+w) / sw, (y+h) / sh)
        same_class = [d for d in result["detections"] if d["category"] == row["category"]]
        overlap = max((iou(box, d["box"]) for d in same_class), default=0)
        entries.append({"source_id": row["source_id"], "category": row["category"],
                        "status": result["status"], "area_fraction": round(w*h/(sw*sh), 5),
                        "best_same_class_iou": round(overlap, 5), "localized": int(overlap >= .5)})
        if len(entries) % 50 == 0:
            print(f"{args.output.stem}: {len(entries)} full scenes", flush=True)
    if not entries:
        raise ValueError("No TACO scenes in manifest")
    with args.output.open("w", newline="", encoding="utf-8") as f:
        writer = csv.DictWriter(f, entries[0])
        writer.writeheader()
        writer.writerows(entries)
    print(f"Target correctly classified and localized in {sum(e['localized'] for e in entries)}/{len(entries)} scenes.")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--endpoint", default="http://127.0.0.1:8765/api/detect")
    parser.add_argument("--confidence", type=float, default=.38)
    parser.add_argument("--output", type=Path, required=True)
    evaluate(parser.parse_args())
