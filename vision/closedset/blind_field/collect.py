"""Assemble a source-held-out field-photo review pool, without using a sorter."""

from collections import Counter, defaultdict
from concurrent.futures import ThreadPoolExecutor
from hashlib import sha1, sha256
from io import BytesIO
import json
from pathlib import Path
import re
import threading
import time
from urllib.parse import quote

from PIL import Image, ImageDraw, ImageOps
import requests

ROOT=Path(__file__).resolve().parents[3]
CACHE=ROOT/"vision/.runtime/field-blind"
REPO="nikhilvenkatkumsetty/TrashBox-testandvalid"
REV="bdd4fca5c46615695a0995ba297becbac80db8ae"
SOURCE="TrashBox original external test split"
KEEP={"cardboard":("Paper",90),"news paper":("Paper",20),"paper":("Paper",50),
      "beverage cans":("Can",100),"metal containers":("Can",50),"plastic bottles":("Plastic",60),
      "plastic bags":("Plastic",45),"plastic cups":("Plastic",45),"cigarette butt":("General waste",45)}
LOCAL=threading.local()


def get(row):
    p=row["path"]
    file=CACHE/"inputs"/(sha256(p.encode()).hexdigest()[:22]+Path(p).suffix.lower())
    url=f"https://raw.githubusercontent.com/{REPO}/{REV}/"+quote(p)
    if not file.exists():
        if not hasattr(LOCAL,"session"):
            LOCAL.session=requests.Session()
        for attempt in range(3):
            try:
                r=LOCAL.session.get(url,timeout=(7,18));r.raise_for_status()
                file.write_bytes(r.content)
                break
            except requests.RequestException:
                if attempt==2:return None
                time.sleep(attempt+1)
    data=file.read_bytes()
    assert sha1(b"blob "+str(len(data)).encode()+b"\0"+data).hexdigest()==row["sha"]
    try:
        with Image.open(BytesIO(data)) as img:
            img.load()
    except (OSError, ValueError):
        return None
    typ=p.split("/")[-2]
    return dict(category=KEEP[typ][0],source=SOURCE,source_id="trashbox/test/"+p.split("/test/")[1],
                physical_group="trashbox:"+row["sha"],path=file.relative_to(ROOT).as_posix(),sha256=sha256(data).hexdigest(),
                source_revision=REV,source_git_blob=row["sha"],source_member=p,url=url,subtype=typ,
                source_page=f"https://github.com/{REPO}",license="Author requests citation; no image-level license specified in repository")


def sheets(rows):
    for cat in sorted({r["category"] for r in rows}):
        group=[r for r in rows if r["category"]==cat]
        for start in range(0,len(group),80):
            im=Image.new("RGB",(10*110,8*111),"#242424");d=ImageDraw.Draw(im)
            for i,r in enumerate(group[start:start+80]):
                pic=ImageOps.exif_transpose(Image.open(ROOT/r["path"])).convert("RGB");pic.thumbnail((107,89))
                x=(i%10)*110;y=(i//10)*111;im.paste(pic,(x+(110-pic.width)//2,y))
                r["review_id"]=start+i+1
                d.text((x+44,y+91),str(start+i+1),fill="white")
            im.save(CACHE/f"{cat}-{start//80}.jpg",quality=90)


def main():
    CACHE.mkdir(exist_ok=True,parents=True);(CACHE/"inputs").mkdir(exist_ok=True)
    p=CACHE/"TrashBox-testandvalid-tree.json"
    if not p.exists():
        r=requests.get(f"https://api.github.com/repos/{REPO}/git/trees/{REV}?recursive=1",timeout=40)
        r.raise_for_status();p.write_bytes(r.content)
    tree=json.loads(p.read_bytes());assert tree["sha"]==REV
    by=defaultdict(list)
    for row in tree["tree"]:
        member=row["path"]
        if row["type"]=="blob" and member.startswith("TrashBox_testandvalid_dataset_subfolders/") and "/test/" in member and Path(member).suffix.lower() in (".jpg",".jpeg",".png"):
            by[member.split("/")[-2]].append(row)
    jobs=[]
    for key,(_,n) in KEEP.items():
        jobs.extend(sorted(by[key],key=lambda x:sha256(("field-test-v1/"+x["path"]).encode()).digest())[:n])
    with ThreadPoolExecutor(18) as pool:
        rows=[r for r in pool.map(get,jobs) if r]
    hpi=CACHE/"hpi-candidates.json"
    if hpi.exists():rows.extend(json.loads(hpi.read_bytes()))
    sheets(rows)
    (CACHE/"review.json").write_text(json.dumps(rows,indent=1),encoding="utf8")
    print(Counter(r["category"] for r in rows))


if __name__=="__main__":main()
