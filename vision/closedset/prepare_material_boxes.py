"""Propose foreground extents and export only separately approved review IDs."""

from concurrent.futures import ThreadPoolExecutor
from functools import lru_cache
import json
from pathlib import Path

import cv2
import numpy as np
from PIL import Image, ImageDraw, ImageOps

from fetch_realwaste_materials import OUTPUT, ROOT
from material_review import ids


HERE = Path(__file__).resolve().parent
METHOD = "Weak extent from robust border-colour background subtraction, edges and GrabCut; visually checked against the source photograph."


@lru_cache(maxsize=12)
def geometry(height, width):
    y, x = np.mgrid[0:height, 0:width]
    x = x / max(width-1, 1)
    y = y / max(height-1, 1)
    border = (x < .055) | (x > .945) | (y < .055) | (y > .945)
    design = np.stack((np.ones_like(x), x, y, x*x, x*y, y*y), axis=2).astype(np.float32)
    return design, border, x, y


def propose(rgb):
    size = (152, 152)
    frame = cv2.resize(rgb, size, interpolation=cv2.INTER_AREA)
    smooth = cv2.GaussianBlur(frame, (5, 5), 1)
    lab = cv2.cvtColor(smooth, cv2.COLOR_RGB2LAB).astype(np.float32)
    h, w = lab.shape[:2]
    design, border, x, y = geometry(h, w)
    sample = design[border]
    colors = lab[border]
    keep = np.ones(len(sample), bool)
    for _ in range(3):
        coeff, *_ = np.linalg.lstsq(sample[keep], colors[keep], rcond=None)
        errors = np.linalg.norm(colors - sample @ coeff, axis=1)
        keep = errors < max(5, np.percentile(errors, 71))
    difference = lab - design @ coeff
    difference[..., 1:] *= 1.6
    d = np.linalg.norm(difference, axis=2)
    bg = d[border]
    low = max(8, min(38, np.percentile(bg, 70) * 1.35))
    high = max(17, min(65, np.percentile(bg, 82) * 1.8))
    signal = (d > high).astype(np.uint8)
    edge = cv2.Canny(cv2.cvtColor(smooth, cv2.COLOR_RGB2GRAY), 32, 85)
    edges = cv2.dilate(edge, np.ones((3, 3), np.uint8)) > 0
    signal[(d > low) & edges] = 1
    signal = cv2.morphologyEx(signal, cv2.MORPH_CLOSE, np.ones((5, 5), np.uint8))
    count, components, stats, centroids = cv2.connectedComponentsWithStats(signal)
    pool = []
    for i in range(1, count):
        xx, yy, ww, hh, area = stats[i]
        cx, cy = centroids[i] / [w, h]
        if area < h*w*.006 or ww < 7 or hh < 7:
            continue
        center = np.exp(-6.5 * ((cx-.50)**2 + (cy-.50)**2))
        pool.append((float(area) * center, i))
    if not pool:
        return None
    _, obj = max(pool)
    seed = (components == obj).astype(np.uint8)
    if seed[border].mean() > .34:
        return None
    possible = cv2.dilate(seed, np.ones((11, 11), np.uint8)).astype(bool)
    mask = np.full((h, w), cv2.GC_BGD, dtype=np.uint8)
    mask[possible] = cv2.GC_PR_BGD
    mask[seed > 0] = cv2.GC_PR_FGD
    sure = cv2.erode(seed, np.ones((3, 3), np.uint8)).astype(bool) & (d > low)
    mask[sure] = cv2.GC_FGD
    if sure.sum() > 20 and np.any(mask == cv2.GC_BGD):
        try:
            cv2.grabCut(frame, mask, None, np.zeros((1, 65)), np.zeros((1, 65)), 2, cv2.GC_INIT_WITH_MASK)
            result = ((mask == cv2.GC_FGD) | (mask == cv2.GC_PR_FGD)).astype(np.uint8)
        except cv2.error:
            result = seed
    else:
        result = seed
    n, _, st, _ = cv2.connectedComponentsWithStats(result)
    if n < 2:
        return None
    xx, yy, ww, hh, area = st[1+np.argmax(st[1:, 4])]
    rect_area = ww*hh / (w*h)
    if rect_area < .02 or rect_area > .91 or area / (ww*hh) < .28:
        return None
    box = [max(0,(xx-.8)/w),max(0,(yy-.8)/h),min(1,(xx+ww+.8)/w),min(1,(yy+hh+.8)/h)]
    return [round(float(n), 6) for n in box]


def process(row):
    with Image.open(ROOT / row["path"]) as f:
        im = ImageOps.exif_transpose(f).convert("RGB")
        box = propose(np.asarray(im))
    return (row, box)


def main():
    cv2.setNumThreads(1)
    data = json.loads((HERE / "data-paper-plastic.json").read_bytes())
    records = sorted((r for r in data if not r["boxes"]),key=lambda r:(r["category"], r["source"], r["source_id"]))
    draft = OUTPUT / "proposal-materials.json"
    if draft.exists():
        batch = json.loads(draft.read_bytes())
        assert set(batch)=={r["sha256"] for r in records}, "Proposal cache does not match the manifest"
    else:
        with ThreadPoolExecutor(max_workers=8) as pool:
            batch = {r["sha256"]:b for r,b in pool.map(process,records)}
        draft.write_text(json.dumps(batch),encoding="utf8")
    result = {}
    by_category = {}
    for cat in ("Paper", "Plastic"):
        category = [(r, batch[r["sha256"]]) for r in records if r["category"] == cat and batch[r["sha256"]] is not None]
        by_category[cat] = len(category)
        reviewed_file = HERE / "material_box_review.json"
        approved = ids(json.loads(reviewed_file.read_bytes()).get(cat,"")) if reviewed_file.exists() else set()
        for start in range(0,len(category),84):
            sheet = Image.new("RGB",(12*104,7*102),"#202020")
            draw = ImageDraw.Draw(sheet)
            for i,(r,box) in enumerate(category[start:start+84]):
                idx=start+i+1
                if idx in approved:
                    result[r["sha256"]] = {"boxes":[box], "provenance":METHOD, "reviewed":True}
                with Image.open(ROOT/r["path"]) as f:
                    im=ImageOps.exif_transpose(f).convert("RGB")
                im.thumbnail((102,85))
                dw=ImageDraw.Draw(im)
                dw.rectangle(tuple((v*im.width if j%2==0 else v*im.height) for j,v in enumerate(box)),outline="#00ff35",width=2)
                x=(i%12)*104; y=(i//12)*102
                sheet.paste(im,(x+(104-im.width)//2,y))
                draw.text((x+36,y+85),str(idx),fill="white")
            sheet.save(OUTPUT/"review"/f"boxes-{cat}-{start//84}.jpg",quality=90)
    print("Numbers of proposals",by_category,flush=True)
    if (HERE/"material_box_review.json").exists():
        (HERE/"material-localization.json").write_text(json.dumps(result,indent=1),encoding="utf8")
        print("Visually approved",len(result),flush=True)


if __name__ == "__main__":
    main()
