"""Independently fingerprint available old model and evaluation images; no model dependencies."""
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
import hashlib
from io import BytesIO
import json
from pathlib import Path
from zipfile import ZipFile

import cv2
import numpy as np
from PIL import Image, ImageOps
from collect import CACHE, ROOT

RUNTIME=ROOT/'vision/.runtime'
HERE=Path(__file__).resolve().parent
IMAGE={".jpg",".jpeg",".png",".webp"}
SCANS=["closedset-data","waste400","semantic-data","openimages","label-challenge","turntable-evaluation","food-view-evaluation","uw-training-raw","uw-training-views"]
def fingerprints(data,rotate):
    with Image.open(BytesIO(data)) as src:
        grey=ImageOps.exif_transpose(src).convert("L").resize((32,32),Image.Resampling.LANCZOS)
    mat=np.asarray(grey,dtype=np.float32)
    views=[np.rot90(a,k) for a in (mat,np.fliplr(mat)) for k in range(4)] if rotate else [mat]
    codes=[]
    for a in views:
        values=cv2.dct(a)[:8,:8].ravel()
        codes.append(int.from_bytes(np.packbits(values>np.median(values[1:])).tobytes(),"big"))
    return np.array(codes,dtype=np.uint64)

def manifest_paths():
    base=ROOT/'vision'
    return [*base.joinpath("closedset").glob("*.json"),*base.joinpath("benchmark400").glob("*.json"),
            *RUNTIME.glob("*/manifest.json"),RUNTIME/"semantic-data/openimages-manifest.json"]
def recorded_refs():
    digests=set();paths=set();source_keys=set()
    for f in manifest_paths():
        if not f.is_file():continue
        data=json.loads(f.read_bytes())
        if not isinstance(data,list):continue
        for row in data:
            if not isinstance(row,dict):continue
            source_keys.add((row.get("source"),str(row.get("source_id"))))
            for key in ("sha256","source_sha256"):
                if row.get(key):digests.add(row[key].lower())
            for k in ("file","path","scene_path","crop_path"):
                if not isinstance(row.get(k),str):continue
                for p in (ROOT/row[k],f.parent/row[k]):
                    if p.suffix.lower() in IMAGE and p.is_file():paths.add(p.resolve());break
    return digests,paths,source_keys
def run():
    cv2.setNumThreads(1)
    record,paths,keys=recorded_refs()
    for folder in [*(RUNTIME/s for s in SCANS),ROOT/'design-preview/test-photos']:
        paths.update(p.resolve() for p in folder.rglob("*") if p.is_file() and p.suffix.lower() in IMAGE)
    index={};skipped=0;mapper=CACHE/"prior-fingerprints.json"
    if mapper.exists():index=json.loads(mapper.read_bytes())
    def one(item):
        location,data=item
        sha=hashlib.sha256(data).hexdigest()
        if sha in index:return location,sha,index[sha]
        try:return location,sha,int(fingerprints(data,False)[0])
        except (OSError,ValueError):return location,sha,None
    def files():
        for p in sorted(paths):
            yield p.relative_to(ROOT).as_posix(),p.read_bytes()
        with ZipFile(RUNTIME/"trashnet.zip") as z:
            for p in z.namelist():
                if not p.startswith("__MACOSX") and Path(p).suffix.lower() in IMAGE:
                    yield "trashnet.zip!"+p,z.read(p)
    inventory={}
    # Avoid buffering original full-resolution photo bytes for thousands of pending tasks.
    with ThreadPoolExecutor(6) as pool:
        batch=[]
        for row in files():
            batch.append(row)
            if len(batch)<48:continue
            for name,sha,ph in pool.map(one,batch):
                if ph is None:skipped+=1
                else:index[sha]=ph;inventory[sha]=(ph,name)
            batch=[]
        for name,sha,ph in pool.map(one,batch):
            if ph is None:skipped+=1
            else:index[sha]=ph;inventory[sha]=(ph,name)
    mapper.write_text(json.dumps(index))
    meta=dict(existing_reference_paths=len(paths),readable_reference_hashes=len(inventory),prior_recorded_shas=len(record),prior_source_ids=len(keys),unreadable=skipped,reference_manifests=[p.relative_to(ROOT).as_posix() for p in manifest_paths() if p.is_file()],reference_directories=SCANS,trashnet_archive=True)
    (CACHE/"audit-meta.json").write_text(json.dumps(meta,indent=2))
    (CACHE/"audit-inventory.json").write_text(json.dumps(inventory))
    print(json.dumps({k:v for k,v in meta.items() if not isinstance(v,list)},indent=1))
if __name__=="__main__":run()
