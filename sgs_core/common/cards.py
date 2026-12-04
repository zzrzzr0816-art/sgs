from sgs_core.paths import PROFILE_DIR, PROJECT_ROOT  # noqa: E402
# noqa: E402
"""Deterministic card reading: geometry, suit sprites, rank and Chinese glyphs.

No network or learned recognizer. Ambiguous faces remain unknown. The catalogue
constrains printed identity only; it never determines game legality.
"""
from functools import lru_cache
from pathlib import Path
import json

import cv2
import numpy as np
from PIL import Image, ImageDraw, ImageFont

ROOT = PROJECT_ROOT


def reading_gray(image):
    if image.ndim==2:return image
    blue,green,red=[image[:,:,i].astype(np.int16) for i in range(3)]
    gray=cv2.cvtColor(image,cv2.COLOR_BGR2GRAY)
    gray[(blue>red+25)&(blue>green+10)&(blue>140)&(green>100)]=255
    gray[(red>green+25)&(red>blue+15)]=0
    return gray


def glyph_mask(gray, threshold=90):
    ink = gray < threshold
    ys, xs = np.where(ink)
    if len(xs) < 3:
        return None
    crop = ink[ys.min():ys.max()+1, xs.min():xs.max()+1].astype(np.float32)
    return cv2.resize(crop, (24, 24), interpolation=cv2.INTER_AREA)


@lru_cache(maxsize=1)
def catalogue():
    from 世界模型 import GameWorld
    world = GameWorld(['标/虎/张飞', '标/虎/赵云', '标/主/孙权', '标/主/刘备'])
    result = {}
    for card in world.cards.values():
        result.setdefault((card.printed_suit, card.printed_rank), set()).add(card.printed_name)
    return result


@lru_cache(maxsize=1)
def atlas():
    chars = sorted(set(''.join(name for names in catalogue().values() for name in names)))
    fonts = [('simkai.ttf', size, stroke) for size in (13,14,15,16,17,18) for stroke in (0,1)]
    fonts += [(face, size, 0) for face in ('simsun.ttc','simhei.ttf') for size in (11,12,13,14,15)]
    bank = {}
    for ch in chars:
        masks = []
        for face, size, stroke in fonts:
            canvas = Image.new('L', (40,40), 255)
            ImageDraw.Draw(canvas).text((4,2), ch, font=ImageFont.truetype('C:/Windows/Fonts/'+face,size),
                                       fill=0, stroke_width=stroke)
            mask=glyph_mask(np.array(canvas))
            if mask is not None:masks.append(mask)
        bank[ch] = np.stack(masks)
    empirical=ROOT/'屏幕桥接/profiles/wechat_431/glyphs.npz'
    if empirical.exists():
        with np.load(empirical,allow_pickle=False) as data:
            for ch in data.files:
                bank[ch]=np.concatenate((bank[ch],data[ch]))
    return bank


@lru_cache(maxsize=1)
def rank_atlas():
    bank = {}
    for text in ('A','2','3','4','5','6','7','8','9','10','J','Q','K'):
        variants = []
        for face in ('arial.ttf','times.ttf','calibri.ttf','tahoma.ttf','segoeui.ttf'):
            for size in (16,17,18,19,20):
                canvas=Image.new('L',(40,40),255)
                ImageDraw.Draw(canvas).text((3,0),text,font=ImageFont.truetype('C:/Windows/Fonts/'+face,size),fill=0)
                mask=glyph_mask(np.array(canvas))
                if mask is not None:variants.append(mask)
        bank[text]=np.stack(variants)
    empirical=ROOT/'屏幕桥接/profiles/wechat_431/ranks.npz'
    if empirical.exists():
        with np.load(empirical,allow_pickle=False) as data:
            for text in data.files:bank[text]=np.concatenate((bank[text],data[text]))
    return bank


def error(observed, variants):
    if observed is None:
        return 1.0
    return float(np.min(np.mean((variants-observed)**2, axis=(1,2))))


def rank_mask(gray,x,y,invert=False):
    crop=gray[y:y+24,x+5:x+22]
    if invert:crop=255-crop
    active=np.where(np.sum(crop<90,axis=1)>0)[0]
    if not len(active):return None
    start=int(active[0]);end=start;groups=[]
    for row in active[1:]:
        if row-end>2:
            groups.append((start,end));start=int(row)
        end=int(row)
    groups.append((start,end))
    valid=[(a,b) for a,b in groups if b-a>=6]
    if not valid:return None
    start,end=valid[0]
    return glyph_mask(crop[start:end+1])


def _spaced_hand(gray):
    # With up to three cards this layout leaves a gap between full-size
    # faces. Each face may rise independently when highlighted.
    pixels=gray.astype(np.float32)
    side=cv2.boxFilter(pixels,-1,(4,74),anchor=(0,0))
    top=cv2.boxFilter(pixels,-1,(66,3),anchor=(0,0))
    result=[]
    for lo,hi in ((8,23),(103,120),(199,217)):
        left=side[655:679,lo+2:hi+2]-side[655:679,lo-5:hi-5]
        upper=top[648:672,lo+4:hi+4]-top[640:664,lo+4:hi+4]
        score=np.minimum(left,upper)+.2*(left+upper)
        row,col=np.unravel_index(int(score.argmax()),score.shape)
        if left[row,col]<35 or upper[row,col]<35:
            break
        x,y=int(col)+lo,int(row)+646
        result.append({'left':x,'top':y,'center':[x+10,y+65],'visible_width':86,
                       'layout':'SPACED'})
    return result


def _detect_fan(gray, *, highlighted=(), expected_count=None):
    """Fit a regular overlapping card fan to observed long vertical borders.

    A hand can hold up to ten overlapping cards across most of the window, so
    the search covers the full bottom band. The step is fitted directly because
    the rightmost card is often fully visible while the others only expose
    their left edge.
    """
    area=gray[637:766,10:360]
    lines=cv2.HoughLinesP(cv2.Canny(area,70,150),1,np.pi/180,threshold=35,minLineLength=50,maxLineGap=8)
    if lines is None:return []
    borders=[]
    long_borders=set()
    for x1,y1,x2,y2 in lines[:,0]:
        if abs(int(x1)-int(x2))<=4:
            x=int(round((x1+x2)/2))+10
            borders.append((x,min(int(y1),int(y2))+637))
            if abs(int(y1)-int(y2))>=88:
                long_borders.add(x)
    borders.extend(highlighted)
    if not borders:return []
    xs=sorted(set(x for x,y in borders));fits=[]
    if xs[0]>=306:return []
    # Printed margins remain light down the face even when the card is dimmed.
    # Long vertical lines inside the art should not create extra slots.
    margin_windows=np.lib.stride_tricks.sliding_window_view(gray[675:738],4,axis=1)
    margin_light=np.median(margin_windows,axis=(0,2))
    minimum_light=max(64,margin_light[xs[0]+3]*.55)
    # Overlap can obscure an edge from Hough while the light card margin
    # still contrasts with the previous card across most of its height.
    edge_band=gray[669:754].astype(np.float32)
    span=min(350,edge_band.shape[1]-15)
    left_margin=sum(edge_band[:, offset:offset+span] for offset in (7, 8, 9))
    right_margin=sum(edge_band[:, offset:offset+span] for offset in (13, 14, 15))
    margin_edges=set(np.flatnonzero(np.mean(right_margin-left_margin>75, axis=0)>=.75)+10)
    full_edges=long_borders | margin_edges | {x for x,_ in highlighted}
    counts=(expected_count,) if expected_count else tuple(range(1,13))
    for first in xs:
        if first>min(xs)+3:continue
        for count in counts:
            steps=(0,) if count==1 else np.arange(20,80.5,.5)
            for step in steps:
                positions=[first+index*step for index in range(count)]
                distances=[min(abs(x-position) for x in xs) for position in positions]
                distances=[d if d<=3 else 2 if round(position) in margin_edges else d
                           for d,position in zip(distances,positions)]
                if max(distances)>3:continue
                if any(margin_light[round(position)+3]<minimum_light for position in positions):continue
                # Most card borders span the whole artwork. Allow an isolated
                # interrupted edge without fitting extra cards to art strokes.
                short_count=sum(not any(abs(x-position)<=3 for x in full_edges)
                                for position in positions)
                if short_count>max(1,count//4):continue
                last=positions[-1]
                if count==1 and not any(min(abs(x-first-width) for width in (58,86))<=6 for x in xs):continue
                unexplained=sum(first+4<x<last-5 and min(abs(x-position) for position in positions)>5
                                for x in xs)
                score=count*4-sum(distances)-unexplained*1.5
                fits.append((score,positions))
    if not fits:return []
    matching=[fit for fit in fits if len(fit[1])==expected_count]
    _,positions=max(matching or fits,key=lambda item:item[0])
    common_top=min(y for x,y in borders if any(abs(x-position)<=3 for position in positions))-1
    result=[]
    for position in positions:
        result.append({'left':round(position),'top':common_top,'center':[round(position)+10,common_top+65]})
    return result


def detect_hand(gray):
    fan=_detect_fan(gray)
    if len(fan)>=4:
        return fan
    spaced=_spaced_hand(gray)
    if len(spaced)>=2 and len(spaced)>=len(fan):
        return spaced
    if len(spaced)==1 and len(fan)<=1:
        return spaced
    return fan


def _read_spaced_face(gray, box, bank):
    # Align to the printed column instead of using the shared row height.
    x,y=box['left'],box['top']
    hits=[]
    offsets=((0,-2),(2,0),(-2,-2),(0,0),(3,1),(-3,-3))
    if box.get('raised'):
        offsets+=((-1,0),(0,4),(-1,4),(4,3),(5,3),(6,3))
    for dx,dy in offsets:
        reading=_read_face_column(gray,dict(box,left=x+dx,top=y+dy),bank,spaced=True)
        if (reading.get('identity_status')=='CONSISTENT'
                and reading.get('name_groups')==len(reading['name'])
                and reading.get('rank_error',1)<=.29 and reading.get('suit_error',1)<=.21):
            hits.append(reading)
    if not hits:
        return {**box,'name':None,'rank':None,'suit':None,'status':'UNKNOWN',
                'identity_status':'UNREAD','alternatives':[]}
    best=min(hits,key=lambda row: row['name_error']+row['rank_error']+row['suit_error'])
    return {**best,**box}


@lru_cache(maxsize=1)
def all_names():
    return tuple(sorted({name for names in catalogue().values() for name in names}))


@lru_cache(maxsize=1)
def name_positions():
    result={}
    for position,names in catalogue().items():
        for name in names:
            result.setdefault(name,[]).append(position)
    for name in result:result[name]=tuple(sorted(result[name]))
    return result


def text_groups(gray,x,y,off=5,width=18,threshold=150):
    """Vertical glyph groups in the printed text column of one card.

    The new client draws rank, suit and name in one narrow column left of the
    artwork. A threshold above 90 is required because the name strokes are thin
    and anti-aliased; the column is clipped before the artwork so its ink never
    merges into a glyph.
    """
    strip=gray[y+2:y+102,x+off:x+off+width]
    ink=strip<threshold
    rows=np.where(ink.sum(1)>0)[0]
    if len(rows)<10:return []
    groups=[];start=int(rows[0]);end=start
    for row in rows[1:]:
        if int(row)-end>2:
            groups.append((start,end));start=int(row)
        end=int(row)
    groups.append((start,end))
    result=[]
    for start,end in groups:
        height=end-start
        if height>20:
            count=max(2,round(height/13.2));step=(height+1)/count
            result.extend((round(start+index*step),round(start+(index+1)*step)-1)
                          for index in range(count))
        else:
            result.append((start,end))
    return [(y+2+start,y+2+end) for start,end in result if end-start>=4]


def name_strip(gray,x,y):
    """Find the vertical text column and its glyph groups.

    The strip also contains the printed rank and suit, so callers use the last
    glyph groups as the name instead of assuming a fixed vertical offset.
    """
    best=None
    for off in range(2,58,2):
        strip=gray[y+6:y+100,x+off:x+off+18]
        for invert in (False,True):
            ink=(strip>150) if invert else (strip<90)
            rows=np.where(ink.sum(1)>0)[0]
            if len(rows)<8:continue
            groups=[];start=int(rows[0]);end=start
            for row in rows[1:]:
                if int(row)-end>2:
                    groups.append((start,end));start=int(row)
                end=int(row)
            groups.append((start,end))
            glyphs=[group for group in groups if 6<=group[1]-group[0]<=20]
            if not glyphs:continue
            span=groups[-1][1]-groups[0][0]
            score=len(glyphs)*20+span+float(ink.sum())*.10
            if best is None or score>best[0]:
                best=(score,off,[(y+6+a,y+6+b) for a,b in groups],invert)
    return (5,[(y+32,y+46)],False) if best is None else (best[1],best[2],best[3])


def legacy_names(gray,x,y,prior):
    rows=[]
    for name in sorted(prior):
        best=1.0
        for start in (32,33,34,35,36):
            for pitch in (13.0,13.5,14.0):
                costs=[]
                for index,ch in enumerate(name):
                    top=y+start+round(index*pitch)
                    observed=glyph_mask(gray[top:top+15,x+5:x+21])
                    costs.append(error(observed,atlas()[ch]))
                tail_start=y+start+round(len(name)*pitch)+1
                tail=gray[tail_start:min(y+89,tail_start+14),x+5:x+20]
                extra=.12 if tail.size and np.count_nonzero(tail<90)>12 else 0
                best=min(best,sum(costs)/len(costs)+extra)
        rows.append((best,name))
    rows.sort()
    name_error,name=rows[0] if rows else (1.0,None)
    margin=rows[1][0]-name_error if len(rows)>1 else 1.0
    return rows,name_error,name,margin


_FACE_CACHE={}


@lru_cache(maxsize=1)
def _borrow_sword_template():
    path=PROFILE_DIR / 'borrow_sword_club_k.png'
    return cv2.imdecode(np.frombuffer(path.read_bytes(),np.uint8),cv2.IMREAD_GRAYSCALE)


def _borrow_sword_match(gray,x,y):
    sample=gray[max(0,y-3):y+88,x+1:x+24]
    template=_borrow_sword_template()
    if sample.shape[0]<template.shape[0] or sample.shape[1]<template.shape[1]:
        return 0.0
    return float(cv2.matchTemplate(sample,template,cv2.TM_CCOEFF_NORMED).max())


def _read_face_column(gray,box,suit_templates, *, spaced=False):
    """Read the new client card: rank, suit and name share one narrow column.

    Rank and suit use fixed tight windows; the name uses the glyph groups below
    the suit. Printed identity is checked against the world-model catalogue,
    which narrows the name to the cards actually printed with that suit/rank.
    """
    x,y=box['left'],box['top']
    # Inactive hands are dimmed. A fixed threshold can classify the entire
    # gray card background as ink and turn uniform strips into fake glyphs.
    rank_background = gray[y+5:y+31, x+5:x+19]
    threshold = (min(150, round(float(np.percentile(rank_background, 75)) * .8))
                 if rank_background.size else 0)
    groups=text_groups(gray,x,y,threshold=threshold)
    if len(groups)<3:
        return {**box,'name':None,'suit':None,'rank':None,'status':'UNKNOWN',
                'identity_status':'UNREAD','name_error':None,'name_margin':None,
                'name_groups':0,'alternatives':[]}
    rank_mask=glyph_mask(gray[groups[0][0]:groups[0][1]+1,x+4:x+20],threshold)
    rank_rows=sorted((error(rank_mask,variants),text) for text,variants in rank_atlas().items())
    rank_error,rank_text=rank_rows[0]
    rank_margin=rank_rows[1][0]-rank_error
    rank={'A':1,'J':11,'Q':12,'K':13}.get(rank_text)
    if rank is None:rank=int(rank_text)
    # The rank/suit windows follow their own glyph groups: the card fan moves the
    # whole column up or down a few pixels when a card is raised or selected.
    suit_mask=glyph_mask(gray[groups[1][0]:groups[1][1]+1,x+4:x+20],threshold)
    suit_rows=sorted((error(suit_mask,masks),suit) for suit,masks in suit_templates.items())
    suit_error,suit=suit_rows[0]
    suit_margin=suit_rows[1][0]-suit_error
    run=[]
    for group in groups[2:]:
        # Equipment overlays and artwork can add a separate text line
        # near the foot of the card. The vertical title is contiguous.
        if run and group[0]-run[-1][1]>=16:
            break
        run.append(group)
    if len(run)>6:run=run[:6]
    observed={}
    for length in range(1,len(run)+1):
        observed[length]=[glyph_mask(gray[run[-length+i][0]:run[-length+i][1]+1,x+5:x+23],threshold)
                          for i in range(length)]
    prior=set(catalogue().get((suit,rank),()))
    pool=sorted(name for name in all_names() if len(name) in observed)
    preferred=[name for name in pool if name in prior]
    if preferred:pool=preferred
    glyph_cache={}

    def _glyph_options(group):
        key=(group[0],group[1])
        if key not in glyph_cache:
            glyph_cache[key]=[glyph_mask(gray[group[0]+dy:group[1]+1+dy,x+5+dx:x+23+dx],threshold)
                              for dx in (0,2,4) for dy in (0,-2,2)]
        return glyph_cache[key]

    def score_name(name):
        masks=observed.get(len(name))
        if not masks:return None
        cost=sum(error(mask,atlas()[ch]) for mask,ch in zip(masks,name))/len(name)
        # The number of printed name glyphs is reliable; prefer names whose
        # length matches the observed groups over a different-length reading
        # that reuses only the last glyph (e.g. 杀 instead of 雷杀).
        return cost+(.04 if len(name)!=len(run) else 0)

    def rank_pool(names):
        rows=[]
        for name in names:
            value=score_name(name)
            if value is not None:rows.append((value,name))
        rows.sort()
        return rows

    rows=rank_pool(pool)
    if (not rows or rows[0][0]>=.20 or (len(rows)>1 and rows[1][0]-rows[0][0]<=.02)) and preferred:
        # The world-model pair may be wrong if the suit sprite was misread.
        rows=rank_pool([name for name in all_names() if len(name) in observed])
    name_error,name=rows[0] if rows else (1.0,None)
    margin=rows[1][0]-name_error if len(rows)>1 else 1.0
    accepted=bool(name and name_error<.24 and
                  (margin>.025 or (len(name)==len(run)>=2 and name_error<.22)))
    if (not accepted and name and len(run)==1 and len(prior)<=3
            and name_error<.26 and margin>=.05):
        # One-glyph titles (酒/杀/闪/桃) carry a little more atlas error, but a
        # clear margin over the other printed cards is still positive evidence.
        accepted=True
    if not accepted and name and len(run)==1 and len(prior)<=3:
        # In a tight fan a one-glyph title can sit a few pixels off the fixed
        # window.  Re-check only this candidate with neighbouring windows so a
        # multi-glyph title's ranking is never disturbed.
        shifted=min(error(mask,atlas()[name]) for mask in _glyph_options(run[-1]))
        clear=(shifted<.24 and rows[1][0]-shifted>=.05) if len(rows)>1 else shifted<.2
        if clear:
            name_error=shifted
            accepted=True
    if (spaced and not accepted and name in prior and len(name)==len(run)
            and name_error<=.275 and margin>=.034
            and rank_error<=.18 and rank_margin>=.07
            and suit_error<=.10 and suit_margin>=.026):
        accepted=True
    if (spaced and not accepted and len(run)>=3 and rank_error<=.20
            and suit_error<=.12 and rank_margin>.03 and suit_margin>.03):
        # A printed weapon range can be joined to the name column. Accept
        # the title prefix only if its glyphs and the independently read
        # suit/rank agree with a printed card.
        from 世界模型.card_models import rule_for
        title=run[:-1]
        weapon_names=[candidate for candidate in prior if len(candidate)==len(title)
                      and any(effect.get('slot')=='weapon' for effect in rule_for(candidate)['effects'])]
        masks=[glyph_mask(gray[start:end+1,x+5:x+23],threshold) for start,end in title]
        weapon_rows=sorted((sum(error(mask,atlas()[ch]) for mask,ch in zip(masks,candidate))
                            / len(title),candidate) for candidate in weapon_names)
        if weapon_rows:
            cost,candidate=weapon_rows[0]
            gap=min((weapon_rows[1][0]-cost if len(weapon_rows)>1 else 1),name_error-cost)
            if cost<=.24 and gap>=.04:
                name_error,name,margin,run=cost,candidate,gap,title
                rows=weapon_rows
                accepted=True
    name_groups=len(run)
    if ((not accepted or name=='古锭刀') and (suit,rank)==('club',13)
            and rank_error<.19 and suit_error<.12):
        printed=_borrow_sword_match(gray,x,y)
        if printed>=.85:
            accepted=True
            name='借刀杀人'
            name_error,margin=1-printed,printed-.65
            rows=[(name_error,name)]
            name_groups=4
    if name=='古锭刀' and (suit,rank)!=('spade',1):
        accepted=False
    identity='CONSISTENT'
    if accepted:
        positions=name_positions().get(name,())
        if not positions:
            identity='OUTSIDE_WORLD_MODEL'
        elif (suit,rank) not in positions:
            suit_cost={row[1]:row[0] for row in suit_rows}
            suit,rank=min(positions,key=lambda p:suit_cost.get(p[0],1.0)+abs(p[1]-rank)*.01)
            identity='CORRECTED_BY_WORLD_MODEL'
    return {**box,'name':name if accepted else None,'suit':suit,'rank':rank,
            'status':'RECOGNIZED' if accepted else 'UNKNOWN',
            'identity_status':identity if accepted else 'UNREAD',
            'rank_error':round(rank_error,4),'suit_error':round(suit_error,4),
            'rank_margin':round(rank_margin,4),'suit_margin':round(suit_margin,4),
            'name_error':round(name_error,4),'name_margin':round(margin,4),
            'name_groups':name_groups,'world_candidates':sorted(prior),
            'alternatives':[{'name':n,'error':round(e,4)} for e,n in rows[:3]]}


def read_face(gray, box, suit_templates):
    x,y=box['left'],box['top']
    key=(hash(gray[y:y+104,x:x+36].tobytes()),x,y)
    cached=_FACE_CACHE.get(key)
    if cached is not None:return {**cached,**box}
    if y>=660:
        result=_read_face_column(gray,box,suit_templates)
        if len(_FACE_CACHE)>512:_FACE_CACHE.clear()
        _FACE_CACHE[key]=result
        return {**result,**box}
    legacy=y<660
    if legacy:
        name_x,groups,invert=5,[],False
    else:
        name_x,groups,invert=name_strip(gray,x,y)
    expected_len=max(1,len(groups)-2)
    ranks=[]
    for dx in (-1,0,1):
        mask=rank_mask(gray,x+dx,y,invert if not legacy else False)
        ranks.extend((error(mask,variants),text) for text,variants in rank_atlas().items())
    rank_rows=sorted((min(e for e,t in ranks if t==text),text) for text in rank_atlas())
    rank_error,rank_text=rank_rows[0]
    rank_margin=rank_rows[1][0]-rank_error
    rank={'A':1,'J':11,'Q':12,'K':13}.get(rank_text)
    if rank is None:rank=int(rank_text)
    suit_rows=[]
    for suit,masks in suit_templates.items():
        def suit_cost(dy,dx):
            if legacy:
                patch=gray[y+dy:y+dy+16,x+dx+5:x+dx+22]
            else:
                patch=gray[y+dy:y+dy+22,x+dx+3:x+dx+27]
                if invert:patch=255-patch
            return error(glyph_mask(patch),masks)
        if legacy:
            best=min(suit_cost(dy,dx) for dy in (18,19,20,21,22) for dx in (-1,0,1))
        else:
            best=min(suit_cost(dy,dx) for dy in range(17,27) for dx in range(-2,3))
        suit_rows.append((best,suit))
    suit_rows.sort()
    suit_error,suit=suit_rows[0]
    suit_margin=suit_rows[1][0]-suit_error
    prior=set(catalogue().get((suit,rank),()))

    observed_by_len={}
    for length in range(1,min(8,len(groups))+1):
        observed_by_len[length]=[
            glyph_mask(gray[groups[-length+i][0]:groups[-length+i][1]+1,
                            x+name_x:x+name_x+24])
            for i in range(length)]

    def score_name(name):
        masks=observed_by_len.get(len(name))
        if masks:
            costs=[error(mask,atlas()[ch]) for mask,ch in zip(masks,name)]
            penalty=.05 if len(name)+2<len(groups) else 0
            return sum(costs)/len(costs)+penalty
        best=1.0
        for pitch in (13.0,13.5,14.0):
            costs=[]
            for index,ch in enumerate(name):
                top=groups[0][0]+round(index*pitch)
                patch=gray[top:top+15,x+name_x:x+name_x+24]
                if invert:patch=255-patch
                costs.append(error(glyph_mask(patch),atlas()[ch]))
            best=min(best,sum(costs)/len(costs))
        return best

    if y<660:
        rows,name_error,name,margin=legacy_names(gray,x,y,prior)
    else:
        prior_names=[name for name in sorted(prior) if len(name)==expected_len] or sorted(prior)
        rows=[(score_name(name),name) for name in prior_names]
        rows.sort()
        prior_best=rows[0][0] if rows else 1.0
        prior_margin=(rows[1][0]-rows[0][0]) if len(rows)>1 else 1.0
        if prior_best>=.20 or prior_margin<=.03:
            pool=[name for name in all_names() if len(name)==expected_len] or all_names()
            penalty=0 if suit_margin<=.03 else .03
            rows=[(score_name(name)+(0 if name in prior else penalty),name) for name in pool]
            rows.sort()
        name_error,name=rows[0] if rows else (1.0,None)
        margin=rows[1][0]-name_error if len(rows)>1 else 1.0
    accepted=bool(name and name_error<.24 and margin>(.035 if y<660 else .03))
    identity='CONSISTENT'
    if accepted and name not in prior:
        positions=name_positions().get(name,())
        if len(positions)==1:
            suit,rank=positions[0]
            identity='CORRECTED_BY_WORLD_MODEL'
        else:
            identity='CONFLICT'
    result={**box,'name':name if accepted else None,'suit':suit,'rank':rank,
            'status':'RECOGNIZED' if accepted else 'UNKNOWN',
            'identity_status':identity if accepted else 'UNREAD',
            'rank_error':round(rank_error,4),'suit_error':round(suit_error,4),
            'rank_margin':round(rank_margin,4),'suit_margin':round(suit_margin,4),
            'name_error':round(name_error,4),'name_margin':round(margin,4),
            'name_x':name_x,'name_groups':len(groups),'name_light':invert,
            'alternatives':[{'name':n,'error':round(e,4)} for e,n in rows[:3]]}
    if len(_FACE_CACHE)>512:_FACE_CACHE.clear()
    _FACE_CACHE[key]=result
    return result


def suit_bank(profile_path):
    profile=json.loads(Path(profile_path).read_text(encoding='utf-8'))
    result={}
    for suit,path in profile['suit_templates'].items():
        data=np.frombuffer((Path(profile_path).parent/path).read_bytes(),np.uint8)
        result[suit]=np.stack([glyph_mask(reading_gray(cv2.imdecode(data,cv2.IMREAD_COLOR)))])
    empirical=Path(profile_path).parent/'suits.npz'
    if empirical.exists():
        with np.load(empirical,allow_pickle=False) as data:
            for suit in data.files:result[suit]=np.concatenate((result[suit],data[suit]))
    return result


_HAND_CACHE={}


def _raised_outlines(image):
    if image.ndim!=3:
        return []
    hsv=cv2.cvtColor(image[642:656,:302],cv2.COLOR_BGR2HSV)
    gold=(hsv[:,:,0]>=13)&(hsv[:,:,0]<=35)&(hsv[:,:,1]>=80)&(hsv[:,:,2]>=195)
    outlines=[]
    for row in range(len(gold)-1):
        xs=np.flatnonzero(gold[row] & gold[row+1])
        for run in np.split(xs,np.flatnonzero(np.diff(xs)>2)+1):
            if len(run)>=24:
                outlines.append((int(run[0])-3,row+645))
    raised=[]
    for x,top in outlines:
        if not any(abs(other-x)<=8 and abs(y-top)<=6 for other,y in raised):
            raised.append((x,top))
    return raised


def _raised_hand_boxes(gray, boxes, raised):
    if not raised:
        return boxes
    aligned = [dict(box) for box in boxes]
    for x,y in raised:
        nearest=min(aligned,key=lambda b:abs(b['left']-x),default=None)
        if nearest and abs(nearest['left']-x)<=10:
            nearest.update(top=y,center=[nearest['left']+10,y+65],raised=True)
            continue
        if aligned and (x>=aligned[0]['left'] or x<7 or x>24):
            continue
        if aligned and not 18<=aligned[0]['left']-x<=105:
            continue
        aligned.insert(0,{'left':x,'top':y,'center':[x+10,y+65],'raised':True})
    if not any(box.get('raised') for box in aligned):
        return boxes
    for box in aligned:
        box['independent_top']=True
        if box.get('raised'):
            continue
        x=box['left']
        patch = gray[657:671,x+5:x+23].mean(axis=1)
        y=659+int(np.argmax(patch[2:]-patch[:-2]))
        box.update(top=y,center=[x+10,y+65])
    return aligned


@lru_cache(maxsize=1)
def _equipped_preview_template():
    path=PROFILE_DIR / 'equipped_preview_badge.png'
    return cv2.imdecode(np.frombuffer(path.read_bytes(),np.uint8),cv2.IMREAD_GRAYSCALE)


def is_equipped_preview(gray,card):
    x,y=card['left'],card['top']
    region=gray[y+82:y+113,x+15:x+78]
    template=_equipped_preview_template()
    if region.shape[0]<template.shape[0] or region.shape[1]<template.shape[1]:
        return False
    return float(cv2.matchTemplate(region,template,cv2.TM_CCOEFF_NORMED).max())>=.86


def _row_boxes_after_raised(gray, raised_x, max_count=6):
    """选中牌抬起时：在它右侧独立拟合手牌行（不把抬起牌算进行）。"""
    area=gray[637:766,10:360]
    lines=cv2.HoughLinesP(cv2.Canny(area,60,140),1,np.pi/180,
                          threshold=30,minLineLength=40,maxLineGap=10)
    if lines is None:
        return []
    xs=sorted(set(int(round((x1+x2)/2))+10 for x1,y1,x2,y2 in lines[:,0]
                  if abs(int(x1)-int(x2))<=4))
    candidates=[x for x in xs if x>=raised_x+38]
    if not candidates:
        return []
    best=None
    for first in candidates[:8]:
        for count in range(1,max_count+1):
            if count==1:
                steps=(0,)
            else:
                steps=np.arange(30,85,1.0)
            for step in steps:
                positions=[first+i*step for i in range(count)]
                if positions[-1]>330:
                    continue
                distances=[min(abs(x-position) for x in xs) for position in positions]
                if max(distances)>4:
                    continue
                score=count*5-sum(distances)
                if best is None or score>best[0]:
                    best=(score,positions)
    if not best:
        return []
    top=660
    return [{'left':round(position),'top':top,
             'center':[round(position)+10,top+65]} for position in best[1]]


def read_hand(gray, profile_path, *, expected_count=None):
    # Face reading uses chroma (especially red suits), plus glyph pixels below
    # the edge detector's search band. Cache the original observation area.
    band=gray[637:,10:]
    key=(hash(band.tobytes()),tuple(band.shape),Path(profile_path).resolve(),expected_count)
    cached=_HAND_CACHE.get(key)
    if cached is not None:return [dict(card) for card in cached]
    geometry=gray if gray.ndim==2 else cv2.cvtColor(gray,cv2.COLOR_BGR2GRAY)
    bank=suit_bank(profile_path)
    clean=reading_gray(gray)
    boxes=detect_hand(geometry)
    if expected_count==1:
        spaced=_spaced_hand(geometry)
        if len(spaced)==1:
            # Require independent visual evidence before preferring a single face.
            boxes=spaced
    raised=_raised_outlines(gray)
    if (isinstance(expected_count,int) and 1<=expected_count<=12
            and len(boxes)!=expected_count):
        candidate=_detect_fan(geometry,highlighted=raised,expected_count=expected_count)
        if len(candidate)==expected_count:
            boxes=candidate
    boxes=_raised_hand_boxes(geometry,boxes,raised)
    if (raised and isinstance(expected_count,int)
            and len(boxes)<expected_count):
        raised_x=min(x for x,_ in raised)
        row_boxes=_row_boxes_after_raised(geometry,raised_x)
        if row_boxes and len(row_boxes)+1<=(expected_count+1):
            kept=[box for box in boxes if box.get('raised')][:1]
            if not kept:
                kept=[{'left':raised_x,'top':min(y for _,y in raised),
                       'center':[raised_x+10,min(y for _,y in raised)+65],
                       'raised':True}]
            boxes=kept+row_boxes
    result=[]
    for index,box in enumerate(boxes):
        gap=boxes[index+1]['left']-box['left'] if index+1<len(boxes) else None
        if gap is not None and 'visible_width' not in box:
            box['visible_width']=gap
        if gap is not None:
            box['center']=[box['left']+min(10,gap//2),box['center'][1]]
        if gap is not None and gap<24:
            # The neighbour covers part of the printed name column. Its text
            # must not contribute to this card's identity or legal actions.
            result.append({**box,'name':None,'rank':None,'suit':None,'status':'UNKNOWN',
                           'identity_status':'OCCLUDED','alternatives':[]})
        elif box.get('layout')=='SPACED' or box.get('independent_top'):
            result.append(_read_spaced_face(clean,box,bank))
        else:
            result.append(read_face(clean,box,bank))
    if len(_HAND_CACHE)>64:_HAND_CACHE.clear()
    _HAND_CACHE[key]=result
    return [dict(card) for card in result]

@lru_cache(maxsize=1)
def card_name_catalog():
    """全部中文牌名（来自规则资产 cards.json 的 name_zh）。"""
    from sgs_core.paths import PROJECT_ROOT
    import json
    path = PROJECT_ROOT / '规则资产' / 'cards.json'
    names = set()
    try:
        data = json.loads(path.read_text(encoding='utf-8'))
        for item in (data.get('items') or {}).values():
            name = str(item.get('name_zh') or '').strip()
            if 1 <= len(name) <= 5:
                names.add(name)
    except Exception:
        pass
    return sorted(names)


def recognize_card_name_ocr(image, card):
    """模板匹配失败的手牌：用 RapidOCR 读牌名（竖排/UI 字体），唯一匹配才返回。

    改进：裁剪到可见宽度（至少 32px）；OCR 文本去掉点数前缀；允许 1 个字符
    的 OCR 误差（借→偕、戟→载），并用“花色+点数”的牌库候选做约束。
    """
    if image is None or not isinstance(card, dict):
        return None
    try:
        import cv2, difflib
        from sgs_core.vision.rapid_text import read_texts
    except Exception:
        return None
    left = int(card.get('left') or 0)
    top = int(card.get('top') or 0)
    visible = int(card.get('visible_width') or card.get('width') or 40)
    widths = []
    for extra in (0, 2, 4, 6):
        value = max(32, min(52, visible + extra))
        if value not in widths:
            widths.append(value)
    texts = []
    try:
        for width in widths:
            crop = image[max(0, top):top + 100, max(0, left):left + width]
            if crop.size == 0:
                continue
            variants = [crop, cv2.rotate(crop, cv2.ROTATE_90_CLOCKWISE)]
            for sample in variants:
                for scale in (4.0, 5.0):
                    big = cv2.resize(sample, None, fx=scale, fy=scale,
                                     interpolation=cv2.INTER_CUBIC)
                    for row in read_texts(big):
                        texts.append((str(row.get('text') or ''),
                                      float(row.get('score') or 0)))
    except Exception:
        return None
    # 候选先用“花色+点数”缩小，再退回全部牌名
    candidates = None
    try:
        suit = card.get('suit'); rank = card.get('rank')
        if suit is not None and rank is not None:
            prior = catalogue().get((suit, rank), ())
            if prior:
                candidates = sorted(prior)
    except Exception:
        candidates = None
    if candidates is None:
        candidates = card_name_catalog()
    names = candidates

    def normalize(text):
        compact = ''.join(ch for ch in text if ch.isalnum() or '一' <= ch <= '鿿')
        # 去掉 OCR 带出的点数/花色前缀
        while compact and (compact[0].isdigit() or compact[0] in 'AJQK'):
            compact = compact[1:]
        return compact

    best = None
    for text, score in texts:
        compact = normalize(text)
        if not compact or score < 0.35:
            continue
        for name in names:
            if name == compact:
                weight = 3.0 + score
            elif len(name) >= 2 and name in compact:
                weight = 2.0 + score + 0.01 * len(name)
            else:
                ratio = difflib.SequenceMatcher(None, name, compact).ratio()
                if ratio < 0.45 or abs(len(name) - len(compact)) > 2:
                    continue
                # OCR 把“雷”读成“雪/需”很常见；长度一致优先，避免把“雷杀”读成“杀”
                weight = (ratio + 0.5 * score
                          - 0.35 * abs(len(name) - len(compact)))
            if best is None or weight > best[0]:
                best = (weight, name, score)
    return best[1] if best else None


