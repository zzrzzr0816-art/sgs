"""Append-only Event N + State N, built from the existing log/state pipeline."""
from copy import deepcopy
from datetime import datetime, timezone
import json
from pathlib import Path
from threading import RLock

from .log_events import compact, parse_observed
from sgs2v2.dataset.state_builder import StateBuilder

SLOTS=('TOP','LEFT','RIGHT','SELF')
FIELDS=('seat_id','team','general_name','general_id','hp','max_hp','armor','alive','gender','kingdom',
        'hand_count','equipment','judge_zone','marks','status','native_skills','granted_skills',
        'temporary_skills','disabled_skills','special_resources','usage_counter')


def stamp():return datetime.now(timezone.utc).isoformat()


class ViewportTracker:
    """Ordered overlap: duplicate actions in different positions remain distinct."""
    def __init__(self):self.previous=[]

    def advance(self, rows):
        keys=[compact(row['text']) for row in rows]
        if not keys:return [],['EMPTY_OCR_VIEWPORT']
        old=self.previous
        if keys==old:return [],[]
        if old and len(keys)<=len(old) and any(old[i:i+len(keys)]==keys for i in range(len(old)-len(keys)+1)):
            return [],['VIEWPORT_OLDER_OR_AMBIGUOUS']
        overlap=0
        for length in range(1,min(len(old),len(keys))+1):
            if old[-length:]==keys[:length]:overlap=length
        self.previous=keys
        if not old:return rows,['CAPTURE_STARTED_MID_HISTORY']
        if not overlap:return rows,['LOG_OVERLAP_LOST']
        return rows[overlap:],[]


class Journal:
    def __init__(self, root):
        self.root=Path(root).resolve();self.root.mkdir(parents=True,exist_ok=True)
        self.lock=RLock();self.records=[];self.reviews={};self.tracker=ViewportTracker()
        self.roster={slot:{'player_id':slot} for slot in SLOTS}
        self._reset_state()
        self.path=self.root/'records.jsonl'
        if self.path.exists():
            for line in self.path.read_text(encoding='utf-8').splitlines():
                if line.strip():self.records.append(json.loads(line))
        self.review_path=self.root/'reviews.jsonl'
        if self.review_path.exists():
            for line in self.review_path.read_text(encoding='utf-8').splitlines():
                if line.strip():
                    review=json.loads(line);self.reviews[review['record_id']]=review
        self.viewport_path=self.root/'viewport.json'
        if self.viewport_path.exists():self.tracker.previous=json.loads(self.viewport_path.read_text(encoding='utf-8'))
        self.start_gap=bool(self.records)

    def _reset_state(self):
        self.builder=StateBuilder(list(SLOTS))
        self.known={slot:set() for slot in SLOTS}
        for slot in SLOTS:
            self.builder.players[slot]['alive']=None
            for key,value in self.roster[slot].items():
                if key!='player_id' and value is not None and key in FIELDS:
                    self.builder.players[slot][key]=deepcopy(value);self.known[slot].add(key)

    def set_roster(self, roster):
        with self.lock:
            replacement={slot:{'player_id':slot,**{k:v for k,v in roster.get(slot,{}).items()
                         if k in ('general_name','seat_id') and v not in ('',None)}} for slot in SLOTS}
            names=[p['general_name'] for p in replacement.values() if p.get('general_name')]
            if len(names)!=len(set(names)):raise ValueError('同名角色无法唯一绑定，请先留空')
            self.roster=replacement
            # A new binding must not rewrite any persisted historical snapshots.
            self._reset_state();self.start_gap=bool(self.records)

    def _apply(self, event):
        ev=deepcopy(event);bindings={p['general_name']:slot for slot,p in self.roster.items() if p.get('general_name')}
        unresolved=[]
        for field in ('player','target','victim'):
            value=ev.payload.get(field)
            if value:
                if value in bindings:ev.payload[field]=bindings[value]
                elif value not in SLOTS:unresolved.append(value)
        if unresolved:
            self._invalidate_dynamic()
            return ['UNBOUND_ACTOR:'+name for name in sorted(set(unresolved))]
        if ev.type=='UNPARSED':
            self._invalidate_dynamic()
            return ['UNPARSED_TEXT']
        actor=ev.payload.get('player') or ev.payload.get('victim')
        before=deepcopy(self.builder.players.get(actor,{}))
        # The legacy recorder expects DRAW.card for a single revealed card.
        if ev.type=='DRAW' and ev.payload.get('cards') and not ev.payload.get('card'):
            for card in ev.payload['cards']:
                child=deepcopy(ev);child.payload['card']=card;self.builder.apply(child)
        else:self.builder.apply(ev)
        self.builder.relations={}  # Attacks do not establish teams.
        if actor not in self.known:return []
        known=self.known[actor];player=self.builder.players[actor];payload=ev.payload
        if ev.type in ('DAMAGE','RECOVER'):
            known.add('hp')
        if ev.type=='DEATH':
            known.add('alive');player['known_hand']=[];player['equipment']=[];player['judge_zone']=[]
            player['hand_count']=None;known.discard('hand_count')
        if ev.type in ('DRAW','GAIN_FROM_DISCARD','USE_CARD','DISCARD_HAND','EQUIP'):
            count=before.get('hand_count')
            delta={'DRAW':payload.get('count',1),'GAIN_FROM_DISCARD':len(payload.get('cards',[])),
                   'DISCARD_HAND':-len(payload.get('cards',[])),'EQUIP':-1}.get(ev.type)
            material=payload.get('materials') or ([payload['card']] if payload.get('card') and not payload['card'].get('virtual') else [])
            if ev.type=='USE_CARD':
                delta=-len(material) if material else None
                hand=deepcopy(before.get('known_hand',[]))
                if not material:hand=[]
                for card in material:
                    for i,held in enumerate(hand):
                        if all(held.get(k)==card.get(k) for k in ('name','suit','rank')):
                            hand.pop(i);break
                player['known_hand']=hand
            if count is not None and delta is not None and count+delta>=0:
                player['hand_count']=count+delta;known.add('hand_count')
            else:
                player['hand_count']=None;known.discard('hand_count')
        return []

    def _invalidate_dynamic(self):
        # An unparsed line could have changed any resource. Preserve identity,
        # but never silently carry yesterday's HP/cards as this event's facts.
        for slot in SLOTS:
            self.known[slot].intersection_update(('general_name','general_id','seat_id','team','gender','kingdom'))
            player=self.builder.players[slot]
            player['known_hand']=[];player['equipment']=[];player['judge_zone']=[]
            player['hp']=None;player['hp_known']=False;player['hand_count']=None

    def snapshot(self):
        source=self.builder.snapshot();players={}
        for slot in SLOTS:
            p=source['players'][slot];known=self.known[slot]
            result={'player_id':slot,'screen_position':slot}
            for field in FIELDS:result[field]=deepcopy(p.get(field)) if field in known else None
            result['known_hand']=deepcopy([c for c in p.get('known_hand',[]) if not c.get('unknown_card_token')
                and c.get('face_status')!='INCOMPLETE_OR_NOT_IN_CONFIGURED_POOL'])
            result['known_equipment']=deepcopy(p.get('equipment',[]))
            result['known_judge_zone']=deepcopy(p.get('judge_zone',[]))
            result['unknown_fields']=[key for key in FIELDS if key not in known]
            players[slot]=result
        return {'players':players,'round':source['round'],'current_turn_player':source['current_turn_player'],
                'current_phase':None if source['current_phase']=='UNKNOWN' else source['current_phase'],
                'complete':False,'basis':'OBSERVED_LOG_RECONSTRUCTION','state_timing':'AFTER_THIS_EVENT',
                'hidden_information':'UNKNOWN_UNLESS_OBSERVED'}

    def ingest(self, rows, evidence, screen=None):
        with self.lock:
            new,gaps=self.tracker.advance(rows)
            if not new:return {'added':[],'issues':gaps}
            if self.start_gap:gaps.append('COLLECTOR_OR_ROSTER_RESTARTED');self.start_gap=False
            if 'LOG_OVERLAP_LOST' in gaps or 'COLLECTOR_OR_ROSTER_RESTARTED' in gaps:self._reset_state()
            appended=[]
            for index,row in enumerate(new):
                event=parse_observed(row['text']);issues=self._apply(event)
                number=len(self.records)+1
                record={'record_id':f'R{number:07d}','sequence':number,'captured_at':evidence.get('captured_at',stamp()),
                        'text':compact(row['text']),'raw_text':row['text'],'event':event.to_dict(),
                        'state_after':self.snapshot(),'screen_observation':deepcopy(screen or {}),
                        'snapshot_alignment':'EVENT_RECONSTRUCTED_PARTIAL_SCREEN_TIME_NOT_EQUAL_EVENT_TIME',
                        'evidence':deepcopy(evidence),'segments':deepcopy(row.get('segments',[])),
                        'issues':sorted(set(issues+gaps)),
                        'recognition':{'engine':evidence.get('engine','WINDOWS_LOCAL_OCR'),'ocr_confidence':None,
                                       'parse_status':'UNPARSED' if event.type=='UNPARSED' else 'PARSED',
                                       'review':'UNREVIEWED'},
                        'model_api_calls':0,'automatic_play_enabled':False,'training_eligible':False}
                if evidence.get('screen_positions_confirmed') is False:
                    for player in record['state_after']['players'].values():player['screen_position']=None
                # The JSON serialization boundary freezes every record independently.
                frozen=json.loads(json.dumps(record,ensure_ascii=False))
                with self.path.open('a',encoding='utf-8') as stream:
                    stream.write(json.dumps(frozen,ensure_ascii=False)+'\n');stream.flush()
                self.records.append(frozen);appended.append(frozen['record_id'])
            temporary=self.viewport_path.with_suffix('.next.json')
            temporary.write_text(json.dumps(self.tracker.previous,ensure_ascii=False),encoding='utf-8')
            temporary.replace(self.viewport_path)
            return {'added':appended,'issues':gaps}

    def append_structured(self, event, state):
        """Persist an already assembled event + aligned immutable state.

        No text parsing, legacy reduction, rule execution or historical backfill.
        Identical event/state retries are idempotent, including after restart.
        """
        from sgs_core.common.pipeline_contracts import ObservedEvent, ObservedState, to_dict
        if not isinstance(event, ObservedEvent) or not isinstance(state, ObservedState):
            raise ValueError('structured_contract_objects_required')
        if (event.session_id != state.session_id
                or state.frame_id != event.evidence.frame_ids[-1]
                or event.event_id not in state.source_event_ids):
            raise ValueError('structured_event_state_alignment_mismatch')
        event_data, state_data = to_dict(event), to_dict(state)
        with self.lock:
            previous = [r for r in self.records if r.get('structured_event', {}).get('session_id') == event.session_id]
            for row in previous:
                if row['structured_event']['event_id'] == event.event_id:
                    if row['structured_event'] != event_data or row['state_after'] != state_data:
                        raise ValueError('structured_event_id_changed')
                    return {'added': [], 'record_id': row['record_id'], 'duplicate': True}
                old_state = row['state_after']
                if state.revision < old_state['revision']:
                    raise ValueError('structured_state_revision_regressed')
                if state.revision == old_state['revision'] and state_data != old_state:
                    raise ValueError('structured_state_revision_changed')
                old_event = row['structured_event']
                if old_event['evidence']['time_domain'] != event.evidence.time_domain:
                    raise ValueError('structured_clock_changed')
                if event.evidence.end_ns < old_event['evidence']['end_ns']:
                    raise ValueError('structured_event_time_regressed')
            number = len(self.records) + 1
            record = {'record_id': f'R{number:07d}', 'sequence': number,
                'captured_at': stamp(), 'text': '', 'raw_text': '',
                'event': {'type': event.event_type, 'payload': event_data},
                'structured_event': event_data, 'state_after': state_data,
                'screen_observation': {},
                'snapshot_alignment': 'FRAME_END_STATE_EVENT_ORDER_UNKNOWN' if len(state.source_event_ids) > 1
                    else 'STRUCTURED_EVENT_ALIGNED_FRAME_STATE',
                'evidence': to_dict(event.evidence), 'segments': [], 'issues': [],
                'recognition': {'engine': 'LOCAL_STRUCTURED_OBSERVATION', 'ocr_confidence': None,
                    'parse_status': 'STRUCTURED', 'review': 'UNREVIEWED'},
                'model_api_calls': 0, 'automatic_play_enabled': False, 'training_eligible': False}
            frozen = json.loads(json.dumps(record, ensure_ascii=False))
            with self.path.open('a', encoding='utf-8') as stream:
                stream.write(json.dumps(frozen, ensure_ascii=False) + '\n')
                stream.flush()
            self.records.append(frozen)
            # Switching back to old text input must not reuse a pre-structured state.
            self.start_gap = True
            return {'added': [frozen['record_id']], 'record_id': frozen['record_id'], 'duplicate': False}

    def review(self, record_id, verdict, expected_text=''):
        if verdict not in ('CORRECT','INCORRECT','UNSURE'):raise ValueError('无效核验结果')
        with self.lock:
            if not any(r['record_id']==record_id for r in self.records):raise KeyError(record_id)
            value={'record_id':record_id,'verdict':verdict,'expected_text':expected_text[:4000],
                   'reviewed_at':stamp(),'source':'USER_REVIEW'}
            with self.review_path.open('a',encoding='utf-8') as stream:stream.write(json.dumps(value,ensure_ascii=False)+'\n')
            self.reviews[record_id]=value
            return deepcopy(value)

    def metrics(self):
        with self.lock:
            correct=sum(v['verdict']=='CORRECT' for v in self.reviews.values())
            incorrect=sum(v['verdict']=='INCORRECT' for v in self.reviews.values())
            checked=correct+incorrect
            return {'records':len(self.records),'parsed':sum(r['event']['type']!='UNPARSED' for r in self.records),
                    'reviewed_correct':correct,'reviewed_incorrect':incorrect,
                    'reviewed_unsure':sum(v['verdict']=='UNSURE' for v in self.reviews.values()),
                    'reviewed_exact_accuracy':correct/checked if checked else None,
                    'accuracy_scope':'USER_REVIEWED_ROWS_ONLY','automatic_play_enabled':False,'model_api_calls':0}

    def summaries(self):
        with self.lock:
            return [{'record_id':r['record_id'],'sequence':r['sequence'],'text':r['text'],
                     'type':r['event']['type'],'round':r['state_after'].get('round'),
                     'captured_at':r['captured_at'],'issues':r['issues'],
                     'review':deepcopy(self.reviews.get(r['record_id']))} for r in self.records]

    def get(self, record_id):
        with self.lock:
            row=next(r for r in self.records if r['record_id']==record_id)
            return {**deepcopy(row),'review':deepcopy(self.reviews.get(record_id))}
