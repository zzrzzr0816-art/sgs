from sgs_core.paths import PROJECT_ROOT  # noqa: E402
"""Reuse the legacy dataset recorders; visual facts correct partial log state."""
from collections import Counter
from copy import deepcopy
from datetime import datetime,timezone
import hashlib
import json
from pathlib import Path
import sys

from 世界模型.timing import PHASES, WINDOWS, EVENTS

LEGACY=PROJECT_ROOT/'建模草稿/sgs-2v2-engine/src'
if str(LEGACY) not in sys.path:sys.path.insert(0,str(LEGACY))
from sgs2v2.dataset.state_builder import StateBuilder
from sgs2v2.dataset.belief_builder import BeliefBuilder
from sgs2v2.dataset.dataset_validator import DatasetValidator
from sgs2v2.dataset.log_normalizer import normalize_text
from sgs2v2.dataset.event_parser import parse_log


class ScreenStateSync:
    def __init__(self,match_id,actor,max_age_seconds=10):
        self.match_id=match_id;self.actor=actor;self.max_age_seconds=max_age_seconds
        self.recorder=StateBuilder(['P1','P2','P3','P4'])
        self.belief=BeliefBuilder(['P1','P2','P3','P4'])
        self.validator=DatasetValidator();self.revision=0;self.last_stamp=None
        self.latest=None;self.events=[];self.seen_events={};self.actions=[]

    def ingest_log(self,text,source='screen_log'):
        parsed=parse_log(normalize_text(text,source_file=source,match_id=self.match_id))
        for event in parsed.all_events:
            identity=(source,event.line_no,event.event_id)
            signature=(event.type,json.dumps(event.payload,sort_keys=True,ensure_ascii=False),event.source_line)
            if identity in self.seen_events:
                if self.seen_events[identity]!=signature:raise ValueError('log_line_changed')
                continue
            self.seen_events[identity]=signature;self.recorder.apply(event);self.belief.apply(event)
            self.events.append(event.to_dict())
        return {'parsed_events':len(parsed.all_events),'unparsed':len(parsed.unparsed)}

    def ingest(self,frame,now=None):
        now=now or datetime.now(timezone.utc)
        stamp=datetime.fromisoformat(frame['observed_at'].replace('Z','+00:00'))
        if stamp.tzinfo is None or not -1<=(now-stamp).total_seconds()<=self.max_age_seconds:
            raise ValueError('stale_or_invalid_screen_frame')
        if self.last_stamp is not None and stamp<self.last_stamp:raise ValueError('out_of_order_frame')
        hidden=self.validator._check_hidden(frame)
        if hidden:raise ValueError(hidden)
        state=self.recorder.snapshot()
        # Historical known_hand is deliberately not treated as current physical
        # ownership. Only this frame's fully recognized own hand supplies it.
        for player in state['players'].values():
            player['historical_known_cards']=player.pop('known_hand',[])
            player['known_hand']=[]
        for pid,observed in frame.get('players',{}).items():
            if pid not in state['players']:raise ValueError('unexpected_player_id')
            for key,value in observed.items():
                if value is not None:state['players'][pid][key]=deepcopy(value)
        cards=frame.get('hand',[])
        def usable(c):
            if not (c.get('name') and c.get('suit') and c.get('rank') is not None):
                return False
            state=c.get('state')
            if state is not None:
                return state in ('CONFIRMED','INFERRED','RETAINED')
            return c.get('status')=='RECOGNIZED'
        known=[c for c in cards if usable(c)]
        read_complete=frame.get('hand_read_complete')
        known_complete=frame.get('hand_known')
        if read_complete is None:
            read_complete=(frame.get('hand_count') is not None and len(cards)==frame['hand_count']
                           and len(known)==len(cards))
        if known_complete is None:
            known_complete=read_complete
        own=state['players'][self.actor]
        if known or known_complete:
            # The card ledger keeps retained/inferred cards, so a single missed
            # read no longer empties the known hand.
            own['known_hand']=[{'uid':c.get('uid') or f'screen:{self.revision+1}:{i}',
                               'name':c['name'],'suit':c['suit'],'rank':c['rank'],
                               'state':c.get('state') or 'CONFIRMED',
                               'screen_center':list(c.get('center') or [0,0])}
                               for i,c in enumerate(known)]
            count=frame.get('hand_count')
            own['hand_count']=count if count is not None else len(known)
        else:
            own['known_hand']=[]
        standards={'current_phase':PHASES,'current_window':WINDOWS,
                   'visible_event_hint':EVENTS,'current_turn_player':state['players'],
                   'response_actor':state['players']}
        for field,allowed in standards.items():
            value=frame.get(field)
            if value is not None and value not in allowed:
                raise ValueError(f'invalid_observed_timing:{field}')
            state[field]=value
        state['round']=frame.get('round')
        state['requested_cards']=deepcopy(frame.get('requested_cards') or [])
        state['relations_inferred']={}  # Attacking someone is not proof of team membership.
        issues=[]
        issue=self.validator._check_state({'observable_state':state})
        if issue:issues.append(issue)
        if not known_complete:issues.append('own_hand_unobserved' if known else 'own_hand_incomplete')
        for pid,p in state['players'].items():
            for field in ('hp','max_hp','alive','general_id','team','equipment','judge_zone'):
                if frame.get('players',{}).get(pid,{}).get(field) is None:issues.append(f'{pid}.{field}')
        for field in ('current_phase','current_turn_player'):
            if state.get(field) in (None,'UNKNOWN'):issues.append(field)
        self.revision+=1;self.last_stamp=stamp
        result={'schema_version':'screen-state/1.0','match_id':self.match_id,'actor':self.actor,
                'revision':self.revision,'observed_at':frame['observed_at'],'source_sha256':frame['source_sha256'],
                'observable_state':state,'belief_state':self.belief.snapshot(),'issues':sorted(set(issues)),
                'ready':not issues,'hand_complete':known_complete,'hand_read_complete':read_complete,
                'provenance':'SCREEN_CAPTURE_RECONCILED_WITH_LEGACY_EVENT_RECORDERS',
                'training_eligible':False,'model_api_calls':0}
        self.latest=deepcopy(result)
        return result

    def record_intent(self,action):
        if self.latest is None:raise ValueError('no_screen_frame')
        intent={'revision':self.revision,'source_sha256':self.latest['source_sha256'],
                'action':deepcopy(action),'status':'PENDING_VERIFICATION'}
        self.actions.append(intent)
        return deepcopy(intent)

    def verify_hand_change(self,before,after):
        if not before['hand_complete'] or not after['hand_complete']:return 'UNKNOWN'
        def signature(state):
            return Counter((c['name'],c['suit'],c['rank']) for c in state['observable_state']['players'][self.actor]['known_hand'])
        return 'HAND_CHANGED' if signature(before)!=signature(after) else 'NO_CONFIRMED_HAND_CHANGE'
