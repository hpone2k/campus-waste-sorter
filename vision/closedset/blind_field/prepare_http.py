"""Prepare the exact HTTP request bodies while preserving the original photo manifest."""
from hashlib import sha256
import json
from pathlib import Path
from PIL import Image, ImageOps
from verify import HERE, ROOT, CACHE, LOCK

def main():
    raw=(HERE/"manifest.json").read_bytes()
    if sha256(raw).hexdigest()!=LOCK:raise ValueError("Original freeze mismatch")
    rows=json.loads(raw)
    changed=[]
    for row in rows:
        p=ROOT/row["path"]
        if sha256(p.read_bytes()).hexdigest()!=row["sha256"]:raise ValueError(row["source_id"])
        with Image.open(p) as im:
            if im.width*im.height<=24_000_000 and p.stat().st_size<=12*1024*1024:
                continue
            old=row["sha256"]; before=im.size
            im=ImageOps.exif_transpose(im).convert("RGB")
            im.thumbnail((1280,1280),Image.Resampling.LANCZOS)
            dest=CACHE/"inputs"/(old+"-1280.png")
            im.save(dest,format="PNG",compress_level=6)
            row.update(original_path=row["path"],original_sha256=old,
                       path=dest.relative_to(ROOT).as_posix(),sha256=sha256(dest.read_bytes()).hexdigest(),
                       original_size=before,http_size=im.size)
            changed.append({k:row[k] for k in ("source_id","original_path","original_sha256","path","sha256","original_size","http_size")})
    if len(changed)!=1:raise ValueError(f"Expected 1 oversized source, found {len(changed)}")
    content=(json.dumps(rows,indent=2,ensure_ascii=False)+"\n").encode()
    dest=HERE/"http-inputs.json"
    if dest.exists() and sha256(content).digest()!=sha256(dest.read_bytes()).digest():
        raise ValueError("Reconstructed HTTP manifest diverges from the locked request bytes")
    if not dest.exists():dest.write_bytes(content)
    print(json.dumps({"http_manifest_sha256":sha256(content).hexdigest(),"inputs":len(rows),"conversions":changed},indent=2))
if __name__=="__main__":main()
