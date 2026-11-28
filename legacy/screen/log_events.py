from sgs_core.paths import PROJECT_ROOT  # noqa: E402
"""Observed text adapter. Reuses the dataset parser; never executes skill rules."""
import re
import json
from functools import lru_cache
from pathlib import Path
from sgs_core.common.state_sync import LEGACY  # Register the existing dataset package.
from sgs2v2.dataset.event_parser import Event, parse_card, parse_log
from sgs2v2.dataset.log_normalizer import normalize_text


def compact(text):
    return re.sub(r'\s+', '', text).translate(str.maketrans({'[':'【',']':'】','〖':'【','〗':'】','(':'（',')':'）'}))


def cards_in(text):
    return [parse_card(value) for value in re.findall(r'【([^【】]+)】', text)]


def _parse_observed(text):
    value = compact(text)
    payload = None
    kind = None
    if match := re.fullmatch(r'第(\d+)轮(.+?)的回合', value):
        kind='TURN_START';payload={'round':int(match[1]),'player':match[2]}
    elif match := re.fullmatch(r'(.+?)从摸牌堆获得(\d+)张(?:牌)?', value):
        kind='DRAW';payload={'player':match[1],'pile':'摸牌堆','count':int(match[2]),'revealed':False}
    elif match := re.fullmatch(r'(.+?)从摸牌堆获得(.+)', value):
        cards=cards_in(match[2])
        if cards and re.sub(r'【[^【】]+】|[、，,]', '',match[2])=='':
            kind='DRAW';payload={'player':match[1],'pile':'摸牌堆','count':len(cards),'revealed':True,'cards':cards}
            if len(cards)==1:payload['card']=cards[0]
    elif match := re.fullmatch(r'(.+?)对(.+?)使用【(.+?)-(转化|虚拟)】[，,]?（来源[：:](.+)）', value):
        materials=cards_in(match[5])
        kind='USE_CARD';payload={'player':match[1],'target':match[2],
            'card':{'name':match[3],'virtual':True,'suit':None,'rank':None},
            'materials':materials,'material_text':match[5],'target_is_self':match[1]==match[2]}
    if kind:
        return Event('observed',kind,1,text,payload)
    parsed=parse_log(normalize_text(value))
    event=parsed.all_events[0] if parsed.all_events else Event('observed','UNPARSED',1,text,{})
    event.source_line=text
    return event


@lru_cache(maxsize=1)
def catalogue_faces():
    source=PROJECT_ROOT/'卡牌数据/golden_2v2.json'
    return json.loads(source.read_text(encoding='utf-8'))['copies']


def parse_observed(text):
    event=_parse_observed(text)
    def annotate(value):
        if isinstance(value,dict):
            if 'name' in value and 'virtual' in value and not value['virtual']:
                suits={'♠':'spade','♥':'heart','♣':'club','♦':'diamond'}
                rank={'A':1,'J':11,'Q':12,'K':13}.get(str(value.get('rank')))
                if rank is None:
                    try:rank=int(value.get('rank'))
                    except (TypeError,ValueError):pass
                candidates=[c['catalog_copy_id'] for c in catalogue_faces() if c['printed_name']==value['name']
                            and c['printed_suit']==suits.get(value.get('suit')) and c['printed_rank']==rank]
                value['catalog_candidate_ids']=candidates
                value['face_status']='MATCHES_CONFIGURED_POOL' if candidates else 'INCOMPLETE_OR_NOT_IN_CONFIGURED_POOL'
                value['identity_status']='CATALOG_CANDIDATES_NOT_CONFIRMED_PHYSICAL_INSTANCE'
            for child in list(value.values()):annotate(child)
        elif isinstance(value,list):
            for child in value:annotate(child)
    annotate(event.payload)
    return event


def join_wrapped(lines):
    """Join visibly wrapped bracket/parenthesis content, not unrelated actions."""
    result=[]
    for row in lines:
        value=compact(row['text'])
        if not value:continue
        previous=compact(result[-1]['text']) if result else ''
        unclosed=previous.count('【')>previous.count('】') or previous.count('（')>previous.count('）')
        starts_action=bool(re.search(r'^(第\d+轮|.+?(从摸牌堆|发动|使用|弃置|受到))',value))
        if result and ((unclosed and not starts_action) or value.startswith(('、','，','：','；','（来源','来源：'))):
            result[-1]['text']+=row['text']
            result[-1]['segments'].append(row)
        else:
            result.append({'text':row['text'],'segments':[row]})
    return result
