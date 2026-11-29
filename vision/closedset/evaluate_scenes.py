"""Measure localization of the fixed 106 TACO targets in their original scenes."""

import argparse
from collections import defaultdict
import csv
from hashlib import sha256
from io import BytesIO
import json
from pathlib import Path
import time

from PIL import Image, ImageOps
import requests

if __package__:
    from .evaluate import evaluation_labels
else:
    from evaluate import evaluation_labels

HERE = Path(__file__).resolve().parent
VISION = HERE.parent
BENCH = VISION / "benchmark400"
CACHE = VISION / ".runtime/waste400/cache"
INDEX = "https://raw.githubusercontent.com/pedropro/TACO/70479ad9adc3da971a8ae75ac97eb1026910eec7/data/annotations.json"
INDEX_SHA = "812c2e3f0d336b437f276597715de2abb08bb8a641599c45f593d233ec66457b"


def download(url):
    r = requests.get(url, timeout=60)
    r.raise_for_status()
    return r.content


def scenes():
    data = json.loads((BENCH/"manifest.json").read_bytes())
    selected = [r for r in data if r["source"] == "TACO"]
    assert len(selected) == len({r["source_id"] for r in selected}) == 106
    idx = CACHE/"taco.json"
    annotations = idx.read_bytes() if idx.exists() else download(INDEX)
    if sha256(annotations).hexdigest()!=INDEX_SHA:
        raise ValueError("Unexpected TACO annotation revision")
    records = json.loads(annotations)
    ann = {a["id"]:a for a in records["annotations"]}
    sources = {i["id"]:i for i in records["images"]}
    labels = {c["id"]:c["name"] for c in records["categories"]}
    for r in selected:
        a = ann[r["annotation_id"]]
        target = sources[a["image_id"]]
        assert labels[a["category_id"]] == r["source_label"]
        name = f"{a['image_id']}.jpg"
        path = next((CACHE/folder/name for folder in ("taco-source","hw-taco-src") if (CACHE/folder/name).exists()), None)
        raw = path.read_bytes() if path else download(r["url"])
        if sha256(raw).hexdigest()!=r["source_sha256"]:
            raise ValueError(f"Changed original {r['source_id']}")
        with Image.open(BytesIO(raw)) as original:
            img=(ImageOps.exif_transpose(original) if r["exif_transpose"] else original).convert("RGB")
        sw, sh = target["width"], target["height"]
        if (img.width,img.height)!=(sw,sh):
            raise ValueError(f"Scene and COCO annotation geometry differ for {r['source_id']}")
        img.thumbnail((640,640),Image.Resampling.LANCZOS)
        with BytesIO() as out:
            img.save(out,format="JPEG",quality=90)
            body=out.getvalue()
        x,y,w,h=a["bbox"]
        fraction=w*h/(sw*sh)
        px=fraction*img.width*img.height
        size="small" if px<32**2 else ("medium" if px<96**2 else "large")
        fraction_band="<1%" if fraction<.01 else ("1%-<5%" if fraction<.05 else ("5%-<20%" if fraction<.20 else ">=20%"))
        box=[x/sw,y/sh,(x+w)/sw,(y+h)/sh]
        yield body, dict(source_id=r["source_id"], annotation_id=r["annotation_id"], source_label=r["source_label"],
                         category="General waste" if r["source_label"]=="Tissues" else r["category"],
                         original_sha256=r["source_sha256"], input_sha256=sha256(body).hexdigest(),
                         width=img.width,height=img.height,area_fraction=fraction,area_px=px,
                         size=size,frame_fraction=fraction_band,target_box=box)


def overlap(a,b):
    intersection=max(0,min(a[2],b[2])-max(a[0],b[0]))*max(0,min(a[3],b[3])-max(a[1],b[1]))
    union=(a[2]-a[0])*(a[3]-a[1])+(b[2]-b[0])*(b[3]-b[1])-intersection
    return intersection/union if union>0 else 0


def tally(rows,key=None):
    grouped=defaultdict(list)
    for r in rows:
        grouped[r[key] if key else "all"].append(r)
    return {key:dict(localized=sum(x["localized"] for x in group),total=len(group)) for key,group in sorted(grouped.items())}


def fallback_summary(rows):
    reasons={"fallback","ambiguous","uncertain","below_threshold"}
    objects=scenes_with_fallback=hits=explicit=0
    for row in rows:
        predicted=json.loads(row["predictions"])
        fallback=[p for p in predicted if p.get("fallback") or p.get("routing_reason") in reasons]
        objects+=len(fallback)
        scenes_with_fallback+=bool(fallback)
        truth=json.loads(row["target_box"])
        matching=[p for p in predicted if p["category"]==row["category"] and overlap(truth,p["box"])>=.5]
        hits+=any(p in fallback for p in matching)
        explicit+=any(p not in fallback for p in matching)
    return dict(objects=objects,scenes=scenes_with_fallback,localized_via_fallback=hits,
                localized_via_classification=explicit)


def evaluate(endpoint,output,threshold):
    headers={"Content-Type":"application/octet-stream","X-Min-Confidence":str(threshold)}
    rows=[]
    version=None
    with requests.Session() as session:
        session.trust_env=False
        for body,r in scenes():
            deadline=time.monotonic()+8*60
            attempt=0
            while True:
                resp=session.post(endpoint,headers=headers,data=body,timeout=90)
                if resp.status_code!=429:
                    break
                if time.monotonic()>=deadline:
                    raise TimeoutError(f"Staging queue busy for eight minutes on {r['source_id']}")
                time.sleep(min(5,.4 + attempt*.55))
                attempt+=1
            resp.raise_for_status()
            data=resp.json()
            classes=evaluation_labels(data["category_confidence"],threshold)
            if r["category"]=="Can" and "Metal" in classes:
                r["category"]="Metal"
            if version is not None and version!=data["model"]:
                raise ValueError("Model version changed during the run")
            version=data["model"]
            predictions=data["detections"]
            for item in predictions:
                b=item["box"]
                assert item["category"] in classes and len(b)==4 and 0<=b[0]<b[2]<=1 and 0<=b[1]<b[3]<=1
            same=[item for item in predictions if item["category"]==r["category"]]
            best=max(same,key=lambda q:overlap(r["target_box"],q["box"]),default={})
            iou=overlap(r["target_box"],best["box"]) if best else 0
            rows.append({**r,"target_box":json.dumps(r["target_box"]),"model":version,
                         "status":data["status"],"detected_count":len(predictions),"predictions":json.dumps(predictions),
                         "best_same_class_box":json.dumps(best.get("box")),"matching_route_reason":best.get("routing_reason",""),
                         "best_same_class_iou":iou,"localized":int(iou>=.5)})
            if len(rows)%20==0:
                print(f"Scored {len(rows)}/106 full scenes",flush=True)
    summary={"model":version,"threshold":threshold,"overall":tally(rows)["all"],"by_category":tally(rows,"category"),
             "by_size":tally(rows,"size"),"by_frame_fraction":tally(rows,"frame_fraction"),
             "fallback":fallback_summary(rows),
             "size_definition":"Ground-truth box area after resizing the full scene to fit 640x640. Small <1024 pixels², medium 1024–<9216, large >=9216.",
             "criterion":"Any matching routed category with a returned box at IoU >=0.50, including default-to-General-waste routes at their emitted coordinates."}
    output.parent.mkdir(parents=True,exist_ok=True)
    with output.open("w",newline="",encoding="utf8") as f:
        writer=csv.DictWriter(f,rows[0]);writer.writeheader();writer.writerows(rows)
    output.with_suffix(".json").write_text(json.dumps(summary,indent=2,ensure_ascii=False),encoding="utf8")
    print(json.dumps(summary,indent=2,ensure_ascii=True))


if __name__ == "__main__":
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("--endpoint",required=True)
    p.add_argument("--output",type=Path,default=HERE/"results/scenes.csv")
    p.add_argument("--confidence",type=float,default=.38)
    a=p.parse_args()
    evaluate(a.endpoint,a.output,a.confidence)
