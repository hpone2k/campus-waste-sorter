"""Collect camera-background negatives from regions outside all annotated litter boxes."""
from collect_general import ROOT,HERE,CACHE,load,sha,encode,get
from concurrent.futures import ThreadPoolExecutor
from PIL import Image,ImageOps
from pathlib import Path
from collections import defaultdict
import json,random,io,math

def run():
    db=load(CACHE/'taco.json');locked={r['source_id'] for r in load(ROOT/'vision/benchmark400/manifest.json')}
    annotations=defaultdict(list)
    for a in db['annotations']:annotations[a['image_id']].append(a['bbox'])
    dest=ROOT/'vision/.runtime/closedset-data/background';dest.mkdir(exist_ok=True)
    def extract(fact):
        iid=fact['id'];sid='taco-image-'+str(iid)
        if sid in locked:return
        w,h=fact['width'],fact['height'];rng=random.Random(iid)
        for k in range(36):
            pw=.36*w;ph=.36*h;x=rng.uniform(0,w-pw);y=rng.uniform(0,h-ph)
            if any(x+pw>bx-.03*w and x<bx+bw+.03*w and y+ph>by-.03*h and y<by+bh+.03*h for bx,by,bw,bh in annotations[iid]):continue
            try:
                cached=CACHE/'taco-source'/f'{iid}.jpg';raw=cached.read_bytes() if cached.exists() else get(fact['flickr_640_url'])
                im=Image.open(io.BytesIO(raw));up=ImageOps.exif_transpose(im)
                err=lambda a:abs(math.log(a.width/a.height/(w/h)))
                im=(up if err(up)<=err(im) else im).convert('RGB')
                box=[round(x*im.width/w),round(y*im.height/h),round((x+pw)*im.width/w),round((y+ph)*im.height/h)]
                data=encode(im.crop(box));p=dest/f'{iid}.jpg';p.write_bytes(data)
                return dict(path=p.relative_to(ROOT).as_posix(),category='Background',source='TACO',source_id=sid,physical_group=sid,subtype='unannotated background region',sha256=sha(data),url=fact['flickr_url'] if cached.exists() else fact['flickr_640_url'],crop_xyxy=box)
            except Exception:return
    ims=sorted(db['images'],key=lambda f:sha(str(f['id']).encode()))[:400]
    with ThreadPoolExecutor(18) as pool:rows=[r for r in pool.map(extract,ims) if r]
    (HERE/'data-background.json').write_text(json.dumps(rows,indent=1));print(len(rows))
if __name__=='__main__':run()
