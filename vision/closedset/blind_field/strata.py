"""Summarize a scored blind release by predeclared visual strata."""
import argparse
from collections import Counter
import csv
from hashlib import sha256
import json
from pathlib import Path
from verify import HERE

ANNOTATIONS_SHA="9d051b716dbce637f53bbb9f4b7bed4aa4b4dab8cc3ab544a45da5615c81bc00"
HTTP_SHA="8e795fdee688a777cf75b0ede599ada1d5fd8420f339624b5c5c2159500abf59"

def main():
    parser=argparse.ArgumentParser();parser.add_argument("result",type=Path);args=parser.parse_args()
    raw=(HERE/"item-counts.json").read_bytes();assert sha256(raw).hexdigest()==ANNOTATIONS_SHA
    annotations={r["source_id"]:r for r in json.loads(raw)}
    manifest=(HERE/"http-inputs.json").read_bytes();assert sha256(manifest).hexdigest()==HTTP_SHA
    truth={r["source_id"]:r for r in json.loads(manifest)}
    with args.result.open(encoding="utf8",newline="") as f:rows=list(csv.DictReader(f))
    if len(rows)!=128 or {r["source_id"] for r in rows}!=set(truth):raise ValueError("Incomplete coverage")
    if any(r["expected"]!=truth[r["source_id"]]["category"] for r in rows):raise ValueError("Expected labels changed")
    groups={"strict_all":rows,"sensitivity_125":[r for r in rows if not annotations[r["source_id"]]["exclude_125"]]}
    for item_count in ("one","multiple","unclear"):
        groups["observed_"+item_count]=[r for r in rows if annotations[r["source_id"]]["physical_items"]==item_count]
    for setting in ("field","tabletop","isolated"):
        groups["setting_"+setting]=[r for r in rows if truth[r["source_id"]]["setting"]==setting]
    out={}
    for key,group in groups.items():
        right=sum(r["expected"]==r["predicted"] for r in group)
        wrong=sum(bool(r["predicted"]) and r["predicted"]!=r["expected"] for r in group)
        multi=[r for r in group if r["status"]=="multiple"]
        out[key]=dict(n=len(group),correct=right,wrong=wrong,no_single=len(group)-right-wrong,
                      multiple_with_target=sum(r["expected"] in {d["category"] for d in json.loads(r["detections"])} for r in multi),
                      multiple_all_target=sum({d["category"] for d in json.loads(r["detections"])}=={r["expected"]} for r in multi),
                      statuses=dict(Counter(r["status"] for r in group)))
    dest=args.result.with_name(args.result.stem+"-strata.json")
    dest.write_text(json.dumps(out,indent=2)+"\n",encoding="utf8")
    for key,data in out.items():print(key,data["n"],data["correct"],data["wrong"],data["no_single"])
if __name__=="__main__":main()
