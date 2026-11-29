"""Build the reviewed can addendum. Run after acquiring the rows' pinned source photos."""
from collections import Counter
from hashlib import sha256
from pathlib import Path
import json
import re
import numpy as np
from PIL import Image
from audit_data import checksums, urls, keys
from collect_general import ROOT, HERE, CACHE, variants, load
from collect_field_packaging import group as taco_group

DEST=ROOT/'vision/.runtime/closedset-data/field-cans'
# Percent coordinates recorded on a square source preview of each reviewed landfill photo.
REAL={
 10:[29,22,67,72],32:[28,27,64,66],61:[24,17,74,73],111:[32,13,69,83],168:[32,11,82,81],231:[22,20,78,77],
 233:[16,14,75,79],236:[25,30,68,77],268:[24,3,83,81],280:[30,28,62,77],292:[8,28,83,64],
 297:[28,26,72,79],321:[23,28,72,73],668:[26,9,80,80],783:[21,21,60,73],784:[5,0,76,74],
 786:[21,2,77,72],190:[11,4,79,85],
}
# Source annotation IDs. Repeated staged objects and ambiguous cans are left out.
TACO={9,11,12,53,54,56,57,74,75,85,86,110,111,112,162,176,177,220,228,229,277,2255,2256,2257,2258,2259,2260,2261,2498,2502,2518,2537,2989,3034,3037,3042,3146,3167,3435,3436,3437,3438,3439,3440,3441,3442,3912,3913,3918}
# JAMSTEC's independently labeled cans and optional separate bottle controls. One picture per dive and class.
UNDER_CAN={449,563,690,692,975,1020,1180,1297,1728,1926,1959,1970,2039,2649,2899,3254,3271,3289,4086,4090,4239,4428,4902,4975,8046,9122,9188,9366,10059,10702,11060,11310}
UNDER_PET={1366,1950,1956,6013,6206,6276,9116,9245,9391,9712,9989,10069,10155,10342,11077}
def split(group):
    token=sha256(('field-can-v2-'+group).encode()).digest()
    return 'val' if int.from_bytes(token[:4],'big')%6==0 else 'train'
def facts(path,src,sid,group,category,sub,boxes,url,**extra):
    return dict(path=path.relative_to(ROOT).as_posix(),sha256=sha256(path.read_bytes()).hexdigest(),source=src,source_id=sid,
                physical_group=group,group=group,category=category,subtype=sub,boxes=boxes,url=url,split=split(group),**extra)
def normalized(x,y,w,h,im):
    return [max(0,x/im['width']),max(0,y/im['height']),min(1,(x+w)/im['width']),min(1,(y+h)/im['height'])]
def review():
    tree=load(CACHE/'realwaste-tree.json'); data=[]; rsrc='https://raw.githubusercontent.com/sam-single/realwaste/'
    for n,box in REAL.items():
        fname=f'RealWaste/Metal/Metal_{n}.jpg'; group=f'RealWaste:Metal:capture-block-{(n-1)//10:03d}';p=DEST/f'rw-{n}.jpg'
        data.append(facts(p,'RealWaste',f'realwaste-metal_{n}',group,'Can','discarded metal beverage or food can',[[i/100 for i in box]],rsrc+tree['sha']+'/'+fname,source_label='Metal',box_origin='Visually reviewed approximate tight human extent',source_revision=tree['sha'],license='CC BY-NC-SA 4.0',license_reference='https://github.com/sam-single/realwaste'))
    taco=load(CACHE/'taco.json'); ims={im['id']:im for im in taco['images']}; ann={}
    for a in taco['annotations']:
        if a['id'] in TACO:
            assert a['category_id'] in {10,12}
            ann.setdefault(a['image_id'],[]).append(a)
    for i,aa in ann.items():
        im=ims[i];p=DEST/f'taco-{i}.jpg';sub='discarded metal can'
        data.append(facts(p,'TACO',f'taco-image-{i}',taco_group(im),'Can',sub,[normalized(*a['bbox'],im) for a in aa],im['flickr_url'],
            source_label=sorted({'Drink can' if a['category_id']==12 else 'Food Can' for a in aa}),annotation_ids=[a['id'] for a in aa],
            source_file=im['file_name'],thumbnail_url=im.get('flickr_640_url'),source_license_id=im['license'],
            license_reference='https://github.com/pedropro/TACO#license',box_origin='Publisher COCO bounding boxes; visually reviewed'))
    jl=load(DEST/'jl-candidates.json')
    for j in jl:
        im=j['im'];i=im['id'];c=j['cls'];a=j['ann']
        if i not in (UNDER_CAN if c==2 else UNDER_PET):continue
        group='JAMSTEC:dive:'+j['prefix']
        data.append(facts(DEST/f'jl-{i}.jpg','JAMSTEC J-Litter',im['file_name'],group,'Can' if c==2 else 'Plastic',
            'submerged discarded beverage can' if c==2 else 'submerged discarded plastic bottle',[normalized(*a['bbox'],im)],j['url'],
            source_label='beverage-can' if c==2 else 'plastic-bottle',annotation_ids=[a['id']],source_file=j['member'],
            source_page='https://doi.org/10.17596/0004172',license='CC BY-NC-SA 4.0 (COCO images license 0); JAMSTEC data policy',
            license_reference='https://www.jamstec.go.jp/datadoi/doi/10.17596/0004172.html',box_origin='Publisher COCO bounding box; visually reviewed'))
    return data
def finish():
    rows=review();held=[]
    for f in ('train','val','test','additional-test','angles-test','field-packaging-fit','field-packaging-calib'):
        held+=load(HERE/(f+'.json'))
    held+=load(ROOT/'vision/benchmark400/manifest.json')+load(ROOT/'vision/benchmark400/printed-labels.json')
    aliases=keys(held,urls); sha=keys(held,checksums);ids={r['source_id'] for r in held}; t=load(CACHE/'taco.json'); im={i['id']:i for i in t['images']}
    takenblocks={taco_group(im[int(r['source_id'].split('-')[-1])]) for r in held if r['source']=='TACO'}
    seen= np.load(DEST/'held-hashes.npy')
    near=lambda h: bool(np.any(np.bitwise_count(seen^np.uint64(h))<=7))
    accepted=[]
    for r in rows:
        if r['source_id'] in ids or r['sha256'] in sha or urls(r)&aliases or r['physical_group'] in takenblocks:continue
        with Image.open(ROOT/r['path']) as p:
            signatures=[variants(p)]
            for b in r['boxes']:
                signatures.append(variants(p.crop([v*(p.width if j%2==0 else p.height) for j,v in enumerate(b)])))
        if any(near(x[0]) for x in signatures):continue
        seen=np.concatenate((seen,np.array(signatures,dtype='uint64').ravel()))
        accepted.append(r);aliases.update(urls(r));sha.add(r['sha256']);ids.add(r['source_id'])
    for cat,name in [('Can','data-field-cans'),('Plastic','field-jl-plastic-controls')]:
        result=[r for r in accepted if r['category']==cat]
        (HERE/(name+'.json')).write_text(json.dumps(result,indent=1)+'\n',encoding='utf-8')
        print(name,Counter((r['source'],r['split']) for r in result),len(result))
if __name__=='__main__':finish()
