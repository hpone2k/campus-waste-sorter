"""Freeze disjoint fit, calibration and test lists before supervised model training."""
from collections import Counter,defaultdict
import json,hashlib,random,re
from urllib.parse import urlparse
from pathlib import Path
import numpy as np
from PIL import Image,ImageOps
import cv2
from collect_general import ROOT,HERE,load,variants

CATS=['Paper','Can','Plastic','General waste']
def gid(r):
    return (r['source'].lower(),str(r.get('physical_group') or r['source_id']))
def key(r):
    return (r['source'].lower(),str(r['source_id']).lower())
def order(r):
    return hashlib.sha256(('campus-fixed-2026-11-'+r['sha256']).encode()).digest()
def save(name,rows): (HERE/name).write_text(json.dumps(rows,indent=1)+'\n',encoding='utf-8')
def spread(rows,n,field):
    layers=defaultdict(list)
    for r in sorted(rows,key=order):layers[r.get(field,'unknown')].append(r)
    result=[]
    while len(result)<n and layers:
        for label in sorted(list(layers)):
            result.append(layers[label].pop())
            if not layers[label]:del layers[label]
            if len(result)==n:return result
    return result
def make():
    photos=load(HERE/'data-paper-plastic.json')+load(HERE/'data-cans.json')+load(HERE/'data-multiview.json')+load(HERE/'data-general.json')+load(HERE/'data-background.json')
    photos+=load(HERE/'data-oi-localization.json')
    photos+=load(HERE/'data-extra-general.json')
    def flickr(r):
        for k in ('flickr_id','flickr_url','original_landing_url','photo_page','source_page','landing_url','original_url'):
            v=str(r.get(k,''))
            if k=='flickr_id' and v.isdigit():return v
            if 'flickr.com' in v:
                m=re.search(r'(?:id=|/)([0-9]{6,})(?:[/#?]|$)',v)
                if m:return m[1]
        return ''
    for r in photos:
        if 'open images' in r['source'].lower():
            r['source']='Open Images'
            uid=re.search(r'[0-9a-f]{16}',r['source_id'])
            if uid:r['source_id']=uid[0]
            pages=[r.get(k,'') for k in ('flickr_url','original_landing_url','photo_page','source_page','landing_url')]
            author=next((re.search(r'flickr.com/photos/([^/]+)/',x).group(1) for x in pages if re.search(r'flickr.com/photos/([^/]+)/',x)),None)
            if author:r['physical_group']='oi-photographer:'+author
    cross_groups=defaultdict(set)
    for r in photos:cross_groups[gid(r)].add(r['category'])
    def fit_only(r):return bool(r.get('fit_only') or r.get('train_only') or 'ucl' in r['source'].lower() or len(cross_groups[gid(r)])>1)
    locked=load(ROOT/'vision/benchmark400/manifest.json')
    others=load(ROOT/'vision/benchmark400/angles.json')+load(ROOT/'vision/benchmark400/printed-labels.json')
    prior=locked+others
    for name in ('vision-sample.jpg','test-photos/plastic-bottle.jpg','test-photos/newspaper.jpg','test-photos/orange-peel.jpg'):
        prior.append({'path':'design-preview/'+name,'source':'Website','source_id':name,'sha256':hashlib.sha256((ROOT/'design-preview'/name).read_bytes()).hexdigest()})
    held_flickr={flickr(r) for r in prior if flickr(r)}
    identities={key(r) for r in prior}; digests={r['sha256'].lower() for r in prior}
    prints=[]; bucket=defaultdict(list)
    def indexed(fps):
        j=len(prints);prints.append(fps)
        for k in range(8):
            for v in {v>>(k*8)&255 for v in fps}:bucket[(k,v)].append(j)
    def close(fp):
        suspects=set()
        for k in range(8):suspects.update(bucket[(k,fp>>(k*8)&255)])
        return any((fp^v).bit_count()<=7 for j in suspects for v in prints[j])
    for r in prior:
        indexed(variants(Image.open(ROOT/r['path'])))
    accepted=[];ex=Counter()
    for r in sorted(photos,key=lambda r:(r['category']=='Background',order(r))):
        if flickr(r) and flickr(r) in held_flickr:ex['shared Flickr ID']+=1;continue
        if r['sha256'].lower() in digests or key(r) in identities:ex['source or exact bytes']+=1;continue
        im=Image.open(ROOT/r['path']);hv=variants(im)
        if close(hv[0]):ex['similar rendition']+=1;continue
        if r.get('crop_path'):
            cp=ROOT/r['crop_path']
            if cp.exists() and close(variants(Image.open(cp))[0]):ex['similar localized item']+=1;continue
        digests.add(r['sha256'].lower());identities.add(key(r));indexed(hv);accepted.append(r)
    print('Accepted',Counter(r['category'] for r in accepted),'excluded',ex,flush=True)
    held=defaultdict(list)
    for r in locked:
        label='General waste' if r.get('source_label')=='Tissues' else r['category']
        held[label].append(dict(r,category=label))
    tissue=[r for r in held['General waste'] if r.get('source_label')=='Tissues']
    foods=[r for r in held['General waste'] if r.get('source_label')!='Tissues']
    papers=spread([r for r in accepted if r['category']=='Paper' and not fit_only(r) and not r.get('boxes')],100-len(held['Paper']),'subtype')
    residual=spread([r for r in accepted if r['category']=='General waste' and (r['source']=='TACO' or r['source_id'].startswith('realwaste-misc-'))],50-len(tissue),'subtype')
    held['Paper']+=papers;held['General waste']=sorted(foods,key=order)[:50]+tissue+residual
    hot={gid(r) for r in papers+residual}
    bench=[r for c in CATS for r in held[c]]
    assert Counter(r['category'] for r in bench)==dict.fromkeys(CATS,100)
    # No variants or siblings of newly selected test photos can enter training.
    available=[r for r in accepted if gid(r) not in hot]
    train=[];val=[];extra=[]
    for c in CATS+['Background']:
        pool=[r for r in available if r['category']==c]
        groups=defaultdict(list)
        for r in pool:groups[gid(r)].append(r)
        shuffled=sorted(groups,key=lambda g:order(sorted(groups[g],key=order)[0]))
        calibration=0; test=0
        for group in shuffled:
            block=groups[group]
            if any(fit_only(r) for r in block):train+=block;continue
            if test<20 and (c=='Background' or len(pool)-test-calibration-len(block)>535) and len(block)<=4:
                extra+=block;test+=len(block)
            elif calibration<max(20,int(.065*len(pool))) and (c=='Background' or len(pool)-test-calibration-len(block)>=502):
                val+=block;calibration+=len(block)
            else:train+=block
    # Cropped source photos count once. Use their full scene with true box coordinates for training.
    for r in train+val:
        if r.get('scene_path'):
            r.update(crop_path=r['path'],crop_sha256=r['sha256'],path=r['scene_path'],sha256=r['scene_sha256'],boxes=r['scene_boxes'])
    for partition in [train,val,bench,extra]:
        print(len(partition),Counter(r['category'] for r in partition),flush=True)
    for c in CATS:assert len({r['sha256'] for r in train if r['category']==c})>500
    assert not ({gid(r) for r in train}&{gid(r) for r in val+extra+bench})
    assert not ({r['sha256'] for r in train}&{r['sha256'] for r in val+extra+bench+others})
    save('test.json',bench);save('additional-test.json',extra);save('val.json',val);save('train.json',train)
if __name__=='__main__':make()

