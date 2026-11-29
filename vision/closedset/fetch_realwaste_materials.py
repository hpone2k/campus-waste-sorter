"""Download original, held-out-excluded paper and plastic photos from RealWaste."""

from concurrent.futures import ThreadPoolExecutor
from hashlib import sha1, sha256
import json
from pathlib import Path
import shutil
import threading
import time
from urllib.parse import quote

import requests


ROOT = Path(__file__).resolve().parents[2]
RUNTIME = ROOT / "vision/.runtime"
OUTPUT = RUNTIME / "closedset-data"
REALWASTE = "156e8e9154eeb163df30fcfd767f55b19633bb06"
RAW = f"https://raw.githubusercontent.com/sam-single/realwaste/{REALWASTE}/"
local = threading.local()


def originals():
    cache = RUNTIME / "waste400/cache/realwaste-tree.json"
    if cache.exists():
        tree = json.loads(cache.read_bytes())
    else:
        url = f"https://api.github.com/repos/sam-single/realwaste/git/trees/{REALWASTE}?recursive=1"
        response = requests.get(url, timeout=45)
        response.raise_for_status()
        tree = response.json()
    assert tree["sha"] == REALWASTE
    benchmark = json.loads((ROOT / "vision/benchmark400/manifest.json").read_bytes())
    excluded = {r["source_id"] for r in benchmark}
    records = []
    for label, limit in (("Plastic", 900), ("Paper", 190), ("Cardboard", 190)):
        files = [r for r in tree["tree"] if r["path"].startswith(f"RealWaste/{label}/") and r["path"].endswith(".jpg")]
        files.sort(key=lambda r: sha256(("closedset-v1/" + r["path"]).encode()).digest())
        selected = 0
        for row in files:
            sid = "realwaste-" + Path(row["path"]).stem.lower()
            if sid in excluded:
                continue
            records.append(dict(category="Plastic" if label == "Plastic" else "Paper", source="RealWaste",
                                source_id=sid, source_label=label, url=RAW + quote(row["path"]), git_blob=row["sha"]))
            selected += 1
            if selected >= limit:
                break
    return records


def fetch(row):
    target = OUTPUT / "realwaste" / (row["source_id"] + ".jpg")
    cache = RUNTIME / "waste400/cache/candidate-images" / target.name
    if not target.exists():
        if cache.exists():
            shutil.copyfile(cache, target)
        else:
            if not hasattr(local, "session"):
                local.session = requests.Session()
            for attempt in range(3):
                try:
                    reply = local.session.get(row["url"], timeout=(7, 18))
                    reply.raise_for_status()
                    target.write_bytes(reply.content)
                    break
                except requests.RequestException:
                    if attempt == 2:
                        return
                    time.sleep(1 + attempt)
    data = target.read_bytes()
    digest = sha1(b"blob " + str(len(data)).encode() + b"\0" + data).hexdigest()
    if digest != row["git_blob"]:
        raise ValueError("Change in original " + row["source_id"])
    return {**row, "path": target.relative_to(ROOT).as_posix(), "sha256": sha256(data).hexdigest()}


if __name__ == "__main__":
    (OUTPUT / "realwaste").mkdir(parents=True, exist_ok=True)
    with ThreadPoolExecutor(max_workers=18) as pool:
        records = [r for r in pool.map(fetch, originals()) if r]
    (OUTPUT / "realwaste-candidates.json").write_text(json.dumps(records, indent=1), encoding="utf8")
    print("Verified original candidate photos", len(records))
