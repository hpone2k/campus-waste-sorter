"""Acquire original Open Images training photos carrying the human Tin can box label."""
import argparse
from collections import defaultdict
from concurrent.futures import ThreadPoolExecutor
import csv
import hashlib
import io
import json
import math
from pathlib import Path
import shutil
import time
from urllib.request import Request, urlopen

from PIL import Image, ImageDraw

ROOT = Path(__file__).resolve().parents[2]
CACHE = ROOT / "vision/.runtime/fourclass-data/cache"
DATA = ROOT / "vision/.runtime/closedset-data/can"
REGISTRY = ROOT / "vision/.runtime/closedset-data/can-source-index.json"
ANNOTATIONS = "https://storage.googleapis.com/openimages/v6/oidv6-train-annotations-bbox.csv"
ATTRIBUTION = "https://storage.googleapis.com/openimages/2018_04/train/train-images-boxable-with-rotation.csv"
AWS = "https://open-images-dataset.s3.amazonaws.com/train/"
MID = "/m/02jnhm"


def digest(data):
    return hashlib.sha256(data).hexdigest()


def download(url, destination):
    destination.parent.mkdir(parents=True, exist_ok=True)
    temp = destination.with_suffix(".part")
    request = Request(url, headers={"User-Agent": "CampusWasteResearch/1.0"})
    with urlopen(request, timeout=40) as response, temp.open("wb") as output:
        shutil.copyfileobj(response, output, 1024 * 1024)
    temp.replace(destination)


def open_index():
    boxes = CACHE / "oidv6-train-annotations-bbox.csv"
    attrib = CACHE / "oid-train-attribution.csv"
    for p, url in [(boxes, ANNOTATIONS), (attrib, ATTRIBUTION)]:
        if not p.is_file():
            download(url, p)
    by_image = defaultdict(list)
    with boxes.open(encoding="utf8") as f:
        fields = next(csv.reader([f.readline()]))
        selection = (line for line in f if ",/m/02jnhm," in line)
        for r in csv.DictReader(selection, fieldnames=fields):
            if r["Confidence"] != "1" or r["Source"] not in ("xclick", "activemil"):
                continue
            if any(r[k] == "1" for k in ("IsDepiction", "IsGroupOf", "IsInside")):
                continue
            box = [float(r[k]) for k in ("XMin", "YMin", "XMax", "YMax")]
            if min(box[2] - box[0], box[3] - box[1]) < .038:
                continue
            by_image[r["ImageID"]].append(box)
    records = []
    with attrib.open(encoding="utf8", errors="replace", newline="") as f:
        for r in csv.DictReader(f):
            key = r["ImageID"]
            if key not in by_image or r["Rotation"] not in ("0", "0.0", "") or not r["License"]:
                continue
            records.append({
                "source_id": key, "source": "Open Images V6 train", "source_label": "Tin can",
                "source_mid": MID, "category": "Can", "subtype": "metal tin or beverage can",
                "physical_group": "openimages-author:" + (r["AuthorProfileURL"] or r["Author"] or key),
                "source_page": r["OriginalLandingURL"], "creator": r["Author"],
                "source_url": r["OriginalURL"], "url": AWS + key + ".jpg",
                "license": r["License"], "title": r["Title"], "boxes": by_image[key],
            })
    return sorted(records, key=lambda r: digest(r["source_id"].encode()))


def box_area(b):
    return (b[2] - b[0]) * (b[3] - b[1])


def crop_object(image, box, padding=.18):
    w, h = image.size
    x1,y1,x2,y2 = box
    px,py = (x2-x1)*padding, (y2-y1)*padding
    rect = [max(0, math.floor((x1-px)*w)), max(0, math.floor((y1-py)*h)),
            min(w, math.ceil((x2+px)*w)), min(h, math.ceil((y2+py)*h))]
    return image.crop(rect), rect


def acquire(row):
    path = DATA / "openimages" / (row["source_id"] + ".jpg")
    try:
        if not path.exists():
            for attempt in range(3):
                try:
                    download(row["url"], path)
                    break
                except OSError:
                    if attempt == 2:
                        raise
                    time.sleep(attempt + 1)
        raw = path.read_bytes()
        with Image.open(io.BytesIO(raw)) as photo:
            if photo.getexif().get(274,1) not in (None,1):
                return None
            photo.load()
            size = photo.size
        return {**row, "path": path.relative_to(ROOT).as_posix(), "sha256": digest(raw), "size": list(size)}
    except (OSError, ValueError) as exc:
        print("Excluded", row["source_id"],str(exc)[:80],flush=True)
        return None


def review_sheets(records):
    directory = DATA / "review"
    directory.mkdir(parents=True, exist_ok=True)
    for start in range(0,len(records),64):
        group = records[start:start+64]
        sheet = Image.new("RGB",(1024,((len(group)+7)//8)*108),"#e3e5e6")
        draw = ImageDraw.Draw(sheet)
        for index,row in enumerate(group):
            with Image.open(ROOT/row["path"]) as im:
                im, _ = crop_object(im,max(row["boxes"],key=box_area),.12)
                im.thumbnail((124,89))
                left, top = (index%8)*128,(index//8)*108
                sheet.paste(im,(left+(128-im.width)//2,top+(90-im.height)//2))
                draw.text((left+5,top+91),str(start+index+1),fill="black")
        sheet.save(directory / f"openimages-{start//64+1:02}.jpg",quality=90)


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--limit",type=int,default=1100)
    parser.add_argument("--workers",type=int,default=18)
    args=parser.parse_args()
    rows=open_index()
    print("Human-labeled eligible sources",len(rows),flush=True)
    records=[]
    with ThreadPoolExecutor(args.workers) as pool:
        for i,r in enumerate(pool.map(acquire,rows[:args.limit]),1):
            if r is not None:
                records.append(r)
            if i%100==0:
                print("Downloaded",i,flush=True)
    REGISTRY.write_text(json.dumps(records,ensure_ascii=False),encoding="utf8")
    review_sheets(records)
    print("Review index",len(records),REGISTRY,flush=True)


if __name__=="__main__":
    main()
