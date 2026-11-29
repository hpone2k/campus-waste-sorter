"""Freeze the hand-reviewed TACO community ground panel for development only."""
from collections import Counter, defaultdict
from hashlib import sha256
import json
from pathlib import Path
import re
from urllib.parse import urlparse
import numpy as np
from PIL import Image
from audit_data import urls, checksums, keys
from collect_general import HERE,ROOT,CACHE,load,variants
from prepare_field_cans import DEST,normalized

CANS={17,97,121,137,144,230,278,286,352,363,420,467,480,517,577,591,605,624,639,665,679,718,757,760,801,895,940,955,1008,1042,1100,1122,1141,1167,1264,1285,1311,1348,1368,1383,1417,1447,1476,1506,1510,1547,1642,1646,1674,1695,1719,1722,1729,1759,1762,1781,1813,1837,1916,2029,2045,2063,2086,2108,2136,2157,2235,2255,2294,2319,2320,2350,2382,2539,2595,2629,2645,2685,2746,2754,2824,2836,2852,2866,2922,2991,3037,3131,3178,3249,3299,3346,3466,3474,3539,3559,3566,3594,3595,3601,3611,3616,3744,3804,3809,3823}
PLASTIC={470,590,955,965,1020,1435,1495,1710,2025,2145,2160,2390,2765,2960,3060,3245}
PAPER={770,1565,1750,1760,2295,2440,2890}
def load_protected():
    manifest=[]
    for name in ['train','val','test','additional-test','angles-test','field-packaging-fit','field-packaging-calib','data-field-cans','field-jl-plastic-controls']:
        manifest+=load(HERE/(name+'.json'))
    manifest+=load(HERE/'blind_field/manifest.json')+load(ROOT/'vision/benchmark400/manifest.json')+load(ROOT/'vision/benchmark400/printed-labels.json')
    return manifest
def fingerprints(photo,box):
    w,h=photo.size
    return [variants(photo),variants(photo.crop([z*(w if i%2==0 else h) for i,z in enumerate(box)]))]
def group_of(im):
    path=urlparse(im['flickr_url']).path
    if 'olm-s3' in im['flickr_url']:
        prefix=path.rsplit('/',1)[0]
        if prefix:return 'olm-source:'+prefix
    return 'TACO-community:batch-'+str(im['id']//10)
def make():
    protected=load_protected()
    official=load(CACHE/'taco.json')
    forbidden=keys(protected,urls)|{i for v in official['images'] for i in urls({'source':'TACO','url':v['flickr_url']})}
    golds=keys(protected,checksums)
    images=load(DEST/'taco-unofficial.json');by_id={x['id']:x for x in images['images']}
    category={x['id']:x['name'] for x in images['categories']}
    own=load(DEST/'tacoun-reviewed-pool.json');ctrl=load(DEST/'tacoun-controls-pool.json')
    refs=[np.load(DEST/'held-hashes.npy')]
    hashes=list((DEST/'official-hash-cache').glob('*.npy'))
    refs+=[np.load(p) for p in hashes]
    hp=[]
    for r in load(HERE/'blind_field/manifest.json')+load(HERE/'data-field-cans.json')+load(HERE/'field-jl-plastic-controls.json'):
        with Image.open(ROOT/r['path']) as f:
            hp+=variants(f)
            for b in r.get('boxes',[]):hp+=fingerprints(f,b)[1]
    refs.append(np.array(hp,dtype='uint64'));seen=np.concatenate(refs)
    adjacent={group_of(x) for x in official['images'] if 'olm-s3' in x['flickr_url']}
    flickr={int(x.split(':')[-1]) for x in forbidden if x.startswith('flickr-photo:')}
    allowed={'Can':CANS,'Plastic':PLASTIC,'Paper':PAPER}; maximum={'Can':36,'Plastic':6,'Paper':5}
    accepted=Counter();out=[];groups=set();reviewed_ids=set()
    for a in sorted(own+ctrl,key=lambda r:sha256(('review-2026-11-'+str(r['id'])).encode()).digest()):
        im=by_id[a['image_id']];i=im['id'];cat='Can' if a['category_id'] in {10,12} else ('Plastic' if a['category_id'] in {4,5} else 'Paper')
        if i not in allowed[cat] or accepted[cat]>=maximum[cat] or i in reviewed_ids:continue
        group=group_of(im)
        if group in adjacent or group in groups:continue
        photo_aliases=urls({'source':'TACO','url':im['flickr_url']})
        if photo_aliases&forbidden:continue
        nums=[int(x.split(':')[-1]) for x in photo_aliases if x.startswith('flickr-photo:')]
        if any(abs(n-old)<150 for n in nums for old in flickr):continue
        p=DEST/f'tacoun-{i}.jpg';sha=sha256(p.read_bytes()).hexdigest()
        if sha in golds:continue
        b=normalized(*a['bbox'],im)
        with Image.open(p) as f:prints=fingerprints(f,b)
        if any(np.any(np.bitwise_count(seen^np.uint64(v[0]))<=7) for v in prints):continue
        seen=np.concatenate((seen,np.array(prints,dtype='uint64').ravel()));accepted[cat]+=1;reviewed_ids.add(i)
        groups.add(group);flickr.update(nums);golds.add(sha);forbidden.update(photo_aliases)
        out.append(dict(category=cat,source='TACO community submissions',source_id=f'taco-community-{i}',physical_group=group,group=group,split='val',
            path=p.relative_to(ROOT).as_posix(),sha256=sha,boxes=[b],source_file=im['file_name'],source_label=category[a['category_id']],annotation_ids=[a['id']],
            url=im['flickr_url'],thumbnail_url=im.get('flickr_640_url'),source_license_id=im.get('license'),license_reference='https://github.com/pedropro/TACO#license',
            subtype='ground-discarded '+category[a['category_id']].lower(),box_origin='Community-submitted COCO box, manually reviewed on the target crop'))
    # Whole-frame review retained genuinely discarded ground items and outdoor controls.
    out=[r for r in out if r['source_id'] not in {'taco-community-895','taco-community-3809','taco-community-2440'}]
    accepted=Counter(r['category'] for r in out)
    print('core Hamming checks',len(hashes),'of',len(official['images']), 'panel',accepted,flush=True)
    assert len(hashes)==len(official['images'])
    (HERE/'field-ground-development.json').write_text(json.dumps(out,indent=1)+'\n',encoding='utf-8')
    return out
if __name__=='__main__':make()
