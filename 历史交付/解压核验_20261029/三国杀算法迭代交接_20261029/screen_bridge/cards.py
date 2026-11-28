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

ROOT = Path(__file__).resolve().parents[1]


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
    from world_model import GameWorld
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
    empirical=ROOT/'screen_bridge/profiles/wechat_431/glyphs.npz'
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
    empirical=ROOT/'screen_bridge/profiles/wechat_431/ranks.npz'
    if empirical.exists():
        with np.load(empirical,allow_pickle=False) as data:
            for text in data.files:bank[text]=np.concatenate((bank[text],data[text]))
    return bank


def error(observed, variants):
    if observed is None:
        return 1.0
    return float(np.min(np.mean((variants-observed)**2, axis=(1,2))))


def rank_mask(gray,x,y):
    crop=gray[y:y+24,x+5:x+22]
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


def detect_hand(gray):
    """Fit a regular overlapping card fan to observed long vertical borders."""
    area=gray[637:766,15:298]
    lines=cv2.HoughLinesP(cv2.Canny(area,70,150),1,np.pi/180,threshold=35,minLineLength=55,maxLineGap=8)
    if lines is None:return []
    borders=[]
    for x1,y1,x2,y2 in lines[:,0]:
        if abs(int(x1)-int(x2))<=2:
            borders.append((int(round((x1+x2)/2))+15,min(int(y1),int(y2))+637))
    xs=sorted(set(x for x,y in borders)); fits=[]
    for first in xs:
        if first>min(xs)+3:continue
        for last in xs:
            if last<max(xs)-3:continue
            span=last-first
            if span<78 or first>120:continue
            for count in range(1,11):
                step=(span-85)/(count-1) if count>1 else 0
                if count==1 and not 80<=span<=90 or count>1 and not 20<=step<=80:continue
                positions=[first+i*step for i in range(count)]
                distances=[min(abs(x-p) for x in xs) for p in positions]
                if max(distances)>3:continue
                unexplained=sum(first+4<x<last-5 and min(abs(x-p) for p in positions)>5 for x in xs)
                score=count*4-sum(distances)-unexplained*1.5
                fits.append((score,positions))
    if not fits:return []
    _,positions=max(fits,key=lambda item:item[0])
    result=[]
    common_top=min(y for x,y in borders if any(abs(x-p)<=3 for p in positions))-1
    for position in positions:
        near=[(abs(x-position),x,y) for x,y in borders if abs(x-position)<=3]
        _,x,y=min(near)
        result.append({'left':round(position),'top':common_top,'center':[round(position)+10,common_top+65]})
    return result


def read_face(gray, box, suit_templates):
    x,y=box['left'],box['top']
    ranks=[]
    for dx in (-1,0,1):
        mask=rank_mask(gray,x+dx,y)
        ranks.extend((error(mask,variants),text) for text,variants in rank_atlas().items())
    rank_rows=sorted((min(e for e,t in ranks if t==text),text) for text in rank_atlas())
    rank_error,rank_text=rank_rows[0]
    rank_margin=rank_rows[1][0]-rank_error
    rank={'A':1,'J':11,'Q':12,'K':13}.get(rank_text)
    if rank is None:rank=int(rank_text)
    suit_rows=[]
    for suit,masks in suit_templates.items():
        best=min(error(glyph_mask(gray[y+dy:y+dy+16,x+dx+5:x+dx+22]),masks)
                 for dy in (18,19,20,21,22) for dx in (-1,0,1))
        suit_rows.append((best,suit))
    suit_rows.sort()
    suit_error,suit=suit_rows[0]
    suit_margin=suit_rows[1][0]-suit_error
    names=sorted(catalogue().get((suit,rank),()))
    rows=[]
    for name in names:
        best=1.0
        for start in (32,33,34,35,36):
            for pitch in (13.0,13.5,14.0):
                costs=[]
                for index,ch in enumerate(name):
                    top=y+start+round(index*pitch)
                    observed=glyph_mask(gray[top:top+15,x+5:x+21])
                    costs.append(error(observed,atlas()[ch]))
                # Extra glyphs below a short name make a short-name hypothesis suspect.
                tail_start=y+start+round(len(name)*pitch)+1
                tail=gray[tail_start:min(y+89,tail_start+14),x+5:x+20]
                extra=.12 if tail.size and np.count_nonzero(tail<90)>12 else 0
                best=min(best,sum(costs)/len(costs)+extra)
        rows.append((best,name))
    rows.sort()
    margin=rows[1][0]-rows[0][0] if len(rows)>1 else 1.0
    accepted=bool(rows and rows[0][0]<.24 and margin>.035 and rank_error<.23 and rank_margin>.025
                  and suit_error<.20 and suit_margin>.025)
    return {**box,'name':rows[0][1] if accepted else None,'suit':suit,'rank':rank,
            'status':'RECOGNIZED' if accepted else 'UNKNOWN',
            'rank_error':round(rank_error,4),'suit_error':round(suit_error,4),
            'rank_margin':round(rank_margin,4),'suit_margin':round(suit_margin,4),
            'name_margin':round(margin,4),'alternatives':[{'name':n,'error':round(e,4)} for e,n in rows]}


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


def read_hand(gray, profile_path):
    bank=suit_bank(profile_path)
    geometry=gray if gray.ndim==2 else cv2.cvtColor(gray,cv2.COLOR_BGR2GRAY)
    clean=reading_gray(gray)
    return [read_face(clean,box,bank) for box in detect_hand(geometry)]
