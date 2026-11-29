"""Rebuild the six genuine tabletop pear-and-can subscenes with publisher box coordinates."""
import hashlib
import io
import json
import tarfile
from pathlib import Path
import xml.etree.ElementTree as ET

from PIL import Image
import requests

ROOT=Path(__file__).resolve().parents[2]
HERE=Path(__file__).resolve().parent
CACHE=ROOT/"vision/.runtime/prompted-checks"
URL="https://drive.usercontent.google.com/download?id=1dldyn6CnUe_K-eDqr5lKmcIq1FkAp-Or&export=download&confirm=t"
ARCHIVE_SHA="82adc4910a46647931b07d05b828a08b230ab95a19fbeb58ed06031c48d06399"
SAMPLES=[("table_8_top_raw_4","can_pepsi"),("table_7_top_raw_6","can_coke"),("mix_1_top_raw_16","can_cassis"),("table_8_top_raw_8","can_cassis"),("mix_1_top_raw_7","can_jumbo"),("table_7_top_raw_9","can_fanta")]
HASH=lambda b:hashlib.sha256(b).hexdigest()

def main():
    archive=CACHE/"HOTS.tar.xz";CACHE.mkdir(exist_ok=True,parents=True)
    if not archive.is_file():
        with requests.get(URL,stream=True,timeout=90) as res:
            res.raise_for_status()
            with archive.open("wb") as out:
                for part in res.iter_content(1024*1024):out.write(part)
    if HASH(archive.read_bytes())!=ARCHIVE_SHA:raise ValueError("Upstream HOTS archive has changed")
    prefix="HOTS_v1/scene/"
    files={}
    for name,_ in SAMPLES:
        for tail in [f"RGB/{name}.png",f"ObjectDetection/Annotations/{name}.xml"]:
            member=prefix+tail;files[member]=CACHE/"hots"/member
    if not all(p.is_file() for p in files.values()):
        with tarfile.open(archive,"r|xz") as tar:
            for m in tar:
                path=files.get(m.name)
                if path and not path.is_file():
                    path.parent.mkdir(parents=True,exist_ok=True);path.write_bytes(tar.extractfile(m).read())
    rows=[]
    for name,can in SAMPLES:
        photo=prefix+"RGB/"+name+".png";xml=prefix+"ObjectDetection/Annotations/"+name+".xml"
        raw=files[photo].read_bytes();annotation=files[xml].read_bytes()
        boxes={o.findtext("name"):[int(o.findtext("bndbox/"+k)) for k in ("xmin","ymin","xmax","ymax")] for o in ET.fromstring(annotation).findall("object")}
        a,b=boxes["pear"],boxes[can]
        with Image.open(io.BytesIO(raw)) as im:
            crop=[max(0,min(a[0],b[0])-7),max(0,min(a[1],b[1])-7),min(im.width,max(a[2],b[2])+7),min(im.height,max(a[3],b[3])+7)]
            for label,box in boxes.items():
                if label not in ("pear",can) and min(box[2],crop[2])>max(box[0],crop[0]) and min(box[3],crop[3])>max(box[1],crop[1]):
                    raise ValueError(f"{name} includes an additional annotated object: {label}")
            cut=im.crop(crop);dest=CACHE/(name+"-pear-can.png");cut.save(dest,format="PNG")
        def normalize(box):
            return [round((val-crop[k%2])/(crop[2+k%2]-crop[k%2]),8) for k,val in enumerate(box)]
        rows.append(dict(source="Household Objects in Tabletop Scenarios (HOTS)",source_id=name,
            source_page="https://github.com/gtziafas/HOTS/tree/c8ddb27143876b805b9b611dde753659de2280be",archive_url=URL,
            archive_sha256=ARCHIVE_SHA,photo_member=photo,photo_sha256=HASH(raw),annotation_member=xml,annotation_sha256=HASH(annotation),
            crop_xyxy=crop,size=list(cut.size),expected={"Can":normalize(b),"General waste":normalize(a)},physical_objects=[can,"pear"],
            path=dest.relative_to(ROOT).as_posix(),sha256=HASH(dest.read_bytes())))
    content=(json.dumps(rows,indent=2)+"\n").encode()
    lock=HERE/"pear-can-manifest.json"
    if lock.exists() and lock.read_bytes()!=content:raise ValueError("Locked photograph/crop differs")
    if not lock.exists():lock.write_bytes(content)
    print("6 genuine pear and can crops",HASH(content))
if __name__=="__main__":main()
