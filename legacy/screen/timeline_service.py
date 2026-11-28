from sgs_core.paths import PROJECT_ROOT  # noqa: E402
"""Real sampled frames, explicit corrections, and partial source-bound rule queries."""
from copy import deepcopy
import json
from pathlib import Path
import threading
import os
import math
from .trial_advisor import advise
from 世界模型.card_models import registry

from 世界模型.observed_session import ObservedRuleSession

ROOT=PROJECT_ROOT


def confirmed_hand(cards):
    """Known faces, never fabricated physical card identities."""
    if not isinstance(cards,list) or len(cards)>40:raise ValueError('请完整核对自己的手牌，最多40张')
    result=[]
    for card in cards:
        if not isinstance(card,dict) or card.get('name') not in registry():raise ValueError('确认手牌需要明确的已知牌名')
        if any(k not in ('name','suit','rank','confirmed') for k in card):raise ValueError('观察牌面不能冒充实物牌ID')
        suit,rank=card.get('suit') or None,card.get('rank')
        if rank=='':rank=None
        if suit not in (None,'heart','diamond','spade','club'):raise ValueError('手牌花色不正确')
        if rank is not None and (type(rank) is not int or not 1<=rank<=13):raise ValueError('手牌点数不正确')
        if card.get('confirmed') is False:raise ValueError('候选手牌不能确认为事实')
        result.append(dict(name=card['name'],suit=suit,rank=rank,confirmed=True))
    return result


class TimelineService:
    def __init__(self, root=ROOT):
        self.root=Path(root)
        self.store=self.root/'对局记录/录像时间线/manual-corrections.json'
        self.corrections={}
        self.validity={}
        if self.store.exists():
            saved=json.loads(self.store.read_text(encoding='utf-8'))
            self.corrections={int(k):v for k,v in saved.get('V01',{}).items()}
            self.validity={int(k):v for k,v in saved.get('validity',{}).items()}
        self.lock=threading.RLock()

    def load(self, video_id='V01'):
        if video_id!='V01':raise ValueError('当前连续试用仅支持V01')
        path=self.root/'对局记录/录像时间线/V01.json'
        if not path.exists():return dict(status='WAITING_DATA',video_id='V01',samples=[])
        data=json.loads(path.read_text(encoding='utf-8'))
        if data.get('schema')!='video-timeline/1' or data.get('video_id')!='V01':
            raise ValueError('时间线格式或录像不匹配')
        data=deepcopy(data)
        session=ObservedRuleSession(self.root/'武将建模')
        reviewed=self.reviewed_events()
        endpoints=[]
        for event in reviewed:
            for stamp,value in ((event['start_seconds'],event['before']),(event['time_seconds'],event['after'])):
                endpoints.append((stamp,event['player'],dict(hp=dict(value=value,status='CONFIRMED',
                    source='REVIEWED_REAL_VIDEO_ENDPOINTS',annotation_id=event['annotation_id']))))
        endpoints.sort(key=lambda e:e[0])
        endpoint_index=0
        with self.lock:
            edits=deepcopy(self.corrections)
            validity=deepcopy(self.validity)
        for i,row in enumerate(data['samples']):
            while endpoint_index<len(endpoints) and endpoints[endpoint_index][0]<=row['time_seconds']:
                stamp,pid,values=endpoints[endpoint_index]
                session.update(stamp,{pid:values})
                endpoint_index+=1
            facts={f'P{n}':{} for n in range(1,5)}
            for pid,fields in edits.get(i,{}).items():
                for key,value in fields.items():
                    facts[pid][key]=dict(value=value,status='CONFIRMED',source='USER_CORRECTION')
                    deadline=validity.get(i,{}).get(pid,{}).get(key)
                    if deadline is not None:facts[pid][key]['valid_until_seconds']=deadline
            state=session.update(row['time_seconds'],facts)
            # The real endpoint observations run through the same reducer as
            # corrections. Later frames retain last-known HP as STALE, never as
            # proof that HP has stayed unchanged.
            for change in state['events']:
                for event in reviewed:
                    if all(change.get(key)==event.get(key) for key in ('player','field','before','after','time_seconds')):
                        change.update(event)
            state['queries']={pid:{q:session.query(pid,q) for q in ('hand_limit','attack_range','slash_limit')}
                              for pid in session.players}
            row['session']=state
        data['status']='PARTIAL_OBSERVED_TIMELINE'
        data['note']='候选识别不是事实；人工纠正单独标记；未知手牌和牌堆未创建。'
        data['reviewed_events']=reviewed
        data['continuity_note']='仅明确人工核对过的时间区间延续确认；新观察会覆盖旧值，区间结束后动态事实过期。'
        return data

    def reviewed_events(self):
        path=self.root/'对局记录/协作开发/state/real-video-annotation/V01-labels.json'
        if not path.exists():return []
        events=[]
        for row in json.loads(path.read_text(encoding='utf-8')):
            facts=row.get('facts',{})
            def confirmed(key):
                f=facts.get(key,{})
                return f.get('value') if f.get('status')=='CONFIRMED' else None
            if (row.get('review_status')!='REVIEWED' or confirmed('event_type')!='HP_CHANGED'
                    or confirmed('subject')!='RIGHT'):continue
            before,after=confirmed('hp_before'),confirmed('hp_after')
            if type(before) is not int or type(after) is not int:continue
            events.append(dict(type='OBSERVED_FIELD_CHANGED',player='P4',field='hp',
                before=before,after=after,time_seconds=row['end_pts_ns']/1e9,
                start_seconds=row['start_pts_ns']/1e9,cause='UNKNOWN',
                source='REVIEWED_REAL_VIDEO_ENDPOINTS',annotation_id=row['annotation_id'],
                note='右侧体力由3变2；发生在两个已复核画面之间，原因未确认。'))
        return events

    def recommend(self, body):
        data=self.load(body.get('video_id','V01'))
        index=body.get('sample_index')
        if type(index) is not int or not 0<=index<len(data['samples']):raise ValueError('请先选择录像样本')
        sample=data['samples'][index]
        snapshot=deepcopy(body.get('snapshot',{}))
        if not isinstance(snapshot,dict):raise ValueError('请核对当前出牌局面')
        # Public facts come from this exact selected sample. Never silently
        # replace them with a caller's conflicting or stale snapshot.
        for player in snapshot.get('players',[]):
            fields=sample['session']['players'].get(player.get('id'),{})
            for key in ('hp','max_hp','hand_count','general_id','team','equipment','skills_enabled','turn_modifiers'):
                fact=fields.get(key,{})
                if fact.get('status')=='CONFIRMED':
                    if key in player and player[key]!=fact['value']:raise ValueError('建议状态与当前纠正冲突：'+player['id']+'.'+key)
                    player[key]=deepcopy(fact['value'])
        hand_fact=sample['session']['players'].get('P1',{}).get('hand',{})
        if hand_fact.get('status')=='CONFIRMED':
            hand=confirmed_hand(hand_fact['value'])
            if 'hand' in snapshot and confirmed_hand(snapshot['hand'])!=hand:
                raise ValueError('建议手牌与当前已确认的完整手牌不一致，请先纠正状态')
            snapshot['hand']=hand
        result=advise(snapshot)
        observed=ObservedRuleSession(self.root/'武将建模')
        observed.update(sample['time_seconds'],{p['id']:{
            key:dict(status='CONFIRMED',value=p[key],source='USER_CONFIRMED_SELECTED_SAMPLE')
            for key in ('general_id','hp','equipment','skills_enabled','turn_modifiers') if key in p
        } for p in snapshot['players']})
        queries={}
        for pid in observed.players:
            try:
                queries[pid]={q:observed.query(pid,q) for q in ('hand_limit','attack_range','slash_limit')}
            except (ValueError,FileNotFoundError) as error:
                queries[pid]=dict(status='UNAVAILABLE',reason=str(error))
        result['世界模型']=dict(status='PARTIAL_PUBLIC_RULE_PROJECTION',queries=queries,
            source='EXISTING_SOURCE_BOUND_RULE_RUNTIME',
            note='规则查询按已确认公开事实计算；未覆盖技能决策不冒充完整世界。',
            hidden_hands='UNKNOWN_NOT_CREATED',deck_order='UNKNOWN_NOT_CREATED')
        result['provenance']=dict(video_id='V01',sample_index=index,
            time_seconds=sample['time_seconds'],frame_key=sample['frame_key'],
            source='USER_CONFIRMED_SELECTED_VIDEO_SAMPLE',continuous_state_complete=False,
            hand_source=hand_fact.get('source') if hand_fact.get('status')=='CONFIRMED' else 'USER_CONFIRMED_SELECTED_SAMPLE',
            hand_identity_kind='OBSERVED_FACES_NOT_PHYSICAL_UIDS')
        return result

    def correct(self, body):
        data=self.load(body.get('video_id','V01'))
        index=body.get('sample_index')
        if type(index) is not int or not 0<=index<len(data['samples']):raise ValueError('纠正位置不在当前样本范围')
        fields=deepcopy(body.get('corrections'))
        deadline=body.get('valid_until_seconds')
        if deadline is not None and (type(deadline) not in (int,float) or not math.isfinite(deadline)
                or not data['samples'][index]['time_seconds']<=deadline<=data['samples'][-1]['time_seconds']):
            raise ValueError('确认区间必须从当前样本开始，且不超出本段录像；仅填写已经人工核对过的区间')
        allowed={'hp','max_hp','hand_count','hand','general_id','team','seat_id','equipment','skills_enabled','turn_modifiers'}
        if not isinstance(fields,dict) or any(p not in ('P1','P2','P3','P4') for p in fields):raise ValueError('四人纠正格式不正确')
        for values in fields.values():
            if not isinstance(values,dict) or any(k not in allowed or v is None for k,v in values.items()):raise ValueError('纠正字段不支持或仍未知')
        for pid,values in fields.items():
            if 'hand' in values:
                if pid!='P1':raise ValueError('只能确认自己的完整手牌，不填充对手隐藏手牌')
                values['hand']=confirmed_hand(values['hand'])
                if 'hand_count' in values and values['hand_count']!=len(values['hand']):raise ValueError('完整手牌与手牌数量不一致')
                values['hand_count']=len(values['hand'])
        # Validate via the same observed-state and rule-query path before commit.
        with self.lock:
            old=deepcopy(self.corrections)
            old_validity=deepcopy(self.validity)
            self.corrections.setdefault(index,{})
            for pid,values in fields.items():
                self.corrections[index].setdefault(pid,{}).update(values)
                for key in values:
                    scope=self.validity.setdefault(index,{}).setdefault(pid,{})
                    if deadline is None:scope.pop(key,None)
                    else:scope[key]=deadline
            try:
                result=self.load()
                self.store.parent.mkdir(parents=True,exist_ok=True)
                temporary=self.store.with_suffix('.tmp')
                temporary.write_text(json.dumps({'V01':self.corrections,'validity':self.validity},ensure_ascii=False,indent=2),encoding='utf-8')
                os.replace(temporary,self.store)
            except Exception:
                self.corrections=old
                self.validity=old_validity
                raise
        return result
