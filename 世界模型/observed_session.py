"""Observed partial rule session: no invented deck, hidden cards or game history."""
from copy import deepcopy
from types import SimpleNamespace
import math

from .runtime_compiler import load_character
from .standard_runtime import StandardRuntime
from .program_registry import resolve_program


class MissingObservation(ValueError):
    pass


class ObservedRuleSession:
    def __init__(self, model_root):
        self.model_root=model_root
        self.players={f'P{i}':{} for i in range(1,5)}
        self.time_seconds=-1
        self.revision=0
        self.events=[]

    def update(self, seconds, observations):
        if type(seconds) not in (int,float) or not math.isfinite(seconds) or seconds<self.time_seconds:
            raise ValueError('observations must move forward in video time')
        if not isinstance(observations,dict) or any(p not in self.players for p in observations):
            raise ValueError('unknown player observation')
        next_players=deepcopy(self.players)
        if seconds>self.time_seconds:
            for fields in next_players.values():
                for key,field in fields.items():
                    deadline=field.get('valid_until_seconds')
                    expired=seconds>deadline if deadline is not None else key not in ('general_id','team','seat_id')
                    if expired and field.get('status')=='CONFIRMED':
                        field['status']='STALE'
        changes=[]
        for pid,fields in observations.items():
            for key,field in fields.items():
                if not isinstance(field,dict) or field.get('status') not in ('CONFIRMED','UNKNOWN','CANDIDATE','STALE'):
                    raise ValueError('observation status is required')
                if field['status']=='CONFIRMED' and (field.get('value') is None or not field.get('source')):
                    raise ValueError('confirmed facts need value and source')
                deadline=field.get('valid_until_seconds')
                if deadline is not None and (type(deadline) not in (int,float) or not math.isfinite(deadline)
                        or (field['status']=='CONFIRMED' and deadline<seconds)):
                    raise ValueError('invalid confirmed observation interval')
                value=field.get('value')
                if key in ('hp','max_hp','hand_count') and value is not None and (type(value) is not int or value<0 or value>99):
                    raise ValueError('invalid observed count')
                prior=self.players[pid].get(key)
                if prior and prior.get('status') in ('CONFIRMED','STALE') and field['status']=='CONFIRMED' and prior.get('value')!=value:
                    changes.append(dict(type='OBSERVED_FIELD_CHANGED',player=pid,field=key,
                        before=prior['value'],after=value,time_seconds=seconds,cause='UNKNOWN'))
                next_players[pid][key]=deepcopy(field)
        if next_players==self.players and seconds==self.time_seconds:return self.snapshot()
        self.players=next_players;self.time_seconds=seconds;self.revision+=1
        self.events.extend(changes)
        return self.snapshot()

    def field(self, player, name):
        field=self.players[player].get(name,{})
        if field.get('status')!='CONFIRMED':raise MissingObservation(player+'.'+name)
        return field['value']

    def query(self, player, property):
        """Only pure public queries; no claim that a full action set exists."""
        if property not in ('hand_limit','attack_range','slash_limit'):
            raise ValueError('unsupported observed rule query')
        try:
            tid=self.field(player,'general_id')
            template=load_character(self.model_root,tid)
            hp=self.field(player,'hp')
            equipment=self.field(player,'equipment')
            enabled=self.field(player,'skills_enabled')
            if type(enabled) is not bool or not isinstance(equipment,list):raise ValueError('invalid public skill/equipment facts')
            if equipment:
                raise MissingObservation('装备效果尚需接入完整规则查询')
            # Active/temporary modifiers must be explicitly supplied. A blank
            # history must not silently turn a boosted hand limit into base HP.
            modifiers=self.field(player,'turn_modifiers')
            if not isinstance(modifiers,list):raise ValueError('invalid turn modifiers')
            runtime=StandardRuntime()
            entity=SimpleNamespace(alive=hp>0,character=SimpleNamespace(template_id=tid,
                acquired_skills=[],disabled_skills=[] if enabled else [s['skill_id'] for s in template['skills']]),equipment_slots={})
            world=SimpleNamespace(players={player:entity},templates={tid:template},modifiers=[])
            for skill in template['skills']:
                program=resolve_program(skill['skill_id'],skill['name'],template_id=tid,
                    general_id=template['general_id'],executable_ir=skill['executable_ir'])
                if any(q.get('when') for q in program.get('queries',[])):
                    raise MissingObservation('条件规则查询所需上下文尚未确认')
                runtime.installed[(player,skill['skill_id'])]={'program':program}
            base={'hand_limit':hp,'attack_range':1,'slash_limit':1}[property]
            provenance=[]
            value=runtime.query(world,property,player,base,provenance=provenance)
            for modifier in modifiers:
                if modifier.get('property')!=property:continue
                if modifier.get('operation') not in ('ADD','SET') or type(modifier.get('value')) is not int:
                    raise ValueError('invalid confirmed rule modifier')
                value=modifier['value'] if modifier['operation']=='SET' else value+modifier['value']
            return dict(status='RULE_QUERY_AVAILABLE',property=property,value=value,
                template_id=tid,provenance=provenance,revision=self.revision,
                source='EXISTING_SOURCE_BOUND_RULE_RUNTIME',legal_action_set_complete=False)
        except MissingObservation as error:
            return dict(status='MISSING_FACTS',property=property,missing=[str(error)],revision=self.revision,
                        legal_action_set_complete=False)

    def snapshot(self):
        return dict(schema='observed-rule-session/1',revision=self.revision,time_seconds=self.time_seconds,
            players=deepcopy(self.players),events=deepcopy(self.events),
            hidden_hands='UNKNOWN_NOT_CREATED',deck_order='UNKNOWN_NOT_CREATED',
            legal_action_set_complete=False)
