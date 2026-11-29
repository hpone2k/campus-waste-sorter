"""Evaluate both class and location for the independently annotated physical pear/can pairs."""
from argparse import ArgumentParser
from collections import Counter
import csv
from hashlib import sha256
import json
from pathlib import Path
import time
import requests

HERE=Path(__file__).resolve().parent
ROOT=HERE.parents[1]
CATS=("Paper","Can","Plastic","General waste")
LOCK="bcc4142f25e565a991767102d686d589b9cc746ff86c0b335bf1663aeb6f0ceb"

def iou(a,b):
    overlap=max(0,min(a[2],b[2])-max(a[0],b[0]))*max(0,min(a[3],b[3])-max(a[1],b[1]))
    union=(a[2]-a[0])*(a[3]-a[1])+(b[2]-b[0])*(b[3]-b[1])-overlap
    return overlap/union if union>0 else 0

def main():
    parser=ArgumentParser()
    parser.add_argument("--endpoint",required=True)
    parser.add_argument("--output-dir",type=Path,default=HERE)
    args=parser.parse_args()
    raw=(HERE/"pear-can-manifest.json").read_bytes()
    if sha256(raw).hexdigest()!=LOCK:raise ValueError("Pair manifest differs from freeze")
    settings=dict.fromkeys(CATS,0.38);rows=[]
    with requests.Session() as session:
        for r in json.loads(raw):
            payload=(ROOT/r["path"]).read_bytes()
            if sha256(payload).hexdigest()!=r["sha256"]:raise ValueError(r["path"])
            for attempt in range(300):
                result=session.post(args.endpoint,data=payload,headers={"Content-Type":"image/png","X-Category-Confidence":json.dumps(settings),"X-Min-Confidence":"0.38"},timeout=70)
                if result.status_code!=429:break
                time.sleep(1)
            result.raise_for_status();resp=result.json()
            if resp["category_confidence"]!=settings:raise ValueError("Threshold echo mismatch")
            found=resp["detections"]
            def best(label):
                matches=[(iou(r["expected"][label],d["box"]),i,d) for i,d in enumerate(found) if d["category"]==label]
                return max(matches,default=(0,-1,{}),key=lambda t:t[0])
            can,pear=best("Can"),best("General waste")
            props={"source_id":r["source_id"],"model":resp["model"],"model_version":resp.get("model_version"),"status":resp["status"],
                   "can_iou":round(can[0],5),"pear_iou":round(pear[0],5),"can_matched":can[0]>=.5,"pear_matched":pear[0]>=.5,
                   "can_prompt":can[2].get("matched_prompt"),"pear_prompt":pear[2].get("matched_prompt"),
                   "pear_reason":pear[2].get("routing_reason"),"detections":json.dumps(found,ensure_ascii=False)}
            props["both_matched"]=props["can_matched"] and props["pear_matched"] and resp["status"]=="multiple"
            props["exactly_two"]=props["both_matched"] and len(found)==2
            rows.append(props)
    args.output_dir.mkdir(exist_ok=True,parents=True)
    with (args.output_dir/"pear-can.csv").open("w",encoding="utf8",newline="") as f:
        writer=csv.DictWriter(f,rows[0]);writer.writeheader();writer.writerows(rows)
    out=dict(model=rows[0]["model"],model_version=rows[0]["model_version"],threshold=.38,manifest_sha256=LOCK,
             n=len(rows),can_correct_box=sum(r["can_matched"] for r in rows),pear_correct_box=sum(r["pear_matched"] for r in rows),
             both_correct_boxes_multiple=sum(r["both_matched"] for r in rows),both_and_exactly_two=sum(r["exactly_two"] for r in rows),
             statuses=dict(Counter(r["status"] for r in rows)))
    (args.output_dir/"pear-can.json").write_text(json.dumps(out,indent=2)+"\n",encoding="utf8");print(out)
if __name__=="__main__":main()
