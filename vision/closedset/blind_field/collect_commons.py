"""Fetch original Commons photo metadata and source-generated thumbnails for visual review."""
from concurrent.futures import ThreadPoolExecutor
from hashlib import sha256
from html import unescape
import json
from pathlib import Path
import re
import time
from urllib.parse import quote
import requests
from PIL import Image
from collect import ROOT, CACHE, sheets

TERM = {
    "General waste": ["intitle:\"banana peel\"", "intitle:\"banana skin\"", "intitle:\"apple core\"", "intitle:\"orange peel\"", "intitle:\"food waste\"", "intitle:\"food scraps\"", "intitle:\"vegetable peel\"", "intitle:\"kitchen scraps\"", "intitle:\"potato peelings\""],
    "Can": ["intitle:\"crushed can\"", "intitle:\"discarded can\"", "intitle:\"empty can\"", "intitle:\"rusty can\"", "intitle:\"litter\" can drink", "intitle:\"beer can\" litter", "intitle:\"tin can\" rubbish"],
    "Paper": ["intitle:\"discarded cardboard\"", "intitle:\"cardboard boxes\"", "intitle:\"waste paper\" recycling", "intitle:\"cardboard recycling\""],
    "Plastic": ["intitle:\"plastic bottle\" litter", "intitle:\"plastic bottle\" discarded", "intitle:\"plastic cup\" litter","intitle:\"plastic bag\" litter"]
}
HEADERS={"User-Agent":"CampusWasteEvaluation/1.0 (educational, non-commercial dataset audit)"}
API="https://commons.wikimedia.org/w/api.php"
CACHE.mkdir(exist_ok=True,parents=True)

def query(a):
    cat,q=a
    p=CACHE/("commons-search-"+sha256((cat+q).encode()).hexdigest()[:14]+".json")
    if not p.exists():
        resp=requests.get(API,params=dict(action="query",generator="search",gsrsearch=q+" filetype:bitmap",gsrnamespace=6,gsrlimit=20,format="json",prop="imageinfo",iiprop="url|extmetadata|sha1",iiurlwidth=640,iiextmetadatafilter="LicenseShortName|LicenseUrl|Artist|ImageDescription"),headers=HEADERS,timeout=18)
        if resp.status_code in (429,503):return []
        resp.raise_for_status();p.write_bytes(resp.content)
    out=[]
    for v in json.loads(p.read_bytes()).get("query",{}).get("pages",{}).values():
        title=v["title"]
        if not title.lower().endswith((".jpg",".jpeg",".png")):continue
        info=v["imageinfo"][0]; meta=info["extmetadata"]
        lic=meta.get("LicenseShortName",{}).get("value","")
        if not (lic.startswith("CC") or lic=="Public domain"):continue
        clear=lambda val:unescape(re.sub("<[^>]*>"," ",val)).strip()
        artist=clear(meta.get("Artist",{}).get("value",""))[:650]
        out.append(dict(category=cat,source="Wikimedia Commons",source_id=f"commons:{v['pageid']}",physical_group=f"commons:{v['pageid']}",url=info.get("thumburl",info["url"]),original_url=info["url"],original_sha1=info["sha1"],source_page=info["descriptionurl"],subtype=clear(title[5:]),license=lic,license_url=meta.get("LicenseUrl",{}).get("value",""),credit=artist,search=q))
    return out

def download(r):
    p=CACHE/"inputs"/(r["source_id"].replace(":","-")+".jpg")
    try:
        if not p.exists():
            for url in dict.fromkeys((r["url"],r["original_url"])):
                resp=requests.get(url,headers=HEADERS,timeout=(5,13))
                if resp.ok:
                    p.write_bytes(resp.content);r["url"]=url;break
        with Image.open(p) as img:
            if img.width<115 or img.height<100:return None
            img.load()
        r.update(sha256=sha256(p.read_bytes()).hexdigest(),path=p.relative_to(ROOT).as_posix());return r
    except (OSError,requests.RequestException):
        return None

def main():
    rows={}
    with ThreadPoolExecutor(2) as pool:
        for group in pool.map(query,((cat,q) for cat,terms in TERM.items() for q in terms)):
            for row in group:rows.setdefault(row["source_id"],row)
    print("candidates",len(rows),flush=True)
    values=sorted(rows.values(),key=lambda r:int(r["source_id"].split(":")[-1]))
    with ThreadPoolExecutor(10) as pool: photos=[r for r in pool.map(download,values) if r]
    (CACHE/"commons-candidates.json").write_text(json.dumps(photos,indent=1),encoding="utf8")
    for r in photos:r["category"]="Commons "+r["category"]
    sheets(photos)
    for r in photos:r["category"]=r["category"].removeprefix("Commons ")
    (CACHE/"commons-review.json").write_text(json.dumps(photos,indent=1),encoding="utf8")
    print("complete",len(photos))
if __name__=="__main__":main()
