"""Freeze a reviewed balanced sample against the precomputed prior-photo inventory."""
from collections import Counter
from hashlib import sha256
import json
from pathlib import Path
import sys
import numpy as np
from audit import CACHE, ROOT, HERE, fingerprints, recorded_refs

# Reviewed before running either model. Ordered choices prefer ordinary backgrounds and
# clearly visible, identifiable items. The exact publication record is locked in manifest.json.
REVIEW = {
"Can":[("commons","field",[2,5,22,24,25,26,32]),("commons","tabletop",[30]),
       ("trash","field",[42,19,45,73,88,78,91,28,10]),
       ("trash","tabletop",[50,54,96,26,66,89,81,134,24,32,82,90,53,37,18,99,136,49,9]),
       ("trash","isolated",[17,48,127,74,68,71,86,79,112,13,75,105,121,133,150])],
"Paper":[("trash","field",[3,4,11,18,61,65,71,84,10,91,92,94,103,102,109,110,108]),
         ("trash","tabletop",[12,26,35,37,44,48,50,51,56,58,63,72,80,96,112,118,121,122,126,131,138,139,142,149,152,153]),
         ("trash","isolated",[5,34,53,69,97,105,113,115,116,119,137,141,144,145,147,150])],
"Plastic":[("trash","field",[2,3,8,9,21,35,38,16,28,31,42,48,47,62,63,64,70,78,79,83,99]),
           ("trash","tabletop",[7,11,19,25,30,36,39,41,45,49,52,55,58,69,73,81,89,113,120,140]),
           ("trash","isolated",[23,34,104,108,109,111,124,127,129,136,139,143,147])],
"General waste":[("commons","field",[1,12,20,22,25,31,37,52,54,60,79]),
                 ("hpi","tabletop",[1,2,3,4,5,6,7,10,11,12,13,14,15,16]),
                 ("trash","field",[3,9,14,18,22,25,28,30,32,35,38,40,44,45,41,43,19,1,10,26])]
}
TARGET=32
def main():
    output=HERE/"manifest.json"
    if output.exists():raise SystemExit("Frozen manifest already exists. Use verify.py to verify the release.")
    pools={}
    for key,path in [("trash","review.json"),("hpi","hpi-review.json"),("commons","commons-review.json")]:
        pools[key]={(r["category"],r["review_id"]):r for r in json.loads((CACHE/path).read_bytes())}
    inventory=json.loads((CACHE/"audit-inventory.json").read_bytes())
    refs=np.array([item[0] for item in inventory.values()],np.uint64)
    prior_sha,_,prior_ids=recorded_refs()
    used=set(inventory)|prior_sha;selected=[];excluded=Counter()
    for category,sections in REVIEW.items():
        n=0
        # Assemble complementary physical subtypes throughout each class, including cups,
        # paper publications, tin-plated cans, food leftovers and cigarette litter.
        if category in ("Paper","Plastic","Can"):
            queue=[[(*pair[:2],i) for i in pair[2]] for pair in sections]
            order=[]
            while any(queue):
                for section,group in enumerate(queue):
                    harvest=(1 if sections[section][1]=="isolated" else 2)
                    order.extend(group[:harvest]);del group[:harvest]
        else:
            queue=[[(*pair[:2],i) for i in pair[2]] for pair in sections];order=[]
            while any(queue):
                for group in queue:
                    if group:order.append(group.pop(0))
        for key,setting,idx in order:
            row=dict(pools[key][(category,idx)])
            if row["sha256"] in used or (row["source"],row["source_id"]) in prior_ids:
                excluded["matching source ID or SHA-256"]+=1;continue
            data=(ROOT/row["path"]).read_bytes()
            assert sha256(data).hexdigest()==row["sha256"]
            hashes=fingerprints(data,True)
            if np.bitwise_count(hashes[:,None]^refs[None,:]).min()<=8:
                excluded["prior or selected image within inclusive pHash radius 8"]+=1;continue
            refs=np.append(refs,hashes[0]);used.add(row["sha256"])
            row.pop("review_id");row["setting"]=setting;row["split"]="external blind"
            row["category"]=category;row["group"]=row["physical_group"]
            selected.append(row);n+=1
            if n==TARGET:break
        if n!=TARGET:raise ValueError(f"{category} only has {n} distinct approved photos.")
    photo=sorted(selected,key=lambda r:sha256(("blind-field-2026-v1/"+r["source_id"]).encode()).hexdigest())
    output.write_bytes((json.dumps(photo,ensure_ascii=False,indent=2)+"\n").encode())
    meta=json.loads((CACHE/"audit-meta.json").read_bytes())
    meta.update(excluded_before_freeze=dict(excluded),selected=len(photo),by_class=dict(Counter(r["category"] for r in photo)),sources=dict(Counter(r["source"] for r in photo)),settings=dict(Counter(r["setting"] for r in photo)),minimum_required_reference_hamming_distance=9,locked_sha256=sha256(output.read_bytes()).hexdigest())
    (HERE/"freeze.json").write_bytes((json.dumps(meta,indent=2)+"\n").encode())
    print(json.dumps({k:v for k,v in meta.items() if not isinstance(v,list)},indent=1))
if __name__=="__main__":main()
