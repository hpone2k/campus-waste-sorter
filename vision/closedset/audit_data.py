"""Verify frozen JPEG/PNG bytes, source-photo aliases and specimen groups across the four partitions."""
import csv
from collections import Counter, defaultdict
from hashlib import sha256
from itertools import combinations
import json
from pathlib import Path
import re
from urllib.parse import urlparse,unquote

HERE=Path(__file__).resolve().parent
ROOT=HERE.parents[1]
BENCH=ROOT/"vision/benchmark400"
CATEGORIES=("Paper","Can","Plastic","General waste","Background")
MAIN=("train","val","test","additional-test")
PHOTO_KEYS=("url","photo_page","source_page","source_url","original_url","landing_url","original_landing_url","flickr_url")


def load(path):
    return json.loads(path.read_bytes())


def dataset(row):
    label=row["source"].casefold()
    return "open images" if "open images" in label else label


def group(row):
    return dataset(row),str(row.get("physical_group") or row.get("object") or row["source_id"]).casefold()


def photo_id(row):
    return dataset(row),str(row["source_id"]).casefold()


def urls(row):
    """An archive with different members represents different source photos."""
    out=set()
    for field in PHOTO_KEYS:
        if not row.get(field):
            continue
        address=str(row[field]).strip()
        parsed=urlparse(address)
        path=unquote(parsed.path)
        host=parsed.netloc.lower()
        if not host:
            continue
        if "flickr.com" in host or "staticflickr.com" in host:
            match=re.search(r"/photos/[^/]+/(\d{6,})(?:/|$)",path)
            if not match:match=re.search(r"(?:id=|/)(\d{6,})(?:_|$)",address)
            if match:out.add("flickr-photo:"+match[1]);continue
        if "tacodataset.org" in host:
            match=re.search(r"/(\d{6,})(?:_\d+)?\.jpe?g$",path,re.I)
            if match:out.add("flickr-photo:"+match[1]);continue
        if "open-images-dataset" in host:
            match=re.search(r"/([0-9a-f]{16})\.jpg",path,re.I)
            if match:out.add("oi-image:"+match[1].lower());continue
        if field in {"url","source_url","original_url"}:
            if row.get("archive_member"):
                out.add(host+path+"#"+row["archive_member"].casefold())
            elif dataset(row) in {"uw rgb-d","columbia coil-100","ucl drinking waste v2"}:
                out.add(host+path+"#"+str(row["source_id"]).casefold())
            elif dataset(row) in {"open food facts","wikimedia commons"}:
                if row.get("image_url"):out.add(row["image_url"])
            elif dataset(row)=="taco" or re.search(r"\.(?:jpg|jpeg|png|webp)$",path,re.I):
                out.add(host+path)
    if row.get("flickr_id") and str(row["flickr_id"]).isdigit():out.add("flickr-photo:"+str(row["flickr_id"]))
    if row.get("image_url"):out.add(str(row["image_url"]))
    return out


def checksums(row):
    return {row[k].lower() for k in ("sha256","scene_sha256","crop_sha256","source_sha256") if row.get(k)}


def keys(rows, fun):
    values = set()
    for row in rows:
        key = fun(row)
        if isinstance(key, set):
            values.update(key)
        else:
            values.add(key)
    return values


def check_files(rows):
    for row in rows:
        for name,sha in (("path","sha256"),("crop_path","crop_sha256"),("scene_path","scene_sha256")):
            if row.get(name) and row.get(sha):
                raw=(ROOT/row[name]).read_bytes()
                assert sha256(raw).hexdigest()==row[sha], f"Changed {name}: {row[name]}"
        for box in row.get("boxes",[]):
            assert len(box)==4 and 0<=box[0]<box[2]<=1 and 0<=box[1]<box[3]<=1,(row["source_id"],box)


def check_open_images(parts):
    references = (
        ROOT / "vision/.runtime/fourclass-data/cache/oid-train-attribution.csv",
        ROOT / "vision/.runtime/openimages/attribution.csv",
    )
    if not all(path.is_file() for path in references):
        return {"available": False}
    by_split = {
        name: {r["source_id"] for r in rows if dataset(r) == "open images"}
        for name,rows in parts.items()
    }
    expected = set.union(*by_split.values())
    attribution = {}
    for path in references:
        with path.open(encoding="utf8", errors="replace", newline="") as stream:
            for r in csv.DictReader(stream):
                if r["ImageID"] in expected:
                    attribution[r["ImageID"]] = (
                        r["OriginalLandingURL"].lower().rstrip("/"),
                        r["OriginalMD5"], r["AuthorProfileURL"].lower().rstrip("/"),
                    )
    assert set(attribution) == expected
    shared_authors = {}
    for first, second in combinations(MAIN, 2):
        for idx in range(3):
            a = {attribution[k][idx] for k in by_split[first]}
            b = {attribution[k][idx] for k in by_split[second]}
            overlap = (a & b) - {""}
            if idx < 2:
                assert not overlap, (first,second,"Open Images original photo",overlap)
            elif overlap:
                shared_authors[first+" / "+second] = len(overlap)
    return {"available": True, "source_photos": len(expected), "shared_author_profiles": shared_authors}


def audit():
    parts={name:load(HERE/(name+".json")) for name in MAIN}
    tables={name:{c:sum(r["category"]==c for r in rows) for c in CATEGORIES} for name,rows in parts.items()}
    issues=[]
    for name,rows in parts.items():
        check_files(rows)
        for fun in (photo_id,lambda r:r["sha256"]):
            if len(keys(rows,fun))!=len(rows):issues.append((name,"within-partition repeat",str(fun)))
    vetted = load(HERE/"additional-vetted-test.json")
    check_files(vetted)
    original_extra = parts["additional-test"]
    removed = [r for r in original_extra if photo_id(r) not in keys(vetted, photo_id)]
    assert len(vetted) == len(original_extra) - 2
    assert {r["source_id"] for r in removed} == {"taco-image-780", "taco-image-1149"}
    assert all(r["category"] == "Background" for r in removed)
    assert keys(vetted, checksums).issubset(keys(original_extra, checksums))
    for a,b in combinations(MAIN,2):
        for label,fun in (("source IDs",photo_id),("image SHA-256s",checksums),("groups",group),("original-photo URLs",urls)):
            overlap=keys(parts[a],fun)&keys(parts[b],fun)
            if overlap:issues.append((a,b,label,len(overlap),sorted(overlap)[:6]))
    reserve=load(BENCH/"manifest.json")+load(BENCH/"printed-labels.json")+load(HERE/"angles-test.json")
    for name in ("train","val"):
        for label,fun in (("source IDs",photo_id),("image SHA-256s",checksums),("original-photo URLs",urls)):
            overlap=keys(parts[name],fun)&keys(reserve,fun)
            if overlap:issues.append((name,"historical reserve",label,len(overlap),sorted(overlap)[:6]))
    angle=load(HERE/"angles-test.json")
    uw=lambda rows:{str(r.get("object") or r.get("physical_group")) for r in rows if dataset(r)=="uw rgb-d"}
    uw_groups={k:uw(v) for k,v in parts.items()};uw_groups["angles"]=uw(angle)
    previous=ROOT/"vision/.runtime/food-view-evaluation"
    past={re.match(r"(.+?_\d+)_\d+_\d+_crop",f.stem)[1] for f in previous.glob("*_crop.png") if re.match(r"(.+?_\d+)_\d+_\d+_crop",f.stem)}
    for name in ("train","val"):
        overlap=uw_groups[name]&(uw_groups["angles"]|past)
        if overlap:issues.append((name,"held-out UW physical specimens",sorted(overlap)))
    summary = {
        "counts":tables,
        "sha256":{k:sha256((HERE/(k+".json")).read_bytes()).hexdigest() for k in MAIN},
        "sources":{k:Counter(r["source"] for r in v) for k,v in parts.items()},
        "vetted_supplement":Counter(r["category"] for r in vetted),
        "boxed":{k:Counter(r["category"] for r in v if r.get("boxes")) for k,v in parts.items()},
        "uw_groups":{k:sorted(s) for k,s in uw_groups.items()},
        "held_general":Counter(r.get("subtype",r.get("source_label","")) for r in parts["test"] if r["category"]=="General waste"),
        "retained_previous_400":len(keys(parts["test"],photo_id)&keys(load(BENCH/"manifest.json"),photo_id)),
        "issues":issues
    }
    summary["original_open_images_attribution"] = check_open_images(parts)
    print(json.dumps(summary,indent=2,ensure_ascii=True))
    if issues:raise SystemExit(1)

if __name__=="__main__":
    audit()
