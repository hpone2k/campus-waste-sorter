"""Compare per-photo routing decisions from two releases on the exact same 128 request bodies."""
import argparse
from collections import Counter
import csv
from hashlib import sha256
import json
import math
from pathlib import Path
from strata import ANNOTATIONS_SHA,HTTP_SHA,HERE

def records(path):
    with path.open(encoding="utf8",newline="") as f:rows=list(csv.DictReader(f))
    if len(rows)!=128 or len({r["source_id"] for r in rows})!=128:raise ValueError(path)
    metadata=json.loads(path.with_suffix(".json").read_bytes())
    if metadata["manifest_sha256"]!=HTTP_SHA or metadata["threshold"]!=0.38:raise ValueError("Inputs or thresholds differ")
    return {r["source_id"]:r for r in rows}
def status(row):
    if not row["predicted"]:return "no_single"
    return "correct" if row["predicted"]==row["expected"] else "wrong"
def section(group,a,b):
    transitions=Counter((status(a[k]),status(b[k])) for k in group)
    gained=sum(v for (v1,v2),v in transitions.items() if v1!="correct" and v2=="correct")
    lost=sum(v for (v1,v2),v in transitions.items() if v1=="correct" and v2!="correct")
    total=gained+lost
    p=min(1,2*sum(math.comb(total,k) for k in range(min(gained,lost)+1))/2**total)
    keys=("correct","wrong","no_single")
    return dict(n=len(group),v1={k:sum(status(a[i])==k for i in group) for k in keys},
                v2={k:sum(status(b[i])==k for i in group) for k in keys},gained_correct=gained,lost_correct=lost,
                net_correct=gained-lost,transitions={f"{src}_to_{dst}":transitions[src,dst] for src in keys for dst in keys}, 
                two_sided_exact_mcnemar_p_correct_vs_other=p)
def main():
    parser=argparse.ArgumentParser();parser.add_argument("v1",type=Path);parser.add_argument("v2",type=Path)
    parser.add_argument("output",type=Path);args=parser.parse_args()
    a=records(args.v1);b=records(args.v2)
    if set(a)!=set(b):raise ValueError("Photo IDs do not match")
    raw=(HERE/"item-counts.json").read_bytes();assert sha256(raw).hexdigest()==ANNOTATIONS_SHA
    annotations={r["source_id"]:r for r in json.loads(raw)}
    if any(v["expected"]!=b[k]["expected"] for k,v in a.items()):raise ValueError("Labels differ")
    http=(HERE/"http-inputs.json").read_bytes();assert sha256(http).hexdigest()==HTTP_SHA
    truth={r["source_id"]:r for r in json.loads(http)}
    groups={"strict_128":list(a),"sensitivity_125":[k for k in a if not annotations[k]["exclude_125"]]}
    for label in ("one","multiple","unclear"):
        groups["items_"+label]=[k for k in a if annotations[k]["physical_items"]==label]
    for s in ("field","tabletop","isolated"):
        groups["setting_"+s]=[k for k in a if truth[k]["setting"]==s]
    for c in ("Paper","Can","Plastic","General waste"):
        groups[c]=[k for k in a if a[k]["expected"]==c]
    output={name:section(group,a,b) for name,group in groups.items()}
    args.output.write_text(json.dumps(output,indent=2)+"\n",encoding="utf8")
    for name,z in output.items():print(name,z["n"],list(z["v1"].values()),list(z["v2"].values()),z["gained_correct"],z["lost_correct"])
if __name__=="__main__":main()
