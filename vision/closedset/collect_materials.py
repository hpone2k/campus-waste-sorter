"""Build the manually screened Paper and Plastic source-photo manifest."""

from collections import Counter
from concurrent.futures import ThreadPoolExecutor
import gzip
import hashlib
from io import BytesIO
import json
from pathlib import Path
import re
from zipfile import ZipFile

import cv2
import numpy as np
from PIL import Image, ImageOps

from fetch_realwaste_materials import OUTPUT, REALWASTE, ROOT, RUNTIME
from material_review import EXCLUDE, RW_PLASTIC


HERE = Path(__file__).resolve().parent
TRASH_REV = "6fa2b878c6c1b4304b91109070ce0edf9279bb31"
TRASH_URL = f"https://raw.githubusercontent.com/garythung/trashnet/{TRASH_REV}/data/dataset-resized.zip"
TRASH_LICENSE = f"https://github.com/garythung/trashnet/blob/{TRASH_REV}/LICENSE"
RW_LICENSE = f"https://github.com/sam-single/realwaste/blob/{REALWASTE}/README.md"


def hashes(data, rotate):
    with Image.open(BytesIO(data)) as image:
        im = ImageOps.exif_transpose(image).convert("L").resize((32, 32), Image.Resampling.LANCZOS)
    n = np.asarray(im, dtype=np.float32)
    views = [np.rot90(a, k) for a in (n, np.fliplr(n)) for k in range(4)] if rotate else [n]
    result = []
    for v in views:
        dct = cv2.dct(v)[:8, :8].ravel()
        result.append(int.from_bytes(np.packbits(dct > np.median(dct[1:])).tobytes(), "big"))
    return np.array(result, np.uint64)


def material_type(row, num):
    cat, raw = row["category"], row["source_label"].lower()
    if raw == "cardboard":
        return "cardboard box, carton or paperboard packaging"
    if cat == "Paper":
        return "paper sheet, newspaper, envelope or print publication"
    if row["source"] == "RealWaste":
        for name, samples in RW_PLASTIC.items():
            if num in samples:
                return name
    return "rigid plastic packaging or container"


def rows():
    with gzip.open(ROOT / "vision/semantic-training-manifest.json.gz") as f:
        old = json.load(f)
    trash = RUNTIME / "trashnet.zip"
    if not trash.exists():
        import requests
        response = requests.get(TRASH_URL, timeout=180)
        response.raise_for_status()
        trash.write_bytes(response.content)
    directory = OUTPUT / "trashnet"
    directory.mkdir(exist_ok=True, parents=True)
    with ZipFile(trash) as arc:
        for r in old:
            if r["source"] != "TrashNet" or r["category"] not in ("Paper", "Plastic") or r["split"] != "train":
                continue
            member = r["file"]
            target = directory / Path(member).name
            if not target.exists():
                target.write_bytes(arc.read(member))
            yield dict(source=r["source"], source_id=member, category=r["category"], source_label=member.split("/")[1],
                       url=TRASH_URL, archive_member=member, license="MIT", license_url=TRASH_LICENSE,
                       path=target.relative_to(ROOT).as_posix(), source_revision=TRASH_REV)
    for r in json.loads((OUTPUT / "realwaste-candidates.json").read_bytes()):
        yield {**r, "license": "CC BY-NC-SA 4.0 (author repository)", "license_url": RW_LICENSE, "source_revision": REALWASTE}


def held_out():
    manifests = [ROOT / "vision/benchmark400" / f for f in ("manifest.json", "angles.json", "printed-labels.json")]
    data = [r for path in manifests for r in json.loads(path.read_bytes())]
    roots = {ROOT / r["path"] for r in data}
    roots.update((RUNTIME / "waste400/audit-originals").glob("*.jpg"))
    roots.update((ROOT / "design-preview/test-photos").glob("*.jpg"))
    for r in data:
        if r["source"] == "TACO":
            for dirname in ("taco-source", "hw-taco-src"):
                f = RUNTIME / "waste400/cache" / dirname / (r["source_id"].split("-")[-1] + ".jpg")
                if f.exists():
                    roots.add(f)
                    break
    checksums = {r[k] for r in data for k in ("sha256", "source_sha256") if r.get(k)}
    def fingerprint(path):
        payload = path.read_bytes()
        return hashlib.sha256(payload).hexdigest(), hashes(payload, False)[0]
    with ThreadPoolExecutor(max_workers=6) as pool:
        pairs = list(pool.map(fingerprint, sorted(roots)))
    checksums.update(k for k, _ in pairs)
    return checksums, np.array([v for _, v in pairs], np.uint64), {r["source_id"] for r in data}


def main():
    checksums, references, held_ids = held_out()
    result = []
    rejected = Counter()
    by_category = Counter()
    candidates = list(rows())
    # Check the human-screened external annotated rows, if available, within the same deduplication pass.
    supplemental = OUTPUT / "bangladesh-candidates.json"
    extras = json.loads(supplemental.read_bytes()) if supplemental.exists() else []
    ucl_file = OUTPUT / "plastic-ucl.json"
    if ucl_file.exists():
        ucl = sorted(json.loads(ucl_file.read_bytes()), key=lambda r: hashlib.sha256(r["source_id"].encode()).digest())
        # The frozen manifest takes 24 PET views from this repeated-specimen source.
        # Its common acquisition group is also used by the Can collection.
        extras.extend([r for r in ucl if r["source_label"] == "PET"][:24])
    ordinary = []
    for row in candidates:
        num = int(re.search(r"(\d+)(?:\.jpg)?$", row["source_id"])[1])
        if num in EXCLUDE[(row["source"], row["source_label"])]:
            rejected["material, condition, repeat view, or unclear subject on review"] += 1
            continue
        row.update(subtype=material_type(row, num), boxes=[], split="train",
                   physical_group=f"{row['source']}:{row['source_label']}:capture-block-{(num-1)//10:03d}")
        ordinary.append(row)
    def key(r):
        return hashlib.sha256(("source-fit-v1/" + str(r["source_id"])).encode()).digest()
    for row in [*sorted(extras, key=key), *sorted(ordinary, key=key)]:
        payload = (ROOT / row["path"]).read_bytes()
        sha = hashlib.sha256(payload).hexdigest()
        if row.get("sha256", sha) != sha:
            raise ValueError(f"Source changed: {row['source_id']}")
        if row["source_id"] in held_ids or sha in checksums:
            rejected["source ID or exact JPEG bytes"] += 1
            continue
        v = hashes(payload, True)
        if (np.bitwise_count(references ^ v[:, None]) <= 8).any():
            rejected["perceptual distance within 8 of held or already chosen"] += 1
            continue
        checksums.add(sha)
        references = np.append(references, v[0])
        row.update(sha256=sha, group=row["physical_group"])
        result.append(row)
        by_category[row["category"]] += 1
    counts = dict(sorted(Counter(f"{r['category']} | {r['source']}" for r in result).items()))
    audit = {"fit_counts":dict(by_category), "sources":counts, "rejected":dict(rejected),
             "held_source_ids":len(held_ids), "threshold_hamming_inclusive":8}
    print(json.dumps(audit, indent=2), flush=True)
    if min(by_category.values()) < 550:
        print("Further original photographs required", flush=True)
    tmp = (HERE / "data-paper-plastic.json").with_suffix(".part")
    tmp.write_text(json.dumps(result, indent=1, ensure_ascii=False), encoding="utf8")
    tmp.replace(HERE / "data-paper-plastic.json")
    (OUTPUT / "paper-plastic-audit.json").write_text(json.dumps(audit, indent=2), encoding="utf8")


if __name__ == "__main__":
    main()
