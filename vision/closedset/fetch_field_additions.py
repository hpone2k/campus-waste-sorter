"""Restore and verify byte-exact field-can fit, calibration and control photos."""
import argparse
from concurrent.futures import ThreadPoolExecutor
from hashlib import sha256
from io import BytesIO
import json
import math
from pathlib import Path
import requests
from PIL import Image, ImageOps

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
REVISION = "3844bcd3535cd12ec0218494d1d79f1372f553cc"
ANNOTATIONS = f"https://raw.githubusercontent.com/pedropro/TACO/{REVISION}/data/"
MANIFESTS = ("data-field-cans.json", "field-jl-plastic-controls.json", "field-ground-development.json")

def fetch(url):
    response = requests.get(url, timeout=(8, 32))
    response.raise_for_status()
    return response.content

def digest(data):
    return sha256(data).hexdigest()

def restore(row, indexes, verify_only):
    path = ROOT / row["path"]
    required = row["sha256"]
    if path.exists() and digest(path.read_bytes()) == required:
        return
    if verify_only:
        raise RuntimeError(f"Missing or changed input {row['source_id']}")
    if row["source"] in indexes:
        number = int(row["source_id"].rsplit("-", 1)[-1])
        metadata = indexes[row["source"]][number]
        candidates = dict.fromkeys([metadata.get("flickr_640_url"), metadata["flickr_url"]])
        for url in filter(None, candidates):
            try:
                raw = fetch(url)
                with Image.open(BytesIO(raw)) as source:
                    aspect = metadata["width"] / metadata["height"]
                    upright = min((ImageOps.exif_transpose(source), source),
                                  key=lambda image: abs(math.log(image.width / image.height / aspect)))
                    photo = upright.convert("RGB")
                    photo.thumbnail((640, 640))
                    buffer = BytesIO()
                    photo.save(buffer, format="JPEG", quality=93)
                    value = buffer.getvalue()
                    if digest(value) == required:
                        break
            except (requests.RequestException, OSError):
                continue
        else:
            raise RuntimeError(f"Neither public TACO rendition matches {row['source_id']}")
    else:
        value = fetch(row["url"])
        if digest(value) != required:
            raise RuntimeError(f"Source hash changed for {row['source_id']}")
    path.parent.mkdir(exist_ok=True, parents=True)
    part = path.with_suffix(".restore-part")
    part.write_bytes(value)
    part.replace(path)

def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--verify-only", action="store_true", help="Check the local inputs without any network calls")
    args = parser.parse_args()
    inputs = [r for file in MANIFESTS for r in json.loads((HERE / file).read_bytes())]
    indexes = {}
    if not args.verify_only:
        for source, name in (("TACO", "annotations.json"), ("TACO community submissions", "annotations_unofficial.json")):
            doc = json.loads(fetch(ANNOTATIONS + name))
            indexes[source] = {r["id"]: r for r in doc["images"]}
    with ThreadPoolExecutor(max_workers=8) as pool:
        list(pool.map(lambda row: restore(row, indexes, args.verify_only), inputs))
    print(f"Verified {len(inputs)} field-photo inputs against their frozen SHA-256 digests.")

if __name__ == "__main__":
    main()
