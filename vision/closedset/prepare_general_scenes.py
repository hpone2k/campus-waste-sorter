"""Prepare extra residual examples and publisher-annotated scenes for supervised localization."""
from collect_general import *
def main():
    base=ROOT/'vision/.runtime/closedset-data'
    prefix=base/'general-scenes';prefix.mkdir(exist_ok=True)
    rows=load(HERE/'data-general.json')
    misc=load(base/'misc-reviewed.json')
    rows.extend(r for r in misc if r['source_id'] not in {x['source_id'] for x in rows})
    ims={i['id']:i for i in load(CACHE/'taco.json')['images']}
    def full(r):
        if r.get('scene_path') or r['source'] not in ('TACO','Open Images V5'):return r
        d=prefix/(r['source_id']+'.jpg')
        try:
            if r['source']=='TACO':
                iid=int(r['source_id'].split('-')[-1]);im=ims[iid];cache=CACHE/'taco-source'/f'{iid}.jpg'
                data=cache.read_bytes() if cache.exists() else get(im.get('flickr_640_url') or im['flickr_url'])
                photo=Image.open(io.BytesIO(data));up=ImageOps.exif_transpose(photo)
                w,h=im['width'],im['height'];err=lambda a:abs(math.log((a.width/a.height)/(w/h)))
                photo=(up if err(up)<=err(photo) else photo).convert('RGB');x,y,bw,bh=r['annotation_bbox']
                box=[x/w,y/h,(x+bw)/w,(y+bh)/h]
            else:
                photo=Image.open(io.BytesIO(get(r['url']))).convert('RGB');box=r['crop']
            data=encode(photo);d.write_bytes(data)
            r.update(scene_path=d.relative_to(ROOT).as_posix(),scene_sha256=sha(data),scene_boxes=[[min(1.,max(0.,a)) for a in box]])
        except Exception as e:print('no localization scene',r['source_id'],str(e)[:50],flush=True)
        return r
    with ThreadPoolExecutor(16) as pool: out=list(pool.map(full,rows))
    (HERE/'data-general.json').write_text(json.dumps(out,indent=1))
    print('general candidates:',len(out),'annotated scenes:',sum('scene_path' in r for r in out),flush=True)
if __name__=='__main__':main()
