"""Restore the exact public upstream files referenced by this project's training manifest."""

import argparse
import gzip
import json
import tarfile
from collections import defaultdict
from concurrent.futures import ThreadPoolExecutor
from hashlib import file_digest, sha256
from io import BytesIO
from pathlib import Path

import requests
from PIL import Image

ROOT = Path(__file__).resolve().parent
RUNTIME = ROOT / ".runtime"
SOURCE = RUNTIME / "siglip2"
DATA = RUNTIME / "semantic-data"
REVISION = "75de2d55ec2d0b4efc50b3e9ad70dba96a7b2fa2"
SOURCE_SHA = "612923381c76ec5a9bed335d1c48827e3f2e506ac31b044b63b2031fadee6a0b"
TRASH_SHA = "0bf472790f8b20e5c950d5b5012a9d38af0d3392efd65f8ce171334fc16b07c2"


def digest(path):
    with path.open("rb") as f:
        return file_digest(f, "sha256").hexdigest()


def fetch(url, path, checksum=None):
    if path.exists() and (checksum is None or digest(path) == checksum):
        return
    tmp = path.with_suffix(path.suffix + ".partial")
    with requests.get(url, stream=True, timeout=90) as resp, tmp.open("wb") as out:
        resp.raise_for_status()
        for chunk in resp.iter_content(1024 * 1024):
            out.write(chunk)
    if checksum and digest(tmp) != checksum:
        raise ValueError(f"Upstream checksum mismatch: {url}")
    tmp.replace(path)


def restore_model():
    SOURCE.mkdir(parents=True, exist_ok=True)
    base = f"https://huggingface.co/google/siglip2-base-patch16-224/resolve/{REVISION}/"
    for name in (
        "config.json",
        "tokenizer.json",
        "tokenizer_config.json",
        "special_tokens_map.json",
        "tokenizer.model",
        "preprocessor_config.json",
        "model.safetensors",
    ):
        fetch(
            base + name,
            SOURCE / name,
            SOURCE_SHA if name == "model.safetensors" else None,
        )


def restore_uw(job):
    obj, rows = job
    missing = {row["file"]: row for row in rows if not (DATA / row["file"]).exists()}
    if not missing:
        return
    url = "https://rgbd-dataset.cs.washington.edu/dataset/rgbd-dataset/" + obj + ".tar"
    with requests.get(url, timeout=100) as r:
        r.raise_for_status()
        with tarfile.open(fileobj=BytesIO(r.content), mode="r:gz") as archive:
            for member in archive:
                name = Path(member.name).name
                if name in missing:
                    data = archive.extractfile(member).read()
                    if sha256(data).hexdigest() != missing[name]["sha256"]:
                        raise ValueError(name)
                    (DATA / name).write_bytes(data)
                    del missing[name]
                    if not missing:
                        break
    if missing:
        raise FileNotFoundError(f"Missing UW records in {obj}: {sorted(missing)}")


def restore_openimage(row):
    path = DATA / row["file"]
    if path.exists() and digest(path) == row["sha256"]:
        return
    with requests.get(
        "https://open-images-dataset.s3.amazonaws.com/validation/"
        + row["image_id"]
        + ".jpg",
        timeout=40,
    ) as resp:
        resp.raise_for_status()
        image = Image.open(BytesIO(resp.content)).convert("RGB")
    w, h = image.size
    x1, y1, x2, y2 = row["crop_box"]
    mx = (x2 - x1) * 0.11
    my = (y2 - y1) * 0.11
    image = image.crop(
        (
            max(0, int((x1 - mx) * w)),
            max(0, int((y1 - my) * h)),
            min(w, round((x2 + mx) * w)),
            min(h, round((y2 + my) * h)),
        )
    )
    image.thumbnail((512, 512))
    image.save(path, quality=92)
    if digest(path) != row["sha256"]:
        raise ValueError(
            "Open Images crop checksum mismatch. Use Pillow 12.3.0. " + path.name
        )


def restore_data():
    DATA.mkdir(parents=True, exist_ok=True)
    with gzip.open(
        ROOT / "semantic-training-manifest.json.gz", "rt", encoding="utf8"
    ) as f:
        rows = json.load(f)
    fetch(
        "https://raw.githubusercontent.com/garythung/trashnet/6fa2b878c6c1b4304b91109070ce0edf9279bb31/data/dataset-resized.zip",
        RUNTIME / "trashnet.zip",
        TRASH_SHA,
    )
    uw = defaultdict(list)
    for row in rows:
        if row["source"] == "UW":
            uw[row["group"]].append(row)
    with ThreadPoolExecutor(6) as pool:
        list(pool.map(restore_uw, uw.items()))
        list(
            pool.map(
                restore_openimage, [r for r in rows if r["source"] == "Open Images V5"]
            )
        )
    for row in rows:
        if row["source"] != "TrashNet":
            if digest(DATA / row["file"]) != row["sha256"]:
                raise ValueError(row["file"])
            row["folder"] = str(DATA)
    (DATA / "restored-manifest.json").write_text(json.dumps(rows))
    print(f"Restored and verified {len(rows)} photograph records.")


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("stage", choices=("model", "data"))
    args = parser.parse_args()
    if args.stage == "model":
        restore_model()
    else:
        restore_data()
