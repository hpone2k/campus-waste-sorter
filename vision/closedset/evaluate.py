"""Measure the bin suggested for each frame, including explicit fallback decisions."""
import argparse,csv,json,hashlib,random,time
from pathlib import Path
from collections import Counter
import requests
BASE=Path(__file__).resolve().parents[2]
HERE=Path(__file__).resolve().parent


def evaluation_labels(settings, confidence):
    """Archived endpoints use Can, while material-based endpoints return Metal."""
    metal_label = 'Metal' if 'Metal' in settings else 'Can'
    labels = ('Paper', metal_label, 'Plastic', 'General waste')
    if settings != dict.fromkeys(labels, confidence):
        raise ValueError('Confidence settings mismatch')
    return labels


def evaluate(manifest,output,endpoint,confidence):
    records=json.loads(manifest.read_bytes());details=[];session=requests.Session()
    session.trust_env=False
    for i,rec in enumerate(records,1):
        raw=(BASE/rec['path']).read_bytes()
        if hashlib.sha256(raw).hexdigest()!=rec['sha256'].lower():raise ValueError(rec['path'])
        busy_deadline=time.monotonic()+480
        while True:
            resp=session.post(endpoint,data=raw,headers={'Content-Type':'application/octet-stream','X-Min-Confidence':str(confidence)},timeout=70)
            if resp.status_code!=429 or time.monotonic()>=busy_deadline:break
            resp.close()
            time.sleep(random.uniform(.4,1.2))
        resp.raise_for_status();d=resp.json()
        labels=evaluation_labels(d['category_confidence'],confidence)
        expected=rec['category']
        if expected=='Can' and 'Metal' in labels:
            expected='Metal'
        objs = d['detections']
        one = objs[0] if d['status'] == 'single' and len(objs) == 1 else {}
        pred = one.get('category', '')
        reason = one.get('routing_reason', '')
        fallback = bool(one.get('fallback') or reason in ('ambiguous', 'below_threshold', 'uncertain', 'fallback'))
        version=d.get('model_version') or d['model']
        if details and version!=details[0]['model_version']:
            raise ValueError('Model version changed during the run')
        details.append(dict(source=rec['source'],source_id=rec['source_id'],photo=rec['path'],expected=expected,predicted=pred,status=d['status'],confidence=one.get('confidence',''),routing_reason=reason,fallback=fallback,model_category=one.get('model_category',''),model=d.get('model'),model_version=version,detections=json.dumps(objs),elapsed_ms=d['elapsed_ms']))
        if i%100==0:print(output.stem,i,'/',len(records),flush=True)
    output.parent.mkdir(parents=True,exist_ok=True)
    with output.open('w',encoding='utf-8',newline='') as f:
        w=csv.DictWriter(f,details[0]);w.writeheader();w.writerows(details)
    by={}
    for category in sorted({r['expected'] for r in details}):
        rows = [r for r in details if r['expected'] == category]
        statuses = Counter(r['status'] for r in rows)
        summary = dict(n=len(rows), statuses=dict(statuses), fallback=sum(r['fallback'] for r in rows))
        if category in labels:
            summary.update(
                correct=sum(r['predicted'] == category for r in rows),
                wrong=sum(bool(r['predicted']) and r['predicted'] != category for r in rows),
                no_single=sum(not r['predicted'] for r in rows),
            )
        else:
            summary['routes'] = dict(Counter(r['predicted'] or r['status'] for r in rows))
        by[category] = summary
    summary=dict(model=details[0]['model'],model_version=details[0]['model_version'],threshold=confidence,manifest_sha256=hashlib.sha256(manifest.read_bytes()).hexdigest(),by_category=by)
    output.with_suffix('.json').write_text(json.dumps(summary,indent=2))
    print(by,flush=True)
if __name__=='__main__':
    p=argparse.ArgumentParser();p.add_argument('manifest',type=Path);p.add_argument('output',type=Path);p.add_argument('--endpoint',default='http://127.0.0.1:8765/api/detect');p.add_argument('--confidence',default=.38,type=float);a=p.parse_args()
    evaluate(a.manifest,a.output,a.endpoint,a.confidence)
