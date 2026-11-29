"""Add object-labeled field photos of paper and plastic packaging from TACO."""
from collections import Counter, defaultdict
from concurrent.futures import ThreadPoolExecutor
import io
import json
import math
import re
from pathlib import Path

from PIL import Image, ImageOps
from collect_general import CACHE, HERE, ROOT, encode, get, load, sha, variants

PAPER = {13, 14, 15, 16, 17, 18, 30, 32, 33, 34}
PLASTIC = {4, 5, 21, 24, 27, 40, 41, 43, 44, 47}
# Visible food/liquid, ambiguous material, or insufficient visible target in reviewed crops.
EXCLUDE = {624,693,703,754,787,988,1088,1153,1184,1254,1270,1450,1499}
DEST = ROOT / "vision/.runtime/closedset-data/field-packaging"


def group(image):
    batch, filename = image["file_name"].split("/")
    stem=Path(filename).stem
    suffix=re.search(r"\d+$",stem)
    return f"taco-capture:{batch}:{stem[:suffix.start()]}:{int(suffix[0]) // 3}"


def fetch(task):
    image, annotation, category_names = task
    iid = image["id"]
    path = DEST / f"{iid}.jpg"
    local = CACHE / "taco-source" / f"{iid}.jpg"
    try:
        if not path.exists():
            data = local.read_bytes() if local.is_file() else get(image.get("flickr_640_url") or image["flickr_url"])
            photo = Image.open(io.BytesIO(data))
            upright = ImageOps.exif_transpose(photo)
            expected_aspect = image["width"] / image["height"]
            def aspect_error(im):
                return abs(math.log((im.width / im.height) / expected_aspect))
            photo = min((upright, photo), key=aspect_error)
            if aspect_error(photo) > .09:
                return
            path.write_bytes(encode(photo.convert("RGB")))
        w, h = image["width"], image["height"]
        x, y, bw, bh = annotation["bbox"]
        box = [max(0, x/w), max(0, y/h), min(1, (x+bw)/w), min(1, (y+bh)/h)]
        cls = annotation["category_id"]
        return dict(source="TACO", source_id=f"taco-image-{iid}", source_label=category_names[cls],
                    category="Paper" if cls in PAPER else "Plastic", boxes=[box],
                    annotation_id=annotation["id"], path=path.relative_to(ROOT).as_posix(),
                    sha256=sha(path.read_bytes()), physical_group=group(image),
                    url=image["flickr_url"], photo_page=image["flickr_url"],
                    source_license_id=image.get("license"), source_file=image["file_name"],
                    license_reference="https://github.com/pedropro/TACO/blob/70479ad9adc3da971a8ae75ac97eb1026910eec7/data/annotations.json")
    except (OSError, ValueError) as error:
        print("Skipping source photo", iid, str(error)[:80], flush=True)


def main():
    DEST.mkdir(parents=True, exist_ok=True)
    index = load(CACHE/"taco.json")
    images = {r["id"]: r for r in index["images"]}
    names = {r["id"]: r["name"] for r in index["categories"]}
    held = []
    for path in [HERE/"val.json", HERE/"test.json", HERE/"additional-test.json", HERE/"angles-test.json",
                 ROOT/"vision/benchmark400/manifest.json", ROOT/"vision/benchmark400/printed-labels.json"]:
        held.extend(load(path))
    reserved_blocks = {group(images[int(r["source_id"].split("-")[-1])]) for r in held if r["source"]=="TACO"}
    original_fit = load(HERE/"train.json")
    fit_blocks = {group(images[int(r["source_id"].split("-")[-1])]) for r in original_fit if r["source"]=="TACO"}
    old = held + original_fit
    used = {r["source_id"] for r in old}
    old_prints = set()
    for path in {r["path"] for r in old} | {r["crop_path"] for r in old if r.get("crop_path")}:
        with Image.open(ROOT/path) as im:
            old_prints.update(variants(im))
    annotations = defaultdict(list)
    for record in index["annotations"]:
        annotations[record["image_id"]].append(record)
    tasks = []
    for iid, items in annotations.items():
        image = images[iid]
        if iid in EXCLUDE or f"taco-image-{iid}" in used or group(image) in reserved_blocks or any(x["category_id"] in {10,11,12} for x in items):
            continue
        allowed = [x for x in items if x["category_id"] in PAPER|PLASTIC and
                   x["bbox"][2]*x["bbox"][3] > .009*image["width"]*image["height"]]
        if allowed:
            tasks.append((image, max(allowed, key=lambda x:x["area"]), names))
    print("Available field photos", len(tasks), flush=True)
    splits={"fit":[], "calib":[]}
    with ThreadPoolExecutor(18) as pool:
        for r in pool.map(fetch,tasks):
            if r is None:
                continue
            with Image.open(ROOT/r["path"]) as im:
                fingerprints = variants(im)
                b=r["boxes"][0]
                pixels = tuple(round(x*s) for x,s in zip(b, (*im.size,*im.size)))
                crop_prints = variants(im.crop(pixels))
            if any((p^fp).bit_count()<=7 for p in old_prints for fp in (fingerprints[0],crop_prints[0])):
                continue
            old_prints.update(fingerprints)
            old_prints.update(crop_prints)
            unseen_block = r["physical_group"] not in fit_blocks
            split="calib" if unseen_block and int(sha(r["physical_group"].encode())[:8],16)%7==0 else "fit"
            splits[split].append(r)
    for split, rows in splits.items():
        (HERE/f"field-packaging-{split}.json").write_text(json.dumps(rows,indent=1)+"\n",encoding="utf8")
        print(split,Counter(r["category"] for r in rows),flush=True)


if __name__=="__main__":
    main()
