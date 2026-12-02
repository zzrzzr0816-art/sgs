from sgs_core.paths import PROFILE_DIR  # noqa: E402
"""Visible portrait health and relationship badges; no hidden-card inference."""
from functools import lru_cache
from pathlib import Path

import cv2
import hashlib
import numpy as np


STATUS_ORIGINS={'TOP':(172,239,256),'LEFT':(24,437,455),
                'RIGHT':(322,437,455),'SELF':(324,743,761)}
PROFILE_ROOT=PROFILE_DIR

PORTRAITS={
    'TOP':{'hp':[169,192,178,249],'badge':[248,110,268,133],'target':[218,180]},
    'LEFT':{'hp':[27,390,36,445],'badge':[104,305,125,329],'target':[78,375]},
    'RIGHT':{'hp':[314,390,323,445],'badge':[393,305,414,329],'target':[360,375]},
    'SELF':{'hp':[314,698,323,748],'badge':None,'target':[361,673]},
}


def _health_dots(hsv):
    """Count filled HP dots of any in-game colour, ignoring dark empty slots."""
    hue, sat, val = hsv[:, :, 0], hsv[:, :, 1], hsv[:, :, 2]
    green = (hue >= 35) & (hue <= 95)
    gold = (hue <= 30) | (hue >= 170)
    filled = (sat > 110) & (val > 130) & (green | gold)
    count, _, stats, _ = cv2.connectedComponentsWithStats(filled.astype(np.uint8), 8)
    dots = 0
    for index in range(1, count):
        x, y, width, height, area = stats[index]
        if area >= 8 and 2 <= width <= 18 and 3 <= height <= 18:
            dots += 1
    return dots


@lru_cache(maxsize=1)
def _count_digits():
    with np.load(PROFILE_ROOT/'hand_count_variants.npz',allow_pickle=False) as digits:
        return {int(key):digits[key] for key in digits.files}


def _read_hand_count(gray,x,y,search=0):
    # 上家（TOP）的手牌张数徽标会随牌堆左右平移，固定点常常落空；
    # search 允许在原位附近找最佳匹配，其余座位保持定点以稳住旧行为。
    crop=gray[max(0,y-15-search):y+13+search,
              max(0,x-15-search):x+18+search]
    if crop.shape[0]<28 or crop.shape[1]<33:
        return None
    scores=sorted(((max(float(cv2.matchTemplate(crop,glyph,cv2.TM_CCOEFF_NORMED).max())
                        for glyph in variants),count)
                   for count,variants in _count_digits().items()),reverse=True)
    score,count=scores[0]
    if score<.75 or score-scores[1][0]<.10:
        return None
    return count


def read_own_hand_count_hint(image, hint=None):
    """徽标数字宽松读取：仅在模板分数足够且与事件流期望一致时接受（不猜）。"""
    if image.shape[:2]!=(788,431):
        return None
    x,_,y=STATUS_ORIGINS['SELF']
    gray=cv2.cvtColor(image,cv2.COLOR_BGR2GRAY)
    crop=gray[max(0,y-15):y+13,max(0,x-15):x+18]
    if crop.shape[0]<28 or crop.shape[1]<33:
        return None
    scores=sorted(((max(float(cv2.matchTemplate(crop,glyph,cv2.TM_CCOEFF_NORMED).max())
                        for glyph in variants),count)
                   for count,variants in _count_digits().items()),reverse=True)
    if hint is not None:
        picked=[item for item in scores if item[1]==hint]
        if picked and picked[0][0]>=0.60:
            return hint
    return None


def read_own_hand_count(image):
    if image.shape[:2]!=(788,431):
        return None
    x,_,y=STATUS_ORIGINS['SELF']
    return _read_hand_count(cv2.cvtColor(image,cv2.COLOR_BGR2GRAY),x,y)


@lru_cache(maxsize=1)
def _dot_templates():
    with np.load(PROFILE_ROOT/'health_dots.npz',allow_pickle=False) as dots:
        return {key:dots[key] for key in ('filled','empty')}


_LIFE_CACHE = {}
_LIFE_CACHE_MAX = 64


def _life_digest(gray, x, base):
    """血量槽区域的像素摘要：同像素必然得到同结果，可安全缓存。"""
    crop = gray[max(0, base - 95):base + 8, max(0, x - 9):x + 13]
    if crop.size == 0:
        return None
    return hashlib.sha256(np.ascontiguousarray(crop).tobytes()).digest()


def _read_life(gray, x, base):
    # 血量圆点匹配是 read_board 的主要成本（每帧数百次 matchTemplate）；
    # 血量没变时像素也基本没变，直接复用上次结果。
    digest = _life_digest(gray, x, base)
    if digest is not None:
        cached = _LIFE_CACHE.get((int(x), int(base), digest))
        if cached is not None:
            return cached
    value = _read_life_uncached(gray, x, base)
    if digest is not None:
        if len(_LIFE_CACHE) >= _LIFE_CACHE_MAX:
            _LIFE_CACHE.pop(next(iter(_LIFE_CACHE)))
        _LIFE_CACHE[(int(x), int(base), digest)] = value
    return value


def _read_life_uncached(gray, x, base):
    # Each slot has the same shape, including unfilled dark slots. Fit one
    # vertical column and require a contiguous run from the bottom.
    templates=_dot_templates()
    best=None
    for dx in (-2,0,2,4,6):
        rows=[]
        for index in range(8):
            y=round(base-index*11.6)
            center=x+dx
            crop=gray[y-6:y+7,center-6:center+7]
            scores={kind:max(float(cv2.matchTemplate(crop,glyph,cv2.TM_CCOEFF_NORMED).max())
                             for glyph in glyphs) for kind,glyphs in templates.items()}
            kind=max(scores,key=scores.get)
            if scores[kind]<.73 or abs(scores['filled']-scores['empty'])<.16:
                break
            if kind=='filled' and any(row[0]=='empty' for row in rows):
                break
            rows.append((kind,scores[kind]))
        if rows:
            score=sum(conf-.62 for _,conf in rows)
            if best is None or score>best[0]:
                best=(score,rows)
    if best is None:
        return None,None
    return sum(kind=='filled' for kind,_ in best[1]),len(best[1])


DEATH_CENTERS={'TOP':(215,188),'LEFT':(66,386),'RIGHT':(364,386),'SELF':(364,694)}


@lru_cache(maxsize=1)
def _death_badges():
    with np.load(PROFILE_ROOT/'portrait_death_badges.npz',allow_pickle=False) as badges:
        return [badges[key] for key in badges.files]


def _death_visible(gray,role):
    x,y=DEATH_CENTERS[role]
    region=gray[y-24:y+24,x-39:x+39]
    return any(float(cv2.matchTemplate(region,icon,cv2.TM_CCOEFF_NORMED).max())>=.82
               for icon in _death_badges())


def read_board(image):
    hsv=cv2.cvtColor(image,cv2.COLOR_BGR2HSV);result={}
    gray=cv2.cvtColor(image,cv2.COLOR_BGR2GRAY)
    for role,spec in PORTRAITS.items():
        x1,y1,x2,y2=spec['hp'];a=hsv[y1:y2,x1:x2]
        center,base,count_y=STATUS_ORIGINS[role]
        hp,max_hp=_read_life(gray,center,base)
        if hp is None:
            dots=_health_dots(a)
            hp=dots if dots else None
        relationship='SELF' if role=='SELF' else 'UNKNOWN'
        if spec['badge']:
            x1,y1,x2,y2=spec['badge'];a=hsv[y1:y2,x1:x2]
            red=np.sum((a[:,:,1]>100)&(a[:,:,2]>100)&((a[:,:,0]<12)|(a[:,:,0]>168)))
            blue=np.sum((a[:,:,1]>100)&(a[:,:,2]>100)&(a[:,:,0]>90)&(a[:,:,0]<125))
            if max(red,blue)>35 and abs(int(red)-int(blue))>20:relationship='ALLY' if blue>red else 'ENEMY'
        dead=_death_visible(gray,role)
        hp_value=0 if dead else hp
        # alive must be explicit per frame: positive evidence makes it true,
        # a death badge / empty life column makes it false, and every other
        # case keeps None with the reason it could not be decided.
        if dead:
            alive,alive_reason=False,'DEATH_BADGE'
        elif isinstance(hp_value,int) and hp_value>0:
            alive,alive_reason=True,'HP_DOTS'
        elif hp_value==0:
            # A full read of an all-empty life column is death evidence even
            # when the large death badge is covered by an animation.
            alive,alive_reason=False,'HP_ZERO'
        elif relationship in ('ALLY','ENEMY'):
            alive,alive_reason=True,'PORTRAIT_BADGE'
        else:
            alive,alive_reason=None,'NO_VISIBLE_EVIDENCE'
        result[role]={'hp':hp_value,'alive':alive,'alive_reason':alive_reason,
                      'max_hp':max_hp,
                      'hand_count':_read_hand_count(gray,center,count_y,
                                                     search=16 if role=='TOP' else 0),
                      'relationship':relationship,'target':spec['target']}
    return result

# ---- 手牌完整性（task-33） ------------------------------------------
# hand_complete 只有“识别张数 == 手牌数徽标 && 每张牌都识别出牌面”才可信；
# 任何不一致都必须显式记录原因，避免点击层把漏牌当成“没有响应牌”。
HAND_COMPLETE_REASONS = {
    'NO_HAND': '没有识别到手牌',
    'HAND_COUNT_UNKNOWN': '手牌数徽标未读到，无法确认完整性',
    'HAND_COUNT_MISMATCH': '识别张数与手牌数徽标不一致',
    'HAND_CARD_UNRECOGNIZED': '有手牌牌面未识别',
    'REQUESTED_CARD_MISSING': '提示要求的响应牌不在已识别手牌里（疑似漏牌）',
}


def evaluate_hand_complete(cards, badge, prompt_request=None):
    """返回 (complete, reason_code, detail)。

    * badge 必须存在且等于识别张数（badge=None 不能当完整）；
    * 每张手牌都要 status=RECOGNIZED 且有牌名；
    * 若本帧提示要求某张响应牌（请出1张闪…），手牌里必须有它，否则判漏牌。
    """
    cards = [card for card in (cards or ())
             if card.get('zone') != 'EQUIPPED_PREVIEW']
    if not cards:
        return False, 'NO_HAND', 'read=0'
    recognized = [card for card in cards
                  if card.get('status') == 'RECOGNIZED' and card.get('name')]
    if badge is None:
        return False, 'HAND_COUNT_UNKNOWN', 'badge=None read=%d' % len(cards)
    if len(cards) != badge:
        return False, 'HAND_COUNT_MISMATCH', 'badge=%d read=%d' % (
            badge, len(cards))
    if len(recognized) != len(cards):
        unknown = [card.get('left') for card in cards
                   if card not in recognized]
        return False, 'HAND_CARD_UNRECOGNIZED', (
            'badge=%d read=%d unrecognized=%d left=%s'
            % (badge, len(cards), len(cards) - len(recognized), unknown))
    if prompt_request:
        required = [name for name in (prompt_request.get('card_names') or ())
                    if name]
        if required:
            names = {card.get('name') for card in recognized}
            if not any(name in names for name in required):
                return False, 'REQUESTED_CARD_MISSING', (
                    'badge=%d read=%d required=%s hand=%s'
                    % (badge, len(cards), '/'.join(required),
                       '、'.join(sorted(str(name) for name in names))))
    return True, None, 'badge=%d read=%d' % (badge, len(cards))


def hand_complete_fields(cards, badge, prompt_request=None):
    """返回可直接写进 frame 的字段（worker 接线一行即可）。"""
    complete, reason, detail = evaluate_hand_complete(
        cards, badge, prompt_request=prompt_request)
    return {'hand_complete': complete,
            'hand_complete_reason': reason,
            'hand_complete_detail': detail,
            'hand_complete_reason_zh': HAND_COMPLETE_REASONS.get(reason)}

def conversion_fields(board, banner_skills=None):
    """返回 frame 可直接更新的转化字段（worker 接线一行）。

    * 来源：SELF 武将模板的技能描述（武将建模 source.json）+（可选）技能名横幅；
    * 解析不出的技能不写；只写 type=转化/描述里有“将X当Y”的技能。
    """
    general = (board or {}).get('SELF') or {}
    fields = {}
    try:
        from sgs_core.vision.skill_prompts import (conversion_map_for_template,
                                    conversion_map_for_skills)
    except Exception:
        return fields
    mapping = {}
    template_id = general.get('general_id')
    allowed_names = set()
    if template_id:
        from sgs_core.vision.skill_prompts import character_skill_data
        allowed_names = {item['name'] for item in
                         (character_skill_data(template_id) or ())}
        mapping.update(conversion_map_for_template(template_id))
    if banner_skills:
        for name, relations in conversion_map_for_skills(banner_skills).items():
            if allowed_names and name not in allowed_names:
                # 横幅 OCR 会把装备/其它技能误读成技能名（青虹→青龙），
                # 以 SELF 武将技能表为权威过滤。
                continue
            mapping.setdefault(name, relations)
    if mapping:
        fields['conversion_map'] = mapping
        fields['conversion_skills'] = sorted(mapping)
    return fields

