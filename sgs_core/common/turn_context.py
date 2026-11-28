from sgs_core.paths import PROFILE_DIR  # noqa: E402
"""Map directly visible turn evidence onto the world timing registry."""
from functools import lru_cache
from pathlib import Path
import re

import cv2
import numpy as np

from 世界模型.timing import PHASES

SCREEN_PLAYERS={'TOP':'P1','LEFT':'P2','SELF':'P3','RIGHT':'P4'}
TURN_BANDS={'TOP':(155,280,279,305),'LEFT':(8,476,130,500),
            'RIGHT':(304,476,428,500)}
# The client outlines the acting seat's portrait in bright green.  Unlike the
# amber phase banner this border is visible for every seat, also out of turn.
CARD_BOXES={'TOP':(145,98,272,258),'LEFT':(5,305,133,468),
            'RIGHT':(301,305,430,468),'SELF':(310,600,431,785)}
ROUND_REGION={'round_label':{'rect':[57,53,101,76]}}


@lru_cache(maxsize=1)
def _stage_banners():
    path=PROFILE_DIR / 'turn_phase_banners.npz'
    with np.load(path,allow_pickle=False) as data:
        return {phase:data[phase] for phase in data.files if phase in PHASES}


def _turn_banner(gray,hsv):
    hits=[]
    for role,(x,y,x2,y2) in TURN_BANDS.items():
        patch=hsv[y:y2,x:x2]
        amber=((patch[:,:,0]>=13)&(patch[:,:,0]<=35)&
               (patch[:,:,1]>=45)&(patch[:,:,2]>=150))
        if np.count_nonzero(amber)<540:
            continue
        candidates=[]
        for phase,template in _stage_banners().items():
            scores=cv2.matchTemplate(gray[y:y2,x:x2],template,cv2.TM_CCOEFF_NORMED)
            candidates.append((float(scores.max()),phase))
        candidates.sort(reverse=True)
        if candidates[0][0]>=.81 and candidates[0][0]-candidates[1][0]>=.09:
            hits.append((role,candidates[0][1]))
    return hits[0] if len(hits)==1 else (None,None)


def _active_border(hsv):
    """The seat whose portrait carries the bright green acting outline."""
    scores={}
    for role,(x1,y1,x2,y2) in CARD_BOXES.items():
        patch=hsv[y1:y2,x1:x2]
        green=((patch[:,:,0]>=45)&(patch[:,:,0]<=85)&
               (patch[:,:,1]>140)&(patch[:,:,2]>140))
        scores[role]=int(np.count_nonzero(green))
    ranked=sorted(scores.items(),key=lambda row:row[1],reverse=True)
    if ranked[0][1]>=600 and ranked[0][1]-ranked[1][1]>=250:
        return ranked[0][0]
    return None


def read_turn_context(image,gray,hsv,frame,read_text):
    texts=read_text(image,gray,ROUND_REGION)
    raw=texts.get('round_label','')
    number=re.fullmatch(r'[第弟]([1-9][0-9]{0,2})轮',raw)
    round_number=int(number[1]) if number else None
    banner_role,banner_phase=_turn_banner(gray,hsv)
    border_role=_active_border(hsv)
    role=border_role or banner_role
    phase=banner_phase if banner_role==role else None
    evidence=('VISIBLE_ACTIVE_BORDER' if border_role else
              'VISIBLE_PHASE_BANNER' if banner_role else None)
    labels={row['label_zh'] for row in frame.get('controls',())}
    ocr=frame.get('ocr_extra') or {}
    prompt=' '.join((frame.get('prompt') or '',ocr.get('play_prompt') or ''))
    response_cards=frame.get('requested_response') or []
    dying='生命危急' in prompt and '桃' in response_cards
    responding=bool(response_cards)
    if responding:
        # A response window belongs to the responder, not to the seat whose
        # portrait still carries the acting border.
        role,phase,evidence=None,None,None
    own_phase=None
    if not responding:
        if frame.get('stage')=='DISCARD_SELECTION' and any(word in prompt for word in ('弃牌','确定弃牌')):
            own_phase='DISCARD'
        elif frame.get('stage')=='PLAY' and {'结束','结束出牌'} & labels and (
                '当前应当你出牌了' in prompt or frame.get('self_turn')):
            own_phase='PLAY'
    if own_phase:
        if role is None:
            role,phase,evidence='SELF',own_phase,'VISIBLE_SELF_CONTROLS'
        elif role=='SELF':
            phase=phase or own_phase
            evidence=evidence or 'VISIBLE_SELF_CONTROLS'
        else:
            role,phase,evidence=None,None,'CONFLICTING_PHASE_EVIDENCE'
    window='DYING_RESPONSE' if dying else (
        'PHASE_ACTIVE_WINDOW' if own_phase=='PLAY' and role=='SELF' else None)
    return {'round':round_number,'round_text':raw,'current_turn_player':SCREEN_PLAYERS.get(role),
            'turn_seat_role':role,'current_phase':phase,'current_window':window,
            'visible_event_hint':'RESPONSE_WINDOW_OPEN' if responding else None,
            'response_actor':SCREEN_PLAYERS['SELF'] if responding else None,
            'requested_cards':response_cards,'evidence':evidence}
