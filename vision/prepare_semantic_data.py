"""Collect labeled training photographs separately from all waste benchmarks.

Only the Open Images V5 box-validation split and the UW IDs enumerated here are
used. The Open Images split name is upstream terminology; internally, image IDs
and UW physical specimens are split before fitting/calibration. The original
UW and TrashNet material licenses still apply.
"""

import csv
import json
import re
import tarfile
import zlib
from collections import defaultdict
from concurrent.futures import ThreadPoolExecutor
from hashlib import sha256
from io import BytesIO
from pathlib import Path

import requests
from PIL import Image

ROOT = Path(__file__).resolve().parent / ".runtime"
DEST = ROOT / "semantic-data"
DEST.mkdir(parents=True, exist_ok=True)
UW = "https://rgbd-dataset.cs.washington.edu/dataset/rgbd-dataset/"
UW_IDS = {
    "Can": {"food_can": (2, 3, 4, 5, 6, 7), "soda_can": (4, 5)},
    "Paper": {"food_box": (2, 3, 4, 5, 6, 7), "cereal_box": (4, 5)},
    "Plastic": {"water_bottle": (6, 7), "shampoo": (2, 3, 4, 5), "glue_stick": ()},
    "General waste": {
        t: (2, 3)
        for t in (
            "apple",
            "banana",
            "bell_pepper",
            "pear",
            "peach",
            "potato",
            "tomato",
            "lemon",
            "orange",
        )
    },
    "Other": {
        t: (2, 3)
        for t in (
            "stapler",
            "keyboard",
            "flashlight",
            "calculator",
            "coffee_mug",
            "scissors",
        )
    },
}
RESERVED = {
    "food_box_9",
    "food_box_10",
    "food_can_9",
    "food_can_10",
    "water_bottle_4",
    "water_bottle_5",
    "soda_bottle_2",
    "pear_1",
    "bell_pepper_4",
    "coffee_mug_6",
    "cell_phone_4",
}
# Objects with ambiguous glass/plastic materials are excluded from positive categories.
OI_LABELS = {
    "Tin can": ("Can", 150),
    "Plastic bag": ("Plastic", 120),
    "Envelope": ("Paper", 60),
    "Book": ("Paper", 55),
    "Newspaper": ("Paper", 60),
    "Paper towel": ("Paper", 35),
    **{
        k: ("General waste", 15)
        for k in (
            "Apple",
            "Banana",
            "Orange",
            "Pear",
            "Peach",
            "Bread",
            "Pizza",
            "Pasta",
            "Carrot",
            "Broccoli",
            "Tomato",
            "Vegetable",
            "Fruit",
            "Potato",
            "Mushroom",
            "Egg (Food)",
            "French fries",
            "Cake",
            "Sandwich",
            "Hamburger",
        )
    },
    **{
        k: ("Other", 13)
        for k in (
            "Person",
            "Human hand",
            "Computer keyboard",
            "Mobile phone",
            "Laptop",
            "Table",
            "Desk",
            "Mug",
            "Wine glass",
            "Waste container",
            "Building",
            "Flower",
            "Tree",
            "Grass",
            "Spoon",
            "Fork",
            "Scissors",
            "Footwear",
            "Chair",
            "Clothing",
            "Rock",
            "Human face",
            "Cat",
            "Dog",
        )
    },
}


def split(identifier):
    return (
        "validation"
        if int(sha256(identifier.encode()).hexdigest()[:8], 16) % 5 == 0
        else "train"
    )


def uw_object(job, *, prefix=False):
    obj, cat, part = job
    manifest = DEST / (obj + (".prefix.json" if prefix else ".json"))
    if manifest.exists():
        return json.loads(manifest.read_text())
    found = defaultdict(list)
    kwargs = {"headers": {"Range": "bytes=0-3145727"}} if prefix else {}
    with requests.get(UW + obj + ".tar", timeout=65, **kwargs) as resp:
        if resp.status_code not in (200, 206) or "html" in resp.headers.get(
            "Content-Type", ""
        ):
            return []
        # The official instances are gzip archives. For quick grouped sampling,
        # retain complete RGB records in the prefix and discard the last partial record.
        decoded = zlib.decompressobj(zlib.MAX_WBITS | 16).decompress(resp.content)
        with tarfile.open(fileobj=BytesIO(decoded), mode="r|") as arc:
            for member in arc:
                if member.offset_data + member.size > len(decoded):
                    break
                name = Path(member.name).name
                m = re.fullmatch(re.escape(obj) + r"_(\d+)_(\d+)_crop.png", name)
                if m and int(m[2]) % 5 in (0, 1):
                    found[m[1]].append(
                        (int(m[2]), name, arc.extractfile(member).read())
                    )
    rows = []
    for frames in found.values():
        frames.sort()
        for i in range(min(6, len(frames))):
            _, name, data = frames[i * len(frames) // min(6, len(frames))]
            (DEST / name).write_bytes(data)
            rows.append(
                dict(
                    file=name,
                    category=cat,
                    group=obj,
                    split=part,
                    source="UW",
                    sha256=sha256(data).hexdigest(),
                )
            )
    manifest.write_text(json.dumps(rows))
    return rows


def openimages_jobs():
    base = ROOT / "openimages"
    base.mkdir(exist_ok=True)
    for name, url in (
        ("classes.csv", "class-descriptions-boxable.csv"),
        ("boxes.csv", "validation-annotations-bbox.csv"),
    ):
        path = base / name
        if not path.exists():
            r = requests.get(
                "https://storage.googleapis.com/openimages/v5/" + url, timeout=90
            )
            r.raise_for_status()
            path.write_bytes(r.content)
    with (base / "classes.csv").open(encoding="utf8") as f:
        names = dict(csv.reader(f))
    bylabel = defaultdict(list)
    with (base / "boxes.csv").open() as f:
        for r in csv.DictReader(f):
            label = names.get(r["LabelName"])
            if label not in OI_LABELS or any(
                r[k] == "1"
                for k in ("IsGroupOf", "IsDepiction", "IsInside", "IsTruncated")
            ):
                continue
            box = [float(r[k]) for k in ("XMin", "YMin", "XMax", "YMax")]
            if (box[2] - box[0]) * (box[3] - box[1]) < 0.035:
                continue
            bylabel[label].append((r["ImageID"], box))
    jobs = []
    used = set()
    for label, (cat, n) in OI_LABELS.items():
        choices = sorted(
            bylabel[label], key=lambda r: sha256((label + r[0]).encode()).digest()
        )
        count = 0
        for identifier, box in choices:
            if identifier in used:
                continue
            jobs.append((identifier, label, cat, box))
            used.add(identifier)
            count += 1
            if count >= n:
                break
    return jobs


def openimage(job):
    identifier, label, cat, box = job
    name = "oi-" + identifier + ".jpg"
    dest = DEST / name
    if not dest.exists():
        for retry in range(2):
            try:
                resp = requests.get(
                    "https://open-images-dataset.s3.amazonaws.com/validation/"
                    + identifier
                    + ".jpg",
                    timeout=20,
                )
                if resp.status_code != 200:
                    return []
                image = Image.open(BytesIO(resp.content)).convert("RGB")
                w, h = image.size
                x1, y1, x2, y2 = box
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
                image.save(dest, quality=92)
                break
            except (requests.RequestException, OSError):
                if retry:
                    return []
    return [
        dict(
            file=name,
            category=cat,
            group=identifier,
            source="Open Images V5",
            source_label=label,
            split=split(identifier),
            box=box,
            sha256=sha256(dest.read_bytes()).hexdigest(),
        )
    ]


def collect(name, func, jobs, workers):
    def work(job):
        try:
            return func(job)
        except (requests.RequestException, OSError, tarfile.TarError, zlib.error) as ex:
            print("skip", job[0], type(ex).__name__, str(ex)[:120], flush=True)
            return []

    with ThreadPoolExecutor(workers) as pool:
        rows = [r for batch in pool.map(work, jobs) for r in batch]
    (DEST / (name + "-manifest.json")).write_text(json.dumps(rows, indent=1))
    print(name, len(rows), flush=True)


if __name__ == "__main__":
    import argparse

    parser = argparse.ArgumentParser()
    parser.add_argument(
        "--uw-prefix",
        action="store_true",
        help="Use the first 3 MiB of each official archive",
    )
    options = parser.parse_args()
    existing = {
        r["object"]
        for r in json.loads((ROOT / "uw-training-raw/manifest.json").read_text())
    }
    jobs = [
        (f"{t}_{n}", cat, "validation" if n in (3, 7) else "train")
        for cat, types in UW_IDS.items()
        for t, ids in types.items()
        for n in ids
        if f"{t}_{n}" not in existing
    ]
    assert not RESERVED.intersection(obj for obj, _, _ in jobs) and all(
        not o.endswith("_1") for o, _, _ in jobs
    )
    if options.uw_prefix:
        collect("uw-prefix", lambda j: uw_object(j, prefix=True), jobs, 10)
    else:
        with ThreadPoolExecutor(2) as both:
            a = both.submit(collect, "openimages", openimage, openimages_jobs(), 14)
            b = both.submit(collect, "uw", uw_object, jobs, 6)
            a.result()
            b.result()
