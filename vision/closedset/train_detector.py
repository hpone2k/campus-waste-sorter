"""Train four supervised YOLO11 categories on source-annotated object boxes.

Image-only category rows are trained by the companion classifier. A missing box
on a positive image is never converted to an empty detector label.
"""

import argparse
import json
import shutil
from collections import Counter
from pathlib import Path

from ultralytics import YOLO

if __package__:
    from .network import CATEGORIES, DETECTOR
    from .train_classifier import (
        HERE,
        ROOT,
        RUNTIME,
        audit,
        boxes_for,
        original,
        read_rows,
    )
else:
    from network import CATEGORIES, DETECTOR
    from train_classifier import (
        HERE,
        ROOT,
        RUNTIME,
        audit,
        boxes_for,
        original,
        read_rows,
    )


def reviewed_extents(path):
    if not path.is_file():
        return {}
    rows = json.loads(path.read_text(encoding="utf-8-sig"))
    if isinstance(rows, list):
        rows = {row["sha256"]: row for row in rows}
    return {
        digest.lower(): row
        for digest, row in rows.items()
        if row.get("reviewed") is True
    }


def write_dataset(train, val, dst, supplemental):
    counts = {}
    supervision = {}
    for part, rows in (("train", train), ("val", val)):
        image_dir = dst / "images" / part
        label_dir = dst / "labels" / part
        image_dir.mkdir(parents=True, exist_ok=True)
        label_dir.mkdir(parents=True, exist_ok=True)
        listing = []
        counts[part] = Counter()
        supervision[part] = {}
        for row in rows:
            cat = row["category"]
            boxes = boxes_for(row)
            method = "publisher"
            if not boxes and cat in CATEGORIES:
                reviewed = supplemental.get(row["sha256"].lower(), {})
                boxes = boxes_for(reviewed)
                method = "reviewed_extent"
            if cat not in CATEGORIES:
                empty_crop = (
                    cat == "Background"
                    and row.get("subtype") == "unannotated background region"
                )
                if not (row.get("verified_background") or empty_crop):
                    continue
                boxes = []
            elif not boxes:
                continue
            im = original(row)
            im.thumbnail((640, 640))
            name = row["sha256"]
            target = image_dir / (name + ".jpg")
            if not target.exists():
                im.save(target, quality=91)
            labels = []
            for x1, y1, x2, y2 in boxes:
                labels.append(
                    f"{CATEGORIES.index(cat)} {(x1 + x2) / 2:.7f} {(y1 + y2) / 2:.7f} {x2 - x1:.7f} {y2 - y1:.7f}"
                )
            (label_dir / (name + ".txt")).write_text("\n".join(labels))
            listing.append(target.resolve().as_posix())
            counts[part][cat] += len(boxes) if cat in CATEGORIES else 1
            detail = supervision[part].setdefault(
                cat,
                {
                    "photos": 0,
                    "boxes": 0,
                    "publisher_photos": 0,
                    "reviewed_extent_photos": 0,
                },
            )
            detail["photos"] += 1
            detail["boxes"] += len(boxes)
            if boxes:
                detail[method + "_photos"] += 1
        (dst / (part + ".txt")).write_text("\n".join(listing) + "\n")
    if any(sum(counts[p][c] for c in CATEGORIES) == 0 for p in counts):
        raise ValueError(f"Missing supervised target boxes: {counts}")
    missing = [c for c in CATEGORIES if not counts["train"][c]]
    if missing:
        raise ValueError(f"No training boxes for {missing}. Supply source annotations.")
    yaml = dst / "dataset.yaml"
    import yaml as yml

    yaml.write_text(
        yml.safe_dump(
            dict(
                path=dst.resolve().as_posix(),
                train="train.txt",
                val="val.txt",
                names=list(CATEGORIES),
            )
        )
    )
    (dst / "counts.json").write_text(json.dumps(counts, indent=2))
    (dst / "supervision.json").write_text(json.dumps(supervision, indent=2))
    return yaml, counts


def fit(args):
    train, val = read_rows(args.train), read_rows(args.val)
    audit(train, val)
    dst = RUNTIME / "detector-data"
    yaml, counts = write_dataset(train, val, dst, reviewed_extents(args.overlay))
    print("ANNOTATED", json.dumps(counts), flush=True)
    yolo = YOLO(str(args.pretrained))
    yolo.train(
        data=str(yaml),
        imgsz=args.size,
        epochs=args.epochs,
        batch=args.batch,
        workers=args.workers,
        device=args.device,
        project=str(RUNTIME / "detector"),
        name="fit",
        exist_ok=True,
        degrees=180.0,
        translate=0.11,
        scale=0.30,
        shear=4.0,
        perspective=0.00025,
        mosaic=0.35,
        close_mosaic=2,
        fliplr=0.5,
        flipud=0.0,
        mixup=0.0,
        hsv_h=0.012,
        hsv_s=0.42,
        hsv_v=0.30,
        cos_lr=True,
        optimizer="AdamW",
        lr0=0.0015,
        lrf=0.08,
        weight_decay=0.001,
        patience=5,
        seed=9466,
        pretrained=True,
        freeze=7,
        plots=False,
        verbose=False,
        amp=True,
        deterministic=False,
    )
    best = Path(yolo.trainer.best)
    if not best.is_file():
        raise RuntimeError("YOLO training finished without best weights")
    DETECTOR.parent.mkdir(exist_ok=True)
    tmp = DETECTOR.with_suffix(".tmp")
    shutil.copyfile(best, tmp)
    tmp.replace(DETECTOR)
    model = YOLO(str(DETECTOR))
    assert list(model.names.values()) == list(CATEGORIES)
    print("FROZEN DETECTOR", DETECTOR, flush=True)


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--train", type=Path, default=HERE / "train.json")
    ap.add_argument("--val", type=Path, default=HERE / "val.json")
    ap.add_argument("--overlay", type=Path, default=HERE / "material-localization.json")
    ap.add_argument(
        "--pretrained",
        type=Path,
        default=ROOT / "vision/.runtime/fourclass-pretrained/yolo11s.pt",
    )
    ap.add_argument("--epochs", type=int, default=12)
    ap.add_argument("--size", type=int, default=416)
    ap.add_argument("--batch", type=int, default=16)
    ap.add_argument("--workers", type=int, default=2)
    ap.add_argument("--device", default="0")
    fit(ap.parse_args())
