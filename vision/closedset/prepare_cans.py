"""Build the fixed Can photo manifest and verify the source/held-out fingerprints."""
from collections import Counter
import json
import re
from hashlib import sha256
from pathlib import Path
from PIL import Image
from collect_can_sources import ROOT,REGISTRY,box_area,crop_object
from can_photo_checks import signature,exclusions,close_match

HERE=Path(__file__).resolve().parent
DATA=ROOT/"vision/.runtime/closedset-data"


def is_validation(group):
    return int.from_bytes(sha256(("campus-can-groups-v1:"+group).encode()).digest()[:4],"big")%12==0


def build():
    visual=json.loads((HERE/"can-visual-selection.json").read_text(encoding="utf8"))
    source=[r for r in json.loads(REGISTRY.read_text(encoding="utf8")) if r["source_id"] in visual]
    ucl=json.loads((DATA/"can-ucl-reviewed-pool.json").read_text(encoding="utf8"))
    for row in source:
        row["subtype"]=visual[row["source_id"]]
        row["split"]="val" if is_validation(row["physical_group"]) else "train"
        row["review"]="Source Tin can boxes, largest target visually reviewed as a physical metal can."
        row["group"]=row["physical_group"]
        # Flickr titles are optional; use them for beverage detail only for already verified cans.
        if row["subtype"]=="metal drink or food can" and re.search(
                r"\bbeer|lager|pilsner|ale\b|cola|coke|pepsi|sprite|bock|brew|drink|soda|mountain dew|red bull|heineken|carlsberg|sapporo|asahi|lemonade",
                row["title"],re.I):
            row["subtype"]="metal beverage can"
    for row in ucl:
        n=int(row["source_id"][6:])
        if n%15:continue
        row["subtype"]="crushed aluminium beverage can" if 510<=n<700 or n>=775 else "intact aluminium beverage can"
        row["fit_only"]=True
        row["review"]="Labeled UCL AluCan target visually checked; entire indoor acquisition is grouped into fitting."
        source.append(row)
    blocked_sha,blocked_phash,blocked_pages=exclusions()
    fingerprints=set(blocked_sha)
    full_phashes=set(blocked_phash)
    region_phashes=set(blocked_phash)
    accepted=[];excluded=Counter()
    for r in source:
        if r.get("source_page","").strip("/").lower() in blocked_pages:
            excluded["same source page"]+=1;continue
        raw=(ROOT/r["path"]).read_bytes()
        assert sha256(raw).hexdigest()==r["sha256"]
        if r["sha256"] in fingerprints:
            excluded["same bytes"]+=1;continue
        with Image.open(ROOT/r["path"]) as im:
            fp=signature(im)
            crop,_=crop_object(im,max(r["boxes"],key=box_area))
            regional_fp=signature(crop)
        if close_match(fp,full_phashes) or close_match(regional_fp,region_phashes):
            excluded["perceptually near full photo or subject crop"]+=1;continue
        fingerprints.add(r["sha256"]);full_phashes.add(fp);region_phashes.add(regional_fp)
        r["phash"]=f"{fp:016x}"
        r["target_phash"]=f"{regional_fp:016x}"
        accepted.append(r)
    accepted.sort(key=lambda r: (r["source"],r["source_id"]))
    assert len({r["sha256"] for r in accepted})==len(accepted)
    assert len({(r["source"],r["source_id"]) for r in accepted})==len(accepted)
    assert not ({r["physical_group"] for r in accepted if r["split"]=="train"} & {r["physical_group"] for r in accepted if r["split"]=="val"})
    assert not ({r["sha256"] for r in accepted} & blocked_sha)
    assert sum(r["split"]=="train" for r in accepted)>550
    temp=(HERE/"data-cans.json").with_suffix(".part")
    temp.write_text(json.dumps(accepted,ensure_ascii=False,indent=1)+"\n",encoding="utf8")
    temp.replace(HERE/"data-cans.json")
    legacy=ROOT/"vision/.runtime/fourclass-data/can.jsonl"
    legacy.write_text("".join(json.dumps(r,ensure_ascii=False)+"\n" for r in accepted),encoding="utf8")
    print("Buckets",Counter(r["split"] for r in accepted),"sources",Counter(r["source"] for r in accepted),"subtypes",Counter(r["subtype"] for r in accepted),"groups",len({r["physical_group"] for r in accepted}),"excluded",excluded,flush=True)


if __name__=="__main__":
    build()
