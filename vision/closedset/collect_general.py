"""Collect fixed-label general refuse photos from publisher annotations and previously sourced Open Images crops."""
import hashlib, io, json, math, random, time
from collections import defaultdict, Counter
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from urllib.parse import quote
import requests
from PIL import Image, ImageOps
import cv2
import numpy as np

ROOT=Path(__file__).resolve().parents[2]
HERE=ROOT/"vision/closedset"
CACHE=ROOT/"vision/.runtime/waste400/cache"
DEST=ROOT/"vision/.runtime/closedset-data/general"
DEST.mkdir(parents=True,exist_ok=True)
def load(p): return json.loads(p.read_bytes())
def sha(b): return hashlib.sha256(b).hexdigest()
def get(url):
    for i in range(3):
        try:
            r=requests.get(url,timeout=(9,28));r.raise_for_status();return r.content
        except requests.RequestException:
            if i==2:raise
            time.sleep(i+1)
def encode(photo):
    o=io.BytesIO();photo.thumbnail((640,640));photo.save(o,"JPEG",quality=93);return o.getvalue()
def variants(im):
    im=im.convert("L").resize((32,32),Image.Resampling.LANCZOS); v=np.asarray(im,dtype=np.float32)
    out=[]
    for x in (v,np.fliplr(v)):
        for k in range(4):
            d=cv2.dct(np.ascontiguousarray(np.rot90(x,k)))[:8,:8].flatten()
            out.append(int.from_bytes(np.packbits(d>np.median(d[1:])).tobytes(),"big"))
    return out
def fetch(j):
    source,key,sub,url,meta=j
    p=DEST/(key+".jpg")
    try:
        if not p.exists():
            if source=="Open Images V5":
                data=(ROOT/"vision/.runtime/semantic-data"/meta["file"]).read_bytes()
            elif source=="TACO":
                cached=CACHE/"taco-source"/(str(meta["image"]["id"])+".jpg")
                raw=cached.read_bytes() if cached.exists() else get(url)
                im=Image.open(io.BytesIO(raw)); upright=ImageOps.exif_transpose(im)
                fact=meta["image"]; w,h=fact["width"],fact["height"]
                err=lambda s:abs(math.log(s.width/s.height/(w/h)))
                im=(upright if err(upright)<=err(im) else im).convert("RGB")
                x,y,bw,bh=meta["ann"]["bbox"]; sx,sy=im.width/w,im.height/h
                coords=(max(0,int((x-.13*bw)*sx)),max(0,int((y-.13*bh)*sy)),min(im.width,math.ceil((x+1.13*bw)*sx)),min(im.height,math.ceil((y+1.13*bh)*sy)))
                cropped=im.crop(coords)
                if min(cropped.size)<24:return
                data=encode(cropped)
            else:
                data=get(url)
            Image.open(io.BytesIO(data)).verify();p.write_bytes(data)
        row=dict(category="General waste",source=source,source_id=key,physical_group=key,
                 path=p.relative_to(ROOT).as_posix(),sha256=sha(p.read_bytes()),subtype=sub,url=url)
        if source=="TACO":row.update(annotation_id=meta["ann"]["id"],annotation_bbox=meta["ann"]["bbox"],license_reference="https://github.com/pedropro/TACO",license=meta["image"]["license"])
        elif source=="Open Images V5":row.update(crop=meta["box"],license="CC BY 2.0; see original attribution",source_group=meta["group"])
        else:row["license"]="CC BY-NC-SA 4.0 (author repository)"
        return row
    except (requests.RequestException,OSError,ValueError) as e:
        print("Skipped",key,str(e)[:70],flush=True)
def run():
    locked=load(ROOT/"vision/benchmark400/manifest.json")
    used={r["source_id"] for r in locked}
    jobs=[]
    for r in load(ROOT/"vision/.runtime/semantic-data/openimages-manifest.json"):
        if r["category"]=="General waste":
            jobs.append(("Open Images V5",Path(r["file"]).stem,"food: "+r["source_label"],"https://open-images-dataset.s3.amazonaws.com/validation/"+r["group"]+".jpg",r))
    tree=load(CACHE/"realwaste-tree.json")
    for r in tree["tree"]:
        name=r["path"]
        if "/Food Organics/" in name and name.lower().endswith(".jpg"):
            key="realwaste-"+Path(name).stem.lower().replace(" ","-")
            if key not in used:jobs.append(("RealWaste",key,"discarded food","https://raw.githubusercontent.com/sam-single/realwaste/"+tree["sha"]+"/"+quote(name),{}))
    taco=load(CACHE/"taco.json");images={i["id"]:i for i in taco["images"]}; cats={x["id"]:x["name"] for x in taco["categories"]}; choices={}
    priority=["Foam cup","Foam food container","Tissues","Crisp packet","Styrofoam piece","Cigarette"]
    for a in taco["annotations"]:
        sub=cats[a["category_id"]];im=images[a["image_id"]];key="taco-image-"+str(im["id"])
        if sub not in priority or key in used or min(a["bbox"][2:])<30:continue
        rank=(priority.index(sub),-a["area"])
        if key not in choices or rank<choices[key][0]:choices[key]=(rank,("TACO",key,sub,im["flickr_url"],dict(ann=a,image=im)))
    jobs.extend(v[1] for v in choices.values())
    random.Random(8241).shuffle(jobs)
    with ThreadPoolExecutor(18) as ex: rows=[r for r in ex.map(fetch,jobs) if r]
    hashes=[h for row in locked+load(ROOT/"vision/benchmark400/printed-labels.json")+load(ROOT/"vision/benchmark400/angles.json") for h in variants(Image.open(ROOT/row["path"]))]; out=[]
    for row in sorted(rows,key=lambda r:r["source_id"]):
        hv=variants(Image.open(ROOT/row["path"]))
        if any((hv[0]^v).bit_count()<=7 for v in hashes):continue
        hashes.extend(hv);out.append(row)
    (HERE/"data-general.json").write_text(json.dumps(out,indent=1))
    print("Unique general refuse photos:",len(out),Counter(r["subtype"] for r in out),flush=True)
if __name__=="__main__":run()
