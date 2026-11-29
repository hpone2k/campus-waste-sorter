"""Compare frozen evaluation photographs with local development-source records."""

import argparse
import base64
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
import gzip
import hashlib
import html
from io import BytesIO
import json
from pathlib import Path
import re
import sys
from urllib.parse import quote, urlsplit, urlunsplit
from zipfile import ZipFile

import cv2
import numpy as np
from PIL import Image, ImageOps

from build import DATA, HERE, ROOT, download

RUNTIME = DATA.parent
DEVELOPMENT = RUNTIME / "semantic-data"
sys.path.insert(0, str(ROOT / "vision"))
from train_material import split_archive


def rows(path):
    return json.loads(path.read_bytes())


def original_url(row):
    url = row["image_url"]
    if row["source"] == "Open Food Facts":
        return re.sub(r"\.\d+\.jpg$", ".jpg", url)
    parts = urlsplit(url)
    path = parts.path.rsplit("/", 1)[0].replace("/thumb/", "/")
    return urlunsplit(("https", "upload.wikimedia.org", path, "", ""))


def upstream(row):
    if row.get("source") == "RealWaste":
        return ROOT / row["path"]
    if row.get("source") == "TACO":
        name = row["source_id"].split("-")[-1] + ".jpg"
        for folder in ("taco-source", "hw-taco-src"):
            path = DATA / "cache" / folder / name
            if path.exists():
                return path
        url = row["url"]
    else:
        url = original_url(row)
    target = DATA / "audit-originals" / (hashlib.sha256(url.encode()).hexdigest() + ".jpg")
    if not target.exists():
        try:
            raw = download(url)
        except OSError:
            if row["source"] != "Wikimedia Commons":
                raise
            title = row["source_id"].split(":", 1)[1].replace(" ", "_")
            raw = download("https://commons.wikimedia.org/wiki/Special:Redirect/file/" + quote(title))
        with Image.open(BytesIO(raw)) as image:
            image.verify()
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(raw)
    return target


FLICKR_PHOTO = re.compile(r'flickr\.com/(?:photo\.gne\?id=|photos/[^/" <>]+/)(\d+)', re.I)


def commons_attribution(printed):
    cache = DATA / "commons-flickr.json"
    if cache.exists():
        return rows(cache)
    metadata = {}
    for row in printed:
        if row["source"] == "Wikimedia Commons":
            url = row["source_page"]
            page = html.unescape(download(url).decode("utf8"))
            metadata[row["source_id"]] = {"page": url, "flickr_ids": sorted(set(FLICKR_PHOTO.findall(page)))}
    cache.write_text(json.dumps(metadata, indent=2), encoding="utf8")
    return metadata


def perceptual(data, variants=False):
    with Image.open(BytesIO(data)) as image:
        # JPEG draft preserves content but may change the fingerprint, so decode at full resolution.
        gray = ImageOps.exif_transpose(image).convert("L").resize((32, 32), Image.Resampling.LANCZOS)
        pixels = np.asarray(gray, np.float32)
    views = [pixels]
    if variants:
        views = [np.rot90(view, k) for view in (pixels, np.fliplr(pixels)) for k in range(4)]
    values = []
    for view in views:
        low = cv2.dct(view)[:8, :8].ravel()
        values.append(int.from_bytes(np.packbits(low > np.median(low[1:])).tobytes(), "big"))
    return values


def query_files(item):
    cohort, row = item
    path = ROOT / row["path"]
    raw = path.read_bytes()
    assert hashlib.sha256(raw).hexdigest() == row["sha256"]
    files = [("input", path, raw)]
    missing = None
    try:
        original = upstream(row)
        raw_original = original.read_bytes()
        if row.get("source_sha256"):
            assert hashlib.sha256(raw_original).hexdigest() == row["source_sha256"]
        if raw != raw_original:
            files.append(("upstream", original, raw_original))
    except OSError as exc:
        missing = str(exc)
    result = []
    for role, location, data in files:
        result.append(dict(cohort=cohort, source=row["source"], id=row["source_id"], kind=role,
                           path=str(location.relative_to(ROOT)), sha=hashlib.sha256(data).hexdigest(),
                           md5=base64.b64encode(hashlib.md5(data).digest()).decode(),
                           phash=perceptual(data, variants=True)))
    return result, missing


def audit_uw():
    held = rows(HERE / "angles.json")
    reserved = {r["object"] for r in held}
    sources = {}
    for doc, key in [(RUNTIME / "uw-training-raw/manifest.json", "object"),
                     (RUNTIME / "uw-training-views/manifest.json", "object"),
                     (DEVELOPMENT / "uw-prefix-manifest.json", "group")]:
        records = rows(doc)
        groups = {r.get(key) or r["group"] for r in records}
        sources[str(doc.relative_to(RUNTIME))] = dict(frames=len(records), groups=sorted(groups),
                                                     overlaps=sorted(groups & reserved))
    exported = ROOT / "vision/semantic-training-manifest.json.gz"
    if exported.exists():
        with gzip.open(exported) as file:
            records = [r for r in json.load(file) if r["source"] == "UW"]
        groups = {r["group"] for r in records}
        sources[exported.name] = dict(frames=len(records), groups=sorted(groups), overlaps=sorted(groups & reserved))
    return dict(held_frames=len(held), held_groups=sorted(reserved), development=sources)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, default=DATA / "source-overlap.json")
    args = parser.parse_args()
    cohorts = {"waste400": rows(HERE / "manifest.json"), "printed": rows(HERE / "printed-labels.json")}
    source_ids = rows(DEVELOPMENT / "openimages-source-ids.json")
    crops = rows(DEVELOPMENT / "openimages-manifest.json")
    assert {r["image_id"] for r in source_ids} == {r["group"] for r in crops}
    flickr = {r["flickr_id"] for r in source_ids if r.get("flickr_id")}
    original_md5 = {r["original_md5"]: r["image_id"] for r in source_ids if r.get("original_md5")}
    commons = commons_attribution(cohorts["printed"])
    exposed_ids, id_matches = [], []
    tasks = []
    for cohort, photos in cohorts.items():
        for record in photos:
            aliases = set(commons.get(record["source_id"], {}).get("flickr_ids", []))
            for key in ("photo_page", "source_page", "url", "image_url"):
                aliases.update(FLICKR_PHOTO.findall(record.get(key) or ""))
            for photo_id in sorted(aliases):
                exposed_ids.append(photo_id)
                if photo_id in flickr:
                    id_matches.append([record["source_id"], photo_id])
            tasks.append((cohort, record))
    with ThreadPoolExecutor(max_workers=5) as pool:
        inputs = list(pool.map(query_files, tasks))
    queries = [file for files, _ in inputs for file in files]
    missing = {row["source_id"]: err for (_, row), (_, err) in zip(tasks, inputs) if err}
    md5_hits = [(q["id"], q["kind"], original_md5[q["md5"]]) for q in queries if q["md5"] in original_md5]
    references = []

    def index(raw, source, name, split, expected=None):
        digest = hashlib.sha256(raw).hexdigest()
        if expected:
            assert digest == expected
        references.append(dict(source=source, name=name, split=split, sha=digest, phash=perceptual(raw)[0]))

    for row in crops:
        index((DEVELOPMENT / row["file"]).read_bytes(), "Open Images", row["file"], row["split"], row["sha256"])
    with ZipFile(RUNTIME / "trashnet.zip") as archive:
        for split, members in split_archive(archive).items():
            for name, _ in members:
                index(archive.read(name), "TrashNet", name, split)
    report = dict(held_photos={name: len(photos) for name, photos in cohorts.items()},
                  tested_jpegs=dict(Counter(q["cohort"] for q in queries)), missing_originals=missing,
                  openimages_flickr_ids=len(flickr), held_flickr_ids=len(set(exposed_ids)),
                  flickr_matches=id_matches, openimages_original_md5=len(original_md5),
                  original_md5_matches=md5_hits, uw=audit_uw())
    reference_counts = Counter((r["source"], r["split"]) for r in references)
    report["reference_splits"] = {f"{s}/{k}": v for (s, k), v in reference_counts.items()}
    report["comparisons"] = {}
    for cohort in cohorts:
        for source in ("TrashNet", "Open Images"):
            subset = [r for r in references if r["source"] == source]
            sha = {r["sha"]: r["name"] for r in subset}
            hashes = np.array([r["phash"] for r in subset], np.uint64)
            exact, similar, nearest = [], [], []
            for q in [q for q in queries if q["cohort"] == cohort]:
                if q["sha"] in sha:
                    exact.append([q["id"], q["kind"], sha[q["sha"]]])
                variants = np.array(q["phash"], np.uint64)[:, None]
                distances = np.bitwise_count(variants ^ hashes).min(axis=0)
                def pair(i):
                    return dict(distance=int(distances[i]), query=q["id"], kind=q["kind"], path=q["path"],
                                reference=subset[i]["name"], split=subset[i]["split"])
                similar.extend(pair(i) for i in np.flatnonzero(distances <= 8))
                nearest.append(pair(distances.argmin()))
            report["comparisons"][cohort + " / " + source] = dict(sha256=exact, phash_le8=similar,
                                                               nearest=min(nearest, key=lambda r: r["distance"]))
    args.output.parent.mkdir(exist_ok=True, parents=True)
    args.output.write_text(json.dumps(report, indent=2), encoding="utf-8")
    print("Audit written to", args.output)
    print("Missing originals:", missing)
    for name, result in report["comparisons"].items():
        print(name, "exact:", len(result["sha256"]), "candidates:", len(result["phash_le8"]),
              "minimum distance:", result["nearest"]["distance"])


if __name__ == "__main__":
    main()
