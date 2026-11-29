"""Reconstruct one publisher photo per distinct cafeteria receipt, avoiding repeated views."""
from collections import Counter
from hashlib import sha256
import json
from pathlib import Path
import sys
import requests
from collect import CACHE, ROOT, sheets

try:
    import duckdb
except ModuleNotFoundError:
    sys.path.insert(0,str(CACHE/"libs"))
    import duckdb
REV="f008d0c7b41ea4408b66bd1b7bb9ecd58b70349d"
DS="AI-ServicesBB/food-waste-dataset"
def main():
    results=[];seen=set()
    for split,name in [("test","test-00000-of-00001-64762f3000d1dde2.parquet"),("train","train-00000-of-00001.parquet")]:
        url=f"https://huggingface.co/datasets/{DS}/resolve/{REV}/data/{name}"
        f=CACHE/("hpi.parquet" if split=="test" else "hpi-train.parquet")
        if not f.exists():
            r=requests.get(url,timeout=120);r.raise_for_status();f.write_bytes(r.content)
        parcel=sha256(f.read_bytes()).hexdigest()
        rows=duckdb.connect().execute("SELECT bonid, Gericht, image, list_sum(columns('Menge_R.*')) FROM read_parquet(?)",[str(f)]).fetchall()
        for receipt,meal,img,grams in rows:
            if receipt in seen or not grams or grams<20:continue
            seen.add(receipt)
            data=img['bytes'];p=CACHE/'inputs'/f"hpi-{receipt}.jpg";p.write_bytes(data)
            results.append(dict(category="HPI General waste",source="HPI Food Waste",source_id=f"hpi:{receipt}",physical_group=f"hpi:receipt:{receipt}",source_split=split,source_revision=REV,source_file_sha256=parcel,source_page="https://huggingface.co/datasets/"+DS,url=url,subtype="cafeteria plate leftovers",dish=meal,returned_grams=grams,license="CC BY 4.0",license_url="https://creativecommons.org/licenses/by/4.0/",credit="AI Service Centre Berlin-Brandenburg / Hasso Plattner Institute",path=p.relative_to(ROOT).as_posix(),sha256=sha256(data).hexdigest()))
    sheets(results)
    for r in results:r["category"]="General waste"
    (CACHE/"hpi-review.json").write_text(json.dumps(results,indent=1),encoding="utf8")
    print(len(results))
if __name__=="__main__":main()
