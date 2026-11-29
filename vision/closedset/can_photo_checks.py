"""Read exact and perceptual signatures for held-out/canonical photographs."""
from hashlib import sha256
import io
import json
from pathlib import Path
import zipfile

import cv2
import numpy as np
from PIL import Image, ImageOps

ROOT = Path(__file__).resolve().parents[2]
BENCHMARK = ROOT / "vision/benchmark400"
CACHED = ROOT / "vision/.runtime/fourclass-data/cache/can-excluded-photo-signatures.json"


def signature(image):
    frame = ImageOps.exif_transpose(image).convert("L").resize((32,32), Image.Resampling.LANCZOS)
    values = cv2.dct(np.asarray(frame,dtype=np.float32))[:8,:8].ravel()
    bits = values > np.median(values[1:])
    return int.from_bytes(np.packbits(bits).tobytes(),"big")


def exclusions():
    names = ("manifest.json", "angles.json", "printed-labels.json")
    demo = ROOT / "design-preview/vision-sample.jpg"
    source_key = sha256(
        b"can-exclusions-v2\n" + b"".join((BENCHMARK/n).read_bytes() for n in names)
        + demo.read_bytes()
    ).hexdigest()
    if CACHED.exists():
        content=json.loads(CACHED.read_text(encoding="utf8"))
        if content.get("source_key") == source_key:
            return set(content["sha"]),{int(k,16) for k in content["phash"]},set(content["pages"])
    raw_hashes, photo_hashes, pages = set(), set(), set()
    def add(raw):
        raw_hashes.add(sha256(raw).hexdigest())
        try:
            with Image.open(io.BytesIO(raw)) as img:
                photo_hashes.add(signature(img))
        except OSError:
            return
    for name in names:
        records=json.loads((BENCHMARK/name).read_bytes())
        for record in records:
            raw_hashes.add(record["sha256"])
            if record.get("source_sha256"):
                raw_hashes.add(record["source_sha256"])
            for key in ("source_page","photo_page","url","image_url"):
                if record.get(key):
                    pages.add(record[key].rstrip("/").lower())
            path=ROOT/record["path"]
            if path.is_file():
                add(path.read_bytes())
            if record["source"]=="TACO":
                sid=record["source_id"].split("-")[-1]
                original=ROOT/"vision/.runtime/waste400/cache/taco-source"/(sid+".jpg")
                if original.exists():
                    add(original.read_bytes())
    for path in [demo, *(ROOT/"design-preview/test-photos").glob("*")]:
        if path.suffix.lower() in [".jpg",".jpeg",".png",".webp"]:
            add(path.read_bytes())
    trash=ROOT/"vision/.runtime/trashnet.zip"
    if trash.exists():
        with zipfile.ZipFile(trash) as archive:
            for item in archive.namelist():
                if item.lower().endswith(".jpg") and not item.split("/")[-1].startswith("._"):
                    add(archive.read(item))
    CACHED.parent.mkdir(exist_ok=True,parents=True)
    CACHED.write_text(json.dumps({"source_key":source_key,"sha":sorted(raw_hashes),"phash":[f"{h:016x}" for h in sorted(photo_hashes)],"pages":sorted(pages)}),encoding="utf8")
    return raw_hashes,photo_hashes,pages


def close_match(signature, others):
    return any((signature ^ existing).bit_count() <= 5 for existing in others)
