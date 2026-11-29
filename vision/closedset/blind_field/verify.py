"""Verify the locked blind corpus and optionally rebuild missing photos from source metadata."""
from argparse import ArgumentParser
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from hashlib import sha256
from io import BytesIO
import json
from pathlib import Path
import sys
from threading import Lock
from urllib.parse import urlsplit

from PIL import Image
import requests
from collect import ROOT, CACHE

HERE=Path(__file__).resolve().parent
LOCK="fe9d8da98bc8e863649b1759a4f74d5371122a276a4a4f3d734beeb7132113aa"
LOCK_ARCHIVE=Lock()

def restore(row):
    if row["source"]=="HPI Food Waste":
        try:
            import duckdb
        except ModuleNotFoundError:
            sys.path.insert(0,str(CACHE/"libs"))
            import duckdb
        target=CACHE/("hpi.parquet" if row["source_split"]=="test" else "hpi-train.parquet")
        with LOCK_ARCHIVE:
            if not target.exists():
                r=requests.get(row["url"],timeout=90);r.raise_for_status();target.write_bytes(r.content)
            if sha256(target.read_bytes()).hexdigest()!=row["source_file_sha256"]:
                raise ValueError(f"Source archive differs for {target}")
        receipt=int(row["source_id"].split(":")[-1])
        records=duckdb.connect().execute("SELECT image FROM read_parquet(?) WHERE bonid=?",[str(target),receipt]).fetchall()
        for (im,) in records:
            if sha256(im["bytes"]).hexdigest()==row["sha256"]:return im["bytes"]
        raise ValueError(f"Could not locate the locked camera view of receipt {receipt}")
    res=requests.get(row["url"],timeout=45,headers={"User-Agent":"CampusWasteEvaluation/1.0 (educational release verification)"})
    res.raise_for_status()
    return res.content

def check(row,fetch):
    p=ROOT/row["path"]
    if not p.is_file() and fetch:
        raw=restore(row)
        if sha256(raw).hexdigest()!=row["sha256"]:raise ValueError(f"Upstream bytes changed for {row['source_id']}")
        p.parent.mkdir(parents=True,exist_ok=True);p.write_bytes(raw)
    raw=p.read_bytes()
    if sha256(raw).hexdigest()!=row["sha256"]:raise ValueError(f"Local bytes changed for {row['source_id']}")
    with Image.open(BytesIO(raw)) as im:im.verify()
    return row["category"]

def main():
    parser=ArgumentParser();parser.add_argument("--fetch",action="store_true",help="restore missing input images");args=parser.parse_args()
    manifest=(HERE/"manifest.json").read_bytes()
    if sha256(manifest).hexdigest()!=LOCK:raise SystemExit("Manifest differs from its pre-scoring freeze.")
    rows=json.loads(manifest)
    for key in ("sha256","source_id","physical_group","path"):
        if len({r[key] for r in rows})!=len(rows):raise SystemExit(f"Duplicate {key}")
    with ThreadPoolExecutor(3) as pool:
        counts=Counter(pool.map(lambda r:check(r,args.fetch),rows))
    if sorted(counts.values())!=[32]*4:raise SystemExit("Incorrect category balance")
    print(f"{len(rows)} input hashes verified. {dict(counts)}")
if __name__=="__main__":main()
