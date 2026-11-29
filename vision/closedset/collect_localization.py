"""Collect native, human-annotated Open Images V6 training scenes and their attribution."""

import csv
import json
import subprocess
from collections import Counter, defaultdict
from concurrent.futures import ThreadPoolExecutor
from hashlib import sha256
from io import BytesIO
from pathlib import Path

import requests
from PIL import Image

ROOT = Path(__file__).resolve().parents[2]
HERE = Path(__file__).parent
CACHE = ROOT / "vision/.runtime/fourclass-data/cache"
DEST = ROOT / "vision/.runtime/closedset-data/oi-boxes"
LABELS = {
    "/m/05gqfk": ("Plastic", "plastic bag", 155),
    "/m/0frqm": ("Paper", "paper envelope", 65),
    "/m/0bt_c3": ("Paper", "book", 65),
}


def main():
    DEST.mkdir(parents=True, exist_ok=True)
    linefilter = ["rg", "-F"]
    for code in LABELS:
        linefilter.extend(["-e", "," + code + ","])
    result = subprocess.run(
        linefilter + [str(CACHE / "oidv6-train-annotations-bbox.csv")],
        capture_output=True,
        check=True,
    )
    by_label = defaultdict(lambda: defaultdict(list))
    for row in csv.reader(result.stdout.decode().splitlines()):
        ident, code = row[0], row[2]
        flags = row[10:13]
        if "1" in flags:
            continue
        box = list(map(float, (row[4], row[6], row[5], row[7])))
        if (box[2] - box[0]) * (box[3] - box[1]) < 0.035:
            continue
        by_label[code][ident].append(box)
    chosen = {}
    for code, (category, name, n) in LABELS.items():
        for ident in sorted(
            by_label[code], key=lambda i: sha256((i + code).encode()).digest()
        ):
            if ident in chosen:
                continue
            chosen[ident] = (code, category, name, by_label[code][ident])
            n -= 1
            if not n:
                break
    with (CACHE / "oid-train-attribution.csv").open(encoding="utf8") as f:
        meta = {r["ImageID"]: r for r in csv.DictReader(f) if r["ImageID"] in chosen}

    def get(ident):
        path = DEST / (ident + ".jpg")
        code, cat, name, boxes = chosen[ident]
        metadata = meta.get(ident)
        if not metadata:
            return None
        url = "https://open-images-dataset.s3.amazonaws.com/train/" + ident + ".jpg"
        try:
            if not path.exists():
                resp = requests.get(url, timeout=30)
                resp.raise_for_status()
                im = Image.open(BytesIO(resp.content)).convert("RGB")
                im.thumbnail((768, 768))
                im.save(path, quality=92)
            return dict(
                path=path.relative_to(ROOT).as_posix(),
                category=cat,
                source="Open Images V6 train",
                source_id=ident,
                physical_group="oi-" + ident,
                group="oi-" + ident,
                subtype=name,
                boxes=boxes,
                sha256=sha256(path.read_bytes()).hexdigest(),
                url=url,
                landing_url=metadata["OriginalLandingURL"],
                flickr_id=metadata["OriginalLandingURL"].rstrip("/").rsplit("/", 1)[-1],
                license=metadata["License"],
                author=metadata["Author"],
                original_md5=metadata["OriginalMD5"],
            )
        except (requests.RequestException, OSError):
            return None

    with ThreadPoolExecutor(18) as ex:
        rows = [r for r in ex.map(get, chosen) if r is not None]
    (HERE / "data-oi-localization.json").write_text(
        json.dumps(rows, indent=1), encoding="utf8"
    )
    print("Complete", len(rows), Counter(r["category"] for r in rows), flush=True)


if __name__ == "__main__":
    main()
