"""Read explicit labels from the visible portrait status layer."""
from functools import lru_cache
from pathlib import Path
import re
import time

import cv2
import numpy as np

from 世界模型.card_models import registry
from .cards import _read_spaced_face, name_positions, reading_gray, suit_bank
from .local_ocr import recognize_regions, _winsdk_regions
from .portrait_names import _ink


STATUS_TEXT = {'TOP':(181,205,267,265),'LEFT':(29,394,119,462),
               'RIGHT':(333,394,419,462),'SELF':(334,691,422,771)}


@lru_cache(maxsize=1)
def _names():
    equipment,judgments={},set()
    for name,rule in registry().items():
        for effect in rule['effects']:
            if effect.get('op')=='EQUIP':
                equipment[name]=effect['slot']
            if effect.get('to')=='TARGET_JUDGE':
                judgments.add(name)
    return equipment,judgments


def _chinese_runs(text):
    return re.findall(r'[\u3400-\u9fff]{2,}', text)


# The status layer prints the short title used on the card face.  These are
# deterministic abbreviations of printed names, not fuzzy guesses.
EQUIPMENT_ALIASES = {
    '诸葛连弩': ('连弩',), '青龙偃月刀': ('青龙刀',), '丈八蛇矛': ('丈八',),
    '麒麟弓': ('麒麟',), '贯石斧': ('贯石',), '方天画戟': ('方天',),
    '寒冰剑': ('寒冰',), '古锭刀': ('古锭',), '青釭剑': ('青釭',),
    '雌雄双股剑': ('雌雄',), '仁王盾': ('仁王',), '八卦阵': ('八卦',),
    '白银狮子': ('白银',), '藤甲': ('藤甲',), '的卢': ('的卢',),
    '赤兔': ('赤兔',), '大宛': ('大宛',), '紫骍': ('紫骍',),
    '骅骝': ('骅骝',), '绝影': ('绝影',), '爪黄飞电': ('爪黄',),
}


def _match_rule(run, names):
    """Known name behind one OCR run, tolerating a dropped or extra glyph."""
    for name in names:
        if name in run:
            return name
    for name, aliases in EQUIPMENT_ALIASES.items():
        if name not in names:
            continue
        if any(alias in run for alias in aliases):
            return name
    for name in names:
        if len(run) >= 2 and len(run) >= 0.6 * len(name):
            remaining = iter(name)
            if all(char in remaining for char in run):
                return name
    return None


def parse_status_text(text):
    equipment_names,judgment_names=_names()
    fields={}
    compact=re.sub(r'\s+','',text)
    armor=re.search(r'护甲[:：×xX]?(\d{1,2})(?!\d)',compact)
    if armor:
        fields['armor']=int(armor.group(1))
    rows=[re.sub(r'\s+','',line) for line in text.splitlines()]
    for row in rows:
        label,sep,value=row.replace('：',':').partition(':')
        if sep and label=='判定':
            names=[name for name in re.split('[、,，]',value) if name in judgment_names]
            if names:
                fields.setdefault('judge_zone',[])
                for name in names:
                    fields['judge_zone'].append({'name':name})
        elif sep and label=='标记':
            marks=dict((name,int(count)) for name,count in re.findall(
                r'([\u3400-\u9fff]{1,6})[×xX](\d{1,2})(?!\d)',value))
            if marks:
                fields['marks']=marks
    # Portrait overlays print equipment / delayed-trick names as text rows.
    # Names are matched tolerantly because OCR regularly drops a glyph
    # (朱雀扇 for 朱雀羽扇, 古刀 for 古锭刀).
    gear=[];judge=[]
    for row in rows:
        matched=False
        for run in _chinese_runs(row):
            name=_match_rule(run,equipment_names)
            if name:
                if name not in {item['name'] for item in gear}:
                    gear.append({'name':name,'slot':equipment_names[name]})
                matched=True
                continue
            name=_match_rule(run,judgment_names)
            if name:
                if name not in {item['name'] for item in judge}:
                    judge.append({'name':name})
                matched=True
        if matched:
            continue
        mark_label,mark_sep,mark_value=row.replace('：',':').partition(':')
        if not mark_sep or mark_label in ('护甲','判定','标记'):
            continue
        # A colon row like "暴怒:5" is a mark; equipment rows carry no colon.
        count=re.search(r'(\d{1,2})',mark_value)
        runs=_chinese_runs(mark_label)
        if count and runs and len(runs[-1])<=4:
            fields.setdefault('marks',{})[runs[-1]]=int(count.group(1))
    if gear:
        fields['equipment']=gear
    if judge:
        fields['judge_zone']=judge
    return fields


@lru_cache(maxsize=1)
def _suit_icons():
    path=Path(__file__).parent/'profiles/wechat_431/equipment_suit_icons.npz'
    with np.load(path,allow_pickle=False) as bank:
        return {name:bank[name] for name in bank.files}


def _icon_suit(image,x,y):
    crop=cv2.cvtColor(image[y-10:y+11,x-2:x+17],cv2.COLOR_BGR2GRAY)
    scores=sorted(((float(cv2.matchTemplate(crop,glyph,cv2.TM_CCOEFF_NORMED).max()),suit)
                   for suit,glyph in _suit_icons().items()),reverse=True)
    best,suit=scores[0]
    return suit if best>=.78 and best-scores[1][0]>=.12 else None


def _equipment_faces(image,role,lines,equipment):
    x=STATUS_TEXT[role][0]
    labels={'♠':'spade','♣':'club','♥':'heart','♦':'diamond'}
    for row in equipment:
        name=row['name']
        positions=name_positions().get(name,())
        possible={suit for suit,_ in positions}
        visible=set()
        for line in lines:
            text=re.sub(r'\s+','',line['text'])
            if name not in text:
                continue
            prefix=text.split(name,1)[0]
            suit=next((label for symbol,label in labels.items() if symbol in prefix),None)
            if suit is None and line['words']:
                ys=[word['y']+word['height']/2 for word in line['words']]
                suit=_icon_suit(image,x,round(float(np.median(ys))))
            if suit in possible:
                visible.add(suit)
        if len(visible)==1:
            row['suit']=next(iter(visible))
            row['suit_source']='SCREEN_SYMBOL'
        elif len(possible)==1:
            row['suit']=next(iter(possible))
            row['suit_source']='CATALOG_UNIQUE'
        if row.get('suit'):
            ranks={rank for suit,rank in positions if suit==row['suit']}
            if len(ranks)==1:
                row['rank']=next(iter(ranks))


@lru_cache(maxsize=1)
def _equipment_rows():
    path=Path(__file__).parent/'profiles/wechat_431/equipment_rows.npz'
    with np.load(path,allow_pickle=False) as bank:
        return {name:bank[name] for name in bank.files}


def _equipment_roi(image, role, pad=12):
    """Card-foot area that holds the printed equipment rows."""
    x1,y1,x2,y2=STATUS_TEXT[role]
    height,width=image.shape[:2]
    return image[max(0,y1-pad):min(height,y2+pad),
                 max(0,x1-pad):min(width,x2+pad)]


def _visible_equipment_rows(image,role):
    equipment,_=_names()
    x1,y1,_,_=STATUS_TEXT[role]
    ox,oy=max(0,x1-12),max(0,y1-12)
    ink=_ink(_equipment_roi(image,role))
    found={}
    for variant,template in _equipment_rows().items():
        name,*printed=variant.split('|')
        if template.shape[0]>ink.shape[0] or template.shape[1]>ink.shape[1]:
            continue
        scores=cv2.matchTemplate(ink,template,cv2.TM_CCOEFF_NORMED)
        _,score,_,point=cv2.minMaxLoc(scores)
        # The row is drawn at the card's own left edge, which differs per seat
        # and moves when the portrait is raised; do not require a fixed offset.
        if score<.80:
            continue
        slot=equipment[name]
        entry={'name':name,'slot':slot,'source':'SCREEN_ROW_TEMPLATE',
               'at':[ox+int(point[0]),oy+int(point[1])]}
        positions=name_positions().get(name,())
        if printed and (printed[0],int(printed[1])) in positions:
            entry.update(suit=printed[0],rank=int(printed[1]),suit_source='SCREEN_ROW_TEMPLATE')
        elif len(positions)==1:
            entry['suit'],entry['rank']=positions[0]
            entry['suit_source']='CATALOG_UNIQUE'
        found.setdefault(slot,[]).append((score,entry))
    items=[]
    for candidates in found.values():
        candidates.sort(key=lambda row:row[0],reverse=True)
        score,entry=candidates[0]
        conflicts=[other for rating,other in candidates[1:] if score-rating<.09]
        if any(other['name']!=entry['name'] for other in conflicts):
            continue
        if any(other.get('suit')!=entry.get('suit') for other in conflicts):
            for key in ('suit','rank','suit_source'):
                entry.pop(key,None)
        items.append(entry)
    return items


PROFILE_DIR=Path(__file__).parent/'profiles/wechat_431'


def _load_templates(prefix):
    """Grayscale sprite templates named ``<prefix><game_name>.png``.

    The status layer paints compact badges (mount, judge marker) and label
    strips (mark counters) with fixed sprites. Character-level reading at
    10 px is unreliable, but the sprites themselves are pixel-stable, so a
    template bank gives an exact, evidence-backed reading.
    """
    result={}
    for path in sorted(PROFILE_DIR.glob(prefix+'*.png')):
        name=path.stem[len(prefix):]
        image=cv2.imdecode(np.frombuffer(path.read_bytes(),np.uint8),cv2.IMREAD_GRAYSCALE)
        if image is not None and name:
            result[name]=image
    return result


@lru_cache(maxsize=1)
def _mount_templates():
    # Mount badges sit on varying artwork; Canny edges keep only the sprite
    # outline so the same badge matches across different players/backgrounds.
    return {name:cv2.Canny(image,35,100).astype(np.float32)/255
            for name,image in _load_templates('mount_badge_').items()}


@lru_cache(maxsize=1)
def _judge_templates():
    return _load_templates('judge_badge_')


@lru_cache(maxsize=1)
def _mark_templates():
    return _load_templates('mark_label_')


def _template_peaks(scores, threshold, limit):
    """Non-maximum peaks of a correlate map above ``threshold``."""
    peaks=[]
    work=scores.copy()
    while len(peaks)<limit:
        _,score,_,point=cv2.minMaxLoc(work)
        if score<threshold:
            break
        peaks.append((float(score),point))
        x,y=point
        y1=max(0,y-6);y2=min(work.shape[0],y+7)
        x1=max(0,x-6);x2=min(work.shape[1],x+7)
        work[y1:y2,x1:x2]=-1
    return peaks


def _status_roi(image,role,pad=10):
    x1,y1,x2,y2=STATUS_TEXT[role]
    height,width=image.shape[:2]
    return image[max(0,y1-pad):min(height,y2+pad),
                 max(0,x1-pad):min(width,x2+pad)],max(0,x1-pad),max(0,y1-pad)


def _mount_rows(image,role):
    """Exact mounts from their status badges (the only place mounts appear)."""
    equipment,_=_names()
    roi,ox,oy=_status_roi(image,role)
    if roi.size==0:
        return []
    edge=cv2.Canny(cv2.cvtColor(roi,cv2.COLOR_BGR2GRAY),35,100).astype(np.float32)/255
    rows=[]
    for name,template in _mount_templates().items():
        if name not in equipment or template.shape[0]>edge.shape[0] or template.shape[1]>edge.shape[1]:
            continue
        scores=cv2.matchTemplate(edge,template,cv2.TM_CCOEFF_NORMED)
        for score,point in _template_peaks(scores,.86,2):
            rows.append({'name':name,'slot':equipment[name],
                         'source':'SCREEN_MOUNT_BADGE','score':round(score,3),
                         'at':[ox+point[0],oy+point[1]]})
    rows.sort(key=lambda row:row['score'],reverse=True)
    seen=set();unique=[]
    for row in rows:
        if row['name'] in seen:
            continue
        seen.add(row['name'])
        unique.append({key:value for key,value in row.items() if key!='score'})
    return unique


MOUNT_SLOTS=('defensive_mount','offensive_mount')


def _apply_mount_order(rows):
    """The game draws the defensive mount left of (above) the offensive one."""
    mounts=[row for row in rows if row.get('slot') in MOUNT_SLOTS]
    if len(mounts)<2:
        return rows
    points=[row.get('at') or [0,0] for row in mounts]
    horizontal=(abs(points[0][0]-points[1][0])>=abs(points[0][1]-points[1][1]))
    order=sorted(range(len(mounts)),
                 key=lambda i:(points[i][0] if horizontal else points[i][1],i))
    for rank,index in enumerate(order):
        slot=MOUNT_SLOTS[rank]
        if mounts[index].get('slot')!=slot:
            mounts[index]['slot']=slot
            mounts[index]['slot_source']='SCREEN_MOUNT_ORDER'
    return rows


EQUIPMENT_SLOTS=('weapon','armor','defensive_mount','offensive_mount','treasure')
SLOT_ZH={'weapon':'武器','armor':'防具','defensive_mount':'-1马',
         'offensive_mount':'+1马','treasure':'宝物'}
# Below this mean grey level the status layer is dimmed/covered by an
# animation or a popup; an absent equipment list then cannot be claimed.
DARK_MEAN=28.0


def _equipment_slots(equipment):
    """One explicit entry per printed equipment slot (missing stays None)."""
    slots={slot:None for slot in EQUIPMENT_SLOTS}
    for row in equipment or ():
        slot=row.get('slot')
        if slot in slots:
            slots[slot]=row.get('name')
    return slots


def _region_readability(image,rect):
    """READABLE unless the region is nearly black (fade/opaque animation)."""
    x1,y1,x2,y2=rect
    height,width=image.shape[:2]
    x1=max(0,min(width-1,int(x1)));x2=max(x1+2,min(width,int(x2)))
    y1=max(0,min(height-1,int(y1)));y2=max(y1+2,min(height,int(y2)))
    roi=image[y1:y2,x1:x2]
    if roi.size==0:
        return 'NO_STATUS_REGION'
    gray=cv2.cvtColor(roi,cv2.COLOR_BGR2GRAY)
    # A nearly black region (screen fade/covered by an opaque animation) has no
    # evidence; normal card art, even dark art, always keeps some bright pixels.
    if int(gray.max())<80:
        return 'DIM_OR_OCCLUDED'
    return 'READABLE'


def _status_readability(image,role):
    """Why the status text layer may be unreadable, without guessing contents.

    Equipment rows are printed as bright text over the card foot art, so
    normal dark artwork must still count as visible.
    """
    return _region_readability(image,STATUS_TEXT[role])


JUDGE_BANDS={'TOP':(140,225,290,300),'LEFT':(0,430,145,500),
             'RIGHT':(295,430,431,500),'SELF':(300,715,431,788)}
# Delayed tricks are painted as a magenta diamond with one glyph.  A glyph is
# only accepted when it is read exactly and maps to a delayed trick; an
# unreadable diamond is reported as unknown instead of guessed from position.
JUDGE_GLYPHS={'乐':'乐不思蜀','电':'闪电','兵':'兵粮寸断','粮':'兵粮寸断'}


def _magenta_diamonds(roi):
    """Diamond badges in a card-foot strip, independent of the artwork."""
    hsv=cv2.cvtColor(roi,cv2.COLOR_BGR2HSV)
    mask=((hsv[:,:,0]>=135)&(hsv[:,:,0]<=178)&
          (hsv[:,:,1]>=60)&(hsv[:,:,2]>=150)).astype(np.uint8)*255
    mask=cv2.morphologyEx(mask,cv2.MORPH_CLOSE,np.ones((3,3),np.uint8))
    contours,_=cv2.findContours(mask,cv2.RETR_EXTERNAL,cv2.CHAIN_APPROX_SIMPLE)
    boxes=[]
    for contour in contours:
        x,y,w,h=cv2.boundingRect(contour)
        if cv2.contourArea(contour)>=60 and 10<=w<=40 and 10<=h<=40:
            boxes.append((x,y,w,h))
    return boxes


def _badge_glyph(gray,box):
    x,y,w,h=box
    crop=gray[max(0,y-1):y+h+1,max(0,x-1):x+w+1]
    if crop.size==0:
        return None
    # Bright pink diamond, dark glyph: keep only the inner strokes.
    crop=cv2.threshold(crop,150,255,cv2.THRESH_BINARY_INV)[1]
    crop=cv2.resize(crop,None,fx=8,fy=8,interpolation=cv2.INTER_NEAREST)
    crop=cv2.copyMakeBorder(crop,24,24,24,24,cv2.BORDER_CONSTANT,value=255)
    try:
        row=_winsdk_regions({'badge':crop}).get('badge',{})
        text=row.get('compact_text') or row.get('text') or ''
    except Exception:
        text=''
    runs=[run for run in re.findall(r'[\u3400-\u9fff]',text)]
    return runs[0] if runs else None


def _judge_badges(image,role):
    """Delayed tricks already placed in this seat's judge zone."""
    _,delayed=_names()
    x1,y1,x2,y2=JUDGE_BANDS[role]
    height,width=image.shape[:2]
    roi=image[max(0,y1):min(height,y2),max(0,x1):min(width,x2)]
    if roi.size==0:
        return []
    gray=cv2.cvtColor(roi,cv2.COLOR_BGR2GRAY)
    rows=[]
    for name,template in _judge_templates().items():
        if name not in delayed or template.shape[0]>gray.shape[0] or template.shape[1]>gray.shape[1]:
            continue
        scores=cv2.matchTemplate(gray,template,cv2.TM_CCOEFF_NORMED)
        for score,point in _template_peaks(scores,.65,2):
            rows.append({'name':name,'source':'SCREEN_JUDGE_BADGE',
                         'at':[x1+point[0],y1+point[1]],'score':round(score,3)})
    for box in _magenta_diamonds(roi):
        bx,by,bw,bh=box
        if any(abs(row['at'][0]-(x1+bx))<12 and abs(row['at'][1]-(y1+by))<12
               for row in rows):
            continue
        glyph=_badge_glyph(gray,box)
        row={'source':'SCREEN_JUDGE_BADGE','at':[x1+bx,y1+by],'glyph':glyph}
        name=JUDGE_GLYPHS.get(glyph)
        if name in delayed:
            row['name']=name
        else:
            row.update(name=None,unknown=True)
        rows.append(row)
    rows.sort(key=lambda row:row.get('score',1.0),reverse=True)
    unique=[];seen=set()
    for row in rows:
        key=row.get('name') or f"unknown:{row['at'][0]//8}:{row['at'][1]//8}"
        if key in seen:
            continue
        seen.add(key)
        unique.append({k:value for k,value in row.items() if k not in ('score','at')})
    return unique


def _mark_rows(image,role):
    """Mark counters whose label strip is printed on the avatar."""
    roi,ox,oy=_status_roi(image,role)
    if roi.size==0:
        return {}
    gray=cv2.cvtColor(roi,cv2.COLOR_BGR2GRAY)
    found={}
    for name,template in _mark_templates().items():
        if template.shape[0]>gray.shape[0] or template.shape[1]>gray.shape[1]:
            continue
        scores=cv2.matchTemplate(gray,template,cv2.TM_CCOEFF_NORMED)
        _,score,_,point=cv2.minMaxLoc(scores)
        if score<.88:
            continue
        # The count is printed right of the label.  Only the whole strip at a
        # large upscale keeps enough shape for the OCR engine; the generic
        # region variants binarise the pale text away.
        x=ox+point[0];y=oy+point[1]
        x1=max(0,x-2);y1=max(0,y-2)
        x2=min(image.shape[1],x+template.shape[1]+22);y2=min(image.shape[0],y+template.shape[0]+2)
        strip=cv2.cvtColor(image[y1:y2,x1:x2],cv2.COLOR_BGR2GRAY)
        strip=cv2.resize(strip,None,fx=8,fy=8,interpolation=cv2.INTER_CUBIC)
        strip=cv2.copyMakeBorder(strip,20,20,20,20,cv2.BORDER_CONSTANT,value=255)
        try:
            row=_winsdk_regions({'mark_count':strip}).get('mark_count',{})
            text=row.get('compact_text') or row.get('text') or ''
        except Exception:
            text=''
        digits=''.join(char for char in text if char.isdigit())
        if digits:
            found[name]=int(digits[-2:] if len(digits)>2 else digits)
    return found


@lru_cache(maxsize=1)
def _judgment_panel_marker():
    path=Path(__file__).parent/'profiles/wechat_431/judgment_panel_marker.png'
    return cv2.imdecode(np.frombuffer(path.read_bytes(),np.uint8),cv2.IMREAD_GRAYSCALE)


@lru_cache(maxsize=1)
def _judgment_suits():
    return suit_bank(Path(__file__).parent/'profiles/wechat_431/profile.json')


def read_judgment_panel(image,gray,board,read_text,known=None):
    marker=_judgment_panel_marker()
    if float(cv2.matchTemplate(gray[296:398,112:144],marker,cv2.TM_CCOEFF_NORMED).max())<.87:
        return None
    regions={'judgment_title':{'rect':[157,249,275,278],'white_text':True},
             'judgment_outcome':{'rect':[247,283,418,355]},
             'judgment_actor':{'rect':[267,282,417,311]}}
    text=read_text(image,gray,regions)
    title=text.get('judgment_title','')
    _,delayed=_names()
    if title not in delayed and title not in ('八卦阵','洛神','铁骑','刚烈','雷击'):
        return {'panel_visible':True}
    outcome=text.get('judgment_actor','')+' '+text.get('judgment_outcome','')
    names={role:p.get('general_name') for role,p in board.items() if p.get('general_name')}
    for role,name in (known or {}).items():
        names.setdefault(role,name)
    actors=[role for role,name in names.items() if name and name in outcome]
    result={'panel_visible':True,'title':title,
            'source_kind':'DELAYED_CARD' if title in delayed else 'TRIGGERED_JUDGMENT',
            'seat_role':actors[0] if len(actors)==1 else None}
    face=_read_spaced_face(reading_gray(image),{'left':146,'top':295},_judgment_suits())
    if face.get('name'):
        result['result_card']={field:face[field] for field in ('name','suit','rank')}
    return result


@lru_cache(maxsize=1)
def _other_status_labels():
    path=Path(__file__).parent/'profiles/wechat_431/virtual_and_skill_labels.npz'
    with np.load(path,allow_pickle=False) as bank:
        return {key:bank[key] for key in bank.files}


@lru_cache(maxsize=1)
def _virtual_badge():
    path=Path(__file__).parent/'profiles/wechat_431/virtual_equipment_badge.png'
    return cv2.imdecode(np.frombuffer(path.read_bytes(),np.uint8),cv2.IMREAD_GRAYSCALE)


def _special_rows(image,role):
    x,y,x2,y2=STATUS_TEXT[role]
    ink=_ink(image[y:y2,x:x2])
    equipment,_=_names()
    fields={}
    for key,template in _other_status_labels().items():
        if template.shape[1]>ink.shape[1]:
            continue
        scores=cv2.matchTemplate(ink,template,cv2.TM_CCOEFF_NORMED)
        _,value,_,location=cv2.minMaxLoc(scores)
        if value<.82 or location[0]>8:
            continue
        if '|' in key:
            skill,card=key.split('|',1)
            fields.setdefault('skill_labels',[]).append({'skill':skill,'card':card})
        else:
            badge=_virtual_badge()
            row=y+location[1]
            crop=cv2.cvtColor(image[max(y,row-2):min(y2,row+22),x:x+31],cv2.COLOR_BGR2GRAY)
            if (crop.shape[0]>=badge.shape[0] and
                    float(cv2.matchTemplate(crop,badge,cv2.TM_CCOEFF_NORMED).max())>=.76):
                fields.setdefault('virtual_equipment',[]).append(
                    {'name':key,'slot':equipment[key],'source':'SCREEN_VIRTUAL_LABEL'})
    return fields


def _parse_virtual_rows(lines):
    equipment,_=_names()
    result=[]
    for line in lines:
        text=re.sub(r'\s+','',line)
        # The blue 虚拟 badge is often read as a lone 拟 (the first glyph is
        # dropped), so accept it at the start of a row.  A 拟 inside a longer
        # word is left alone.
        match=re.search(r'(?:虚拟|(?<![\u3400-\u9fff])拟)[:：]?([\u3400-\u9fff]+)',text)
        if not match:
            continue
        name={'青龙刀':'青龙偃月刀','连弩':'诸葛连弩'}.get(match.group(1),match.group(1))
        if name in equipment:
            result.append({'name':name,'slot':equipment[name],'source':'SCREEN_VIRTUAL_LABEL'})
    return result


@lru_cache(maxsize=1)
def _conversion_pattern():
    choices='|'.join(map(re.escape,sorted(registry(),key=len,reverse=True)))
    return re.compile(r'将(?:一张)?[【「]?('+choices+r')[】」]?(?:当作|转化为)[【「]?('+choices+r')')


def read_conversion_prompt(prompt):
    # An explicit material -> virtual card label is evidence of a prompt,
    # and does not establish that the conversion was executed.
    match=_conversion_pattern().search(prompt)
    if not match:
        return None
    return {'material_name':match.group(1),'result_name':match.group(2),
            'source':'SCREEN_PROMPT'}


def _explicit_status(image,role,reads,fields,carry=None):
    """Attach explicit equipment/judge status with a reason code.

    Fill rules: a readable status layer always yields an equipment list (empty
    means "no equipment row visible") and a judge list (empty means "no
    delayed trick").  When the layer is dark/covered by an animation the field
    stays unknown and only ``equipment_reason``/``judge_reason`` is written,
    so nothing is defaulted to "no equipment".  During the OCR rate limit a
    readable area may reuse the seat's last confirmed rows instead of claiming
    an empty slot.
    """
    readable=_status_readability(image,role)
    equipment=fields.get('equipment')
    if 'equipment' in fields:
        fields['equipment']=list(equipment or [])
        fields['equipment_reason']='DETECTED' if fields['equipment'] else 'NO_EQUIPMENT_ROW'
        fields['equipment_confidence']='HIGH' if fields['equipment'] else 'MEDIUM'
    elif carry and readable=='READABLE':
        fields['equipment']=list(carry)
        fields['equipment_reason']='LAST_CONFIRMED_OCR_RATE_LIMIT'
        fields['equipment_confidence']='STALE'
    elif readable=='READABLE':
        fields['equipment']=[]
        fields['equipment_reason']='READABLE_NO_EQUIPMENT_ROW'
        fields['equipment_confidence']='MEDIUM'
    else:
        fields['equipment_reason']=readable
        fields['equipment_confidence']='UNKNOWN'
    if 'equipment' in fields:
        fields['equipment_slots']=_equipment_slots(fields['equipment'])
        fields['equipment_slot_reasons']={
            slot:(None if name else fields.get('equipment_reason'))
            for slot,name in fields['equipment_slots'].items()}
    if 'judge_zone' in fields:
        fields['judge_zone']=list(fields.get('judge_zone') or [])
        fields['judge_reason']='BADGE_OR_LABEL' if fields['judge_zone'] else 'NO_DELAYED_TRICK'
    else:
        # The delayed-trick band is wider than the printed row: a region that
        # is black there is a fade/opaque animation, everything else is a real
        # "nothing in the judge zone" observation.
        judge_readable=_region_readability(image,JUDGE_BANDS[role])
        if judge_readable=='READABLE':
            fields['judge_zone']=[]
            fields['judge_reason']='NO_DELAYED_TRICK'
        else:
            fields['judge_reason']=judge_readable
    fields['judge_count']=len(fields.get('judge_zone') or ())
    if not reads:
        fields.setdefault('status_text_read',False)
    return fields


class PortraitStatusReader:
    def __init__(self):
        self.cache={}
        self.last_read={}
        self.last_equipment={}
        self.blank_since={}

    def read(self,image,roles):
        now=time.monotonic()
        keys={}
        missing={}
        for role in roles:
            x1,y1,x2,y2=STATUS_TEXT[role]
            key=role,(image[y1:y2,x1:x2]//12).tobytes()
            keys[role]=key
            if key not in self.cache and now-self.last_read.get(role,-1e6)>.4:
                missing[role]={'rect':[x1,y1,x2,y2]}
                missing[role+'_white']={'rect':[x1,y1,x2,y2],'white_text':True}
                missing[role+'_contrast']={'rect':[x1,y1,x2,y2],'game_log':True}
        if missing:
            rows=recognize_regions(image,missing)
            for role,key in keys.items():
                if role not in rows:
                    continue
                reads=[]
                lines=[]
                for variant in (role,role+'_white',role+'_contrast'):
                    row=rows.get(variant)
                    if row is None:
                        continue
                    reads.extend(''.join(word['text'] for word in line['words'])
                                 for line in row['lines'])
                    reads.append(row['text'])
                    lines.extend(row['lines'])
                fields=parse_status_text('\n'.join(reads))
                virtual=_parse_virtual_rows(reads)
                special=_special_rows(image,role)
                virtual=list({row['name']:row for row in virtual+
                              special.pop('virtual_equipment',[])}.values())
                fields.update(special)
                if virtual:
                    fields['virtual_equipment']=virtual
                if fields.get('equipment'):
                    _equipment_faces(image,role,lines,fields['equipment'])
                visual=_visible_equipment_rows(image,role)
                by_slot={row['slot']:row for row in visual}
                for row in fields.get('equipment',[]):
                    existing=by_slot.get(row['slot'])
                    if existing and existing['name']==row['name']:
                        by_slot[row['slot']]={**existing,**row}
                    else:
                        by_slot[row['slot']]=row
                virtual_names={row['name'] for row in virtual}
                by_slot={slot:row for slot,row in by_slot.items() if row['name'] not in virtual_names}
                for row in _mount_rows(image,role):
                    existing=by_slot.get(row['slot'])
                    if existing and existing.get('name')==row['name']:
                        by_slot[row['slot']]={**row,**existing}
                    else:
                        by_slot[row['slot']]=row
                if by_slot:
                    equipment=_apply_mount_order(list(by_slot.values()))
                    for entry in equipment:
                        entry.pop('at',None)
                    fields['equipment']=equipment
                    self.last_equipment[role]=equipment
                    self.blank_since.pop(role,None)
                elif not ''.join(reads).strip():
                    # Silence is not proof of "no equipment": a popup or an
                    # occlusion also blanks this area.  Keep the last known
                    # equipment for a grace window instead of erasing it.
                    previous=self.last_equipment.get(role)
                    if previous:
                        since=self.blank_since.setdefault(role,now)
                        if now-since<4.0:
                            fields.pop('equipment',None)
                            fields['equipment_unobserved']=True
                        else:
                            fields['equipment']=[]
                            self.last_equipment.pop(role,None)
                            self.blank_since.pop(role,None)
                    else:
                        # An all-blank readable layer is evidence of no
                        # equipment; a dark/covered frame is not.
                        if _status_readability(image,role)=='READABLE':
                            fields['equipment']=[]
                else:
                    # Text was readable but the only matching name was a
                    # virtual label (filtered above): no physical row.
                    fields.pop('equipment',None)
                    self.blank_since.pop(role,None)
                if ''.join(reads).strip():
                    # Readable area without a delayed trick clears the judge
                    # zone; a mark line always carries a count, so text with no
                    # digits also proves the marks are gone.
                    fields.setdefault('judge_zone',[])
                    if not any(char.isdigit() for char in ''.join(reads)):
                        fields.setdefault('marks',{})
                badges=_judge_badges(image,role)
                if badges:
                    known={row['name'] for row in fields.get('judge_zone',[]) if row.get('name')}
                    fields['judge_zone']=[*fields.get('judge_zone',[]),
                                          *[row for row in badges if row.get('name') not in known]]
                fields['judge_unknown']=any(row.get('unknown') for row in badges)
                marks=_mark_rows(image,role)
                if marks:
                    fields['marks']={**fields.get('marks',{}),**marks}
                fields=_explicit_status(image,role,reads,fields)
                self.cache[key]=fields
                self.last_read[role]=now
        while len(self.cache)>192:
            self.cache.pop(next(iter(self.cache)))
        result={}
        for role,key in keys.items():
            if key in self.cache:
                result[role]=self.cache[key]
            else:
                # Template-matched rows are still available during OCR's
                # rate limit; no copying forward from an old equipment state.
                fields=_special_rows(image,role)
                virtual_names={row['name'] for row in fields.get('virtual_equipment',[])}
                equipment=[row for row in _visible_equipment_rows(image,role)
                           if row['name'] not in virtual_names]
                slots={row['slot']:row for row in equipment}
                for row in _mount_rows(image,role):
                    existing=slots.get(row['slot'])
                    if existing and existing.get('name')==row['name']:
                        slots[row['slot']]={**row,**existing}
                    else:
                        slots[row['slot']]=row
                if slots:
                    equipment=_apply_mount_order(list(slots.values()))
                    for entry in equipment:
                        entry.pop('at',None)
                    fields['equipment']=equipment
                    self.last_equipment[role]=equipment
                badges=_judge_badges(image,role)
                if badges:
                    fields['judge_zone']=badges
                fields['judge_unknown']=any(row.get('unknown') for row in badges)
                fields=_explicit_status(image,role,[],fields,
                                        carry=self.last_equipment.get(role))
                if fields:
                    result[role]=fields
        return result
