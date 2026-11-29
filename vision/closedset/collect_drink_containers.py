"""Extract conservative, source-grouped can and plastic photos from the UCL v2 release."""
import hashlib
import io
import json
from pathlib import Path
import re
import zipfile
from PIL import Image
from can_photo_checks import ROOT, signature, close_match, exclusions
from collect_can_sources import CACHE, download

UCL_URL="https://www.kaggle.com/api/v1/datasets/download/arkadiyhacks/drinking-waste-classification?datasetVersionNumber=2"
UCL_PAGE="https://www.kaggle.com/datasets/arkadiyhacks/drinking-waste-classification/versions/2"
DEST=ROOT/"vision/.runtime/closedset-data"
UCL_GROUP="ucl:drinking-waste:shared-acquisition"


def process():
    archive=CACHE/"ucl-drinking-waste.zip"
    if not archive.exists():
        download(UCL_URL,archive)
    held_sha,held_phash,_=exclusions()
    results={"Can":[],"Plastic":[]}
    seen_sha,seen_phash=set(),set()
    with zipfile.ZipFile(archive) as z:
        for prefix,code,category,description,stride in [
            ("AluCan",0,"Can","aluminium beverage can",5),
            ("PET",3,"Plastic","PET drinks bottle",7),
            ("HDPEM",2,"Plastic","HDPE milk bottle",6),
        ]:
            for member in sorted(z.namelist()):
                pattern=rf"Images_of_Waste/YOLO_imgs/{prefix}([0-9,]+)\.jpg$"
                match=re.fullmatch(pattern,member)
                if not match:continue
                number=int(match[1].replace(",",""))
                # Avoid early, predominantly plain-background rows inherited from TrashNet.
                if number<115 or number%stride:continue
                label=member[:-4]+".txt"
                if label not in z.NameToInfo:continue
                boxes=[]
                for line in z.read(label).decode("utf8").splitlines():
                    k,x,y,w,h=map(float,line.split())
                    if k!=code:raise ValueError(f"Unexpected class in {label}")
                    box=[max(0.,x-w/2),max(0.,y-h/2),min(1.,x+w/2),min(1.,y+h/2)]
                    if min(box[2]-box[0],box[3]-box[1])>.035:boxes.append(box)
                if not boxes:continue
                raw=z.read(member);sha=hashlib.sha256(raw).hexdigest()
                if sha in held_sha or sha in seen_sha:continue
                with Image.open(io.BytesIO(raw)) as image:
                    if image.getexif().get(274,1) not in (None,1):continue
                    size=image.size;ph=signature(image)
                if close_match(ph,held_phash) or close_match(ph,seen_phash):continue
                source_id=f"{prefix}{number}";out=DEST/category.lower()/"ucl"/(source_id+".jpg")
                out.parent.mkdir(exist_ok=True,parents=True);out.write_bytes(raw)
                seen_sha.add(sha);seen_phash.add(ph)
                row={"path":out.relative_to(ROOT).as_posix(),"sha256":sha,"category":category,
                     "source":"UCL Drinking Waste v2","source_id":source_id,"physical_group":UCL_GROUP,"group":UCL_GROUP,
                     "split":"train","subtype":description,"source_label":prefix,
                     "boxes":boxes,"size":list(size),"phash":f"{ph:016x}","url":UCL_URL,
                     "archive_member":member,"annotation_member":label,"source_page":UCL_PAGE,
                     "license":"CC0-1.0 (dataset listing)","creator":"Arkadiy Serezhkin"}
                results[category].append(row)
    for category,rows in results.items():
        path=DEST/("can-ucl-reviewed-pool.json" if category=="Can" else "plastic-ucl.json")
        path.write_text(json.dumps(rows,ensure_ascii=False,indent=1),encoding="utf8")
        legacy=ROOT/"vision/.runtime/fourclass-data"/(category.lower()+"-ucl.jsonl")
        legacy.parent.mkdir(exist_ok=True,parents=True)
        legacy.write_text("".join(json.dumps(r,ensure_ascii=False)+"\n" for r in rows),encoding="utf8")
        print(category,len(rows),path,flush=True)
    return results

if __name__=="__main__":
    process()
