"""Add boxed positives of food and toothbrushes from the Open Images train collection."""
import csv,io,json,hashlib,random
from collections import defaultdict,Counter
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from PIL import Image
from collect_general import ROOT,HERE,sha,get,encode
cache=ROOT/'vision/.runtime/fourclass-data/cache'
dest=ROOT/'vision/.runtime/closedset-data/oi-general';dest.mkdir(exist_ok=True,parents=True)
labels={k:n for k,n in csv.reader(open(ROOT/'vision/.runtime/openimages/classes.csv',encoding='utf8')) if n in ('Toothbrush','French fries','Potato','Pasta','Pear','Pizza','Bread','Broccoli')}
by=defaultdict(dict)
with (cache/'oidv6-train-annotations-bbox.csv').open(encoding='utf8') as f:
 fields=f.readline().strip().split(',')
 for line in f:
    parts=line.split(',');label=parts[2]
    if label not in labels:continue
    a=dict(zip(fields,parts)); iid=a['ImageID']
    if a['Confidence']!='1' or any(a[k].strip()=='1' for k in ['IsDepiction','IsGroupOf','IsInside','IsTruncated']):continue
    b=[float(a[k]) for k in ['XMin','YMin','XMax','YMax']]
    if (b[2]-b[0])*(b[3]-b[1])<.06:continue
    by[label].setdefault(iid,[]).append(b)
chosen={};rng=random.Random(831)
for label,images in by.items():
 ids=sorted(images);rng.shuffle(ids)
 for iid in ids[:32]:
    if iid not in chosen:chosen[iid]=(labels[label],images[iid])
with (cache/'oid-train-attribution.csv').open(encoding='utf8') as f:
 attr={r['ImageID']:r for r in csv.DictReader(f) if r['ImageID'] in chosen}
def task(item):
 iid,(label,boxes)=item;p=dest/(iid+'.jpg');url='https://open-images-dataset.s3.amazonaws.com/train/'+iid+'.jpg'
 try:
    if not p.exists():p.write_bytes(encode(Image.open(io.BytesIO(get(url))).convert('RGB')))
    a=attr[iid];return dict(path=p.relative_to(ROOT).as_posix(),source='Open Images V6',source_id=iid,physical_group='flickr-'+a['AuthorProfileURL'],category='General waste',subtype=('discarded toothbrush' if label=='Toothbrush' else 'food: '+label),boxes=boxes,sha256=sha(p.read_bytes()),url=url,photo_page=a['OriginalLandingURL'],creator=a['Author'],license=a['License'])
 except Exception as e:print('skip',iid,str(e)[:30],flush=True)
with ThreadPoolExecutor(18) as pool:rows=[r for r in pool.map(task,chosen.items()) if r]
(HERE/'data-extra-general.json').write_text(json.dumps(rows,indent=1));print(Counter(r['subtype'] for r in rows),flush=True)
