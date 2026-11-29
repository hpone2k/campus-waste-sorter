"""Collect policy-reviewed YOLO boxes from the Bangladesh field-photo archive."""

from collections import defaultdict
from hashlib import sha256
from io import BytesIO
import json
from pathlib import Path
import re
from zipfile import ZipFile

from PIL import Image, ImageDraw
import requests

from fetch_realwaste_materials import OUTPUT, ROOT
from material_review import ids


SOURCE = "Bangladesh recyclable waste, Zenodo 22043339"
URL = "https://zenodo.org/api/records/22043339/files/bangladesh_recyclable_waste_dataset.zip/content"
HASH = "889d8d8fcae34a78777b24ed5ae15cce3e10a0aa122daa5839b6cfe9c532b43e"
BASE = "bangladesh_recyclable_waste_dataset/data_canonical_75-15-10/"
NAMES = ("Paper", "Plastic Bottle", "Plastic bag", "Plastic waste")
FORMS = ("paper sheet, paperboard or packaging", "plastic bottle", "plastic bag or film", "other plastic packaging")


def capture_name(member):
    # Roboflow suffix and file-system copies identify exports, not new camera photos.
    stem = member.rsplit("/", 1)[-1].split(".rf.")[0].lower()
    stem = re.sub(r"[-_](?:jpeg|jpg|png)$", "", stem)
    return re.sub(r"[-_ ]?copy(?:[-_ ]?\d+)?$", "", stem)


def group(key):
    compact = key.replace("_", "").replace("-", "")
    m = re.search(r"(20\d{6})(\d{2})(\d{2})(\d{2})", compact)
    if m:
        return f"field:time:{m[1]}:{m[2]}:{int(m[3])//15}"
    m = re.search(r"(20\d{6})wa(\d+)", compact)
    if m:
        return f"field:whatsapp:{m[1]}:{int(m[2])//12}"
    m = re.search(r"([a-z]+)(\d+)$", compact)
    return f"field:sequence:{m[1]}:{int(m[2])//16}" if m else "field:" + key


def source_boxes(raw):
    boxes = []
    for line in raw.decode().splitlines():
        if not line.strip():
            continue
        cat, *points = map(float, line.split())
        if len(points) == 4:
            x, y, w, h = points
            rect = (x-w/2, y-h/2, x+w/2, y+h/2)
        elif len(points) >= 6 and len(points) % 2 == 0:
            xs, ys = points[::2], points[1::2]
            rect = (min(xs), min(ys), max(xs), max(ys))
        else:
            raise ValueError("Label is neither a YOLO box nor a polygon")
        box = [max(0, rect[0]), max(0, rect[1]), min(1, rect[2]), min(1, rect[3])]
        if box[2] <= box[0] or box[3] <= box[1]:
            raise ValueError("Invalid source box")
        boxes.append((int(cat), [round(v, 7) for v in box]))
    return boxes


def collect():
    archive = OUTPUT / "bangladesh.zip"
    if not archive.exists():
        with requests.get(URL, timeout=180, stream=True) as r:
            r.raise_for_status()
            with archive.open("wb") as f:
                for part in r.iter_content(1024*1024):
                    f.write(part)
    if sha256(archive.read_bytes()).hexdigest() != HASH:
        raise ValueError("Archive checksum differs from the author's SHA-256")
    review = OUTPUT / "review"
    review.mkdir(exist_ok=True, parents=True)
    output = OUTPUT / "bangladesh"
    output.mkdir(exist_ok=True)
    with ZipFile(archive) as z:
        yaml = z.read(BASE + "data.yaml").decode().split("nc:")[0]
        assert [r[2:].strip() for r in yaml.splitlines() if r.startswith("- ")] == list(NAMES)
        candidates = defaultdict(list)
        seen = set()
        for member in sorted(z.namelist()):
            if not member.startswith(BASE + "train/labels/") or not member.endswith(".txt"):
                continue
            sid = capture_name(member)
            if sid in seen:
                continue
            boxes = source_boxes(z.read(member))
            if not boxes or len(boxes) > 6:
                continue
            categories = {"Paper" if idx == 0 else "Plastic" for idx, _ in boxes}
            if len(categories) != 1:
                continue
            areas = [(box[2]-box[0])*(box[3]-box[1]) for _, box in boxes]
            if max(areas) < .055 or max(areas) > .94:
                continue
            seen.add(sid)
            k = boxes[areas.index(max(areas))][0]
            image_member = member.replace("/labels/", "/images/")[:-4] + ".jpg"
            candidates[k].append((sid, member, image_member, boxes))
        for label in candidates:
            candidates[label].sort(key=lambda r: sha256(("field-screen-" + r[0]).encode()).digest())
        results = []
        for target in ("Paper", "Plastic"):
            if target == "Paper":
                chosen = candidates[0][:326]
            else:
                chosen = candidates[1][:120] + candidates[2][:100] + candidates[3][:90]
            index = 0
            for start in range(0, len(chosen), 84):
                sheet = Image.new("RGB", (12*101, 7*110), "#252525")
                draw = ImageDraw.Draw(sheet)
                for i, (sid, member, image_member, boxes) in enumerate(chosen[start:start+84]):
                    index += 1
                    raw = z.read(image_member)
                    photo = Image.open(BytesIO(raw)).convert("RGB")
                    w, h = photo.size
                    coords = [bb for _, bb in boxes]
                    main = max(boxes, key=lambda r:(r[1][2]-r[1][0])*(r[1][3]-r[1][1]))
                    x1,y1,x2,y2 = main[1]
                    crop = photo.crop((int(x1*w),int(y1*h),max(1,round(x2*w)),max(1,round(y2*h))))
                    crop.thumbnail((99,90))
                    left, top = i % 12 * 101, i // 12 * 110
                    sheet.paste(crop, (left + (101-crop.width)//2, top))
                    draw.text((left+30,top+91), str(index), fill="white")
                    path = output / (sha256(sid.encode()).hexdigest()[:18] + ".jpg")
                    if not path.exists():
                        path.write_bytes(raw)
                    results.append(dict(category=target, source=SOURCE, source_id=sid, physical_group=group(sid),
                        path=path.relative_to(ROOT).as_posix(), sha256=sha256(raw).hexdigest(), boxes=coords,
                        source_box_classes=[NAMES[k] for k, _ in boxes], subtype=FORMS[main[0]], source_label=NAMES[main[0]],
                        source_page="https://doi.org/10.5281/zenodo.22043339", url=URL, source_archive_sha256=HASH,
                        archive_member=image_member, annotation_member=member, split="train", source_split="canonical/train",
                        license="CC BY 4.0", creator="Shazzad Hossain Mazumder",
                        license_url="https://creativecommons.org/licenses/by/4.0/", review_number=index))
                sheet.save(review/f"field-{target}-{start//84}.jpg",quality=87)
    (OUTPUT/"bangladesh-for-review.json").write_text(json.dumps(results,indent=1),encoding="utf8")
    decisions = Path(__file__).with_name("field_accepted.json")
    if decisions.exists():
        keep = {k: ids(v) for k,v in json.loads(decisions.read_bytes()).items()}
        accepted = [r for r in results if r["review_number"] in keep[r["category"]]]
        (OUTPUT/"bangladesh-candidates.json").write_text(json.dumps(accepted,indent=1),encoding="utf8")
        print("Reviewed source photos", len(accepted))


if __name__ == "__main__":
    collect()
