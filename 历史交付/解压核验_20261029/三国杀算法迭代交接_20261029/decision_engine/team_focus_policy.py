"""Observation-only team focus and critical rescue preservation.

These are conditional heuristic preferences, never extra legal permissions or
confirmed future teammate actions. Unassessed base candidates stay unassessed.
"""
from copy import deepcopy
from .play_policy import evaluate_play, choose_action
from world_model.action_context import skill_model

SLASH={'杀','火杀','雷杀'}


def _name(card):
    return card.get('effective',card).get('name')


def evaluate_team_play(observation, actions):
    result=evaluate_play(observation,actions)
    actor=observation['viewer'];players=observation['players'];own=players[actor]
    allies=[pid for pid,p in players.items() if p['alive'] and p['team']==own['team']]
    enemies=[pid for pid,p in players.items() if p['alive'] and p['team']!=own['team']]
    pressure={}
    for pid in enemies:
        p=players[pid]
        support=0
        for ally in allies:
            if ally==actor:continue
            ally_state=players[ally]
            visible_slashes=sum(_name(c) in SLASH for c in ally_state.get('hand',[]))
            distance=observation.get('distances',{}).get(ally,{}).get(pid)
            attack_range=ally_state.get('rules',{}).get('attack_range')
            if distance is not None and attack_range is not None and distance<=attack_range:
                support+=min(2,visible_slashes)*.3
        pressure[pid]=min(1.5,max(0,p['max_hp']-p['hp'])*.25+(0.4 if p['hand_count']==0 else 0)+support)
    threatened=[pid for pid in allies if players[pid]['hp']<=1]
    for row in result['candidates']:
        if row['score'] is None:continue
        facts=row['facts'];targets=[t['player_id'] for t in facts['targets']]
        if facts['selected_name'] in SLASH and row['score']>0 and len(targets)==1 and targets[0] in pressure:
            points=pressure[targets[0]]
            row['terms'].append(dict(kind='CONDITIONAL_TEAM_FOCUS',points=points,target=targets[0]))
            row['unknowns']=sorted(set(row['unknowns']+['TEAMMATE_FUTURE_ACTION_NOT_CONFIRMED']))
            row['score']+=points
        # Pay an extra opportunity cost only when converting/discarding the last
        # visible Peach for another effect. Playing Peach itself remains healing.
        spent=[m for m in facts['selected_cards'] if m.get('owner')==actor and m.get('card',{}).get('name')=='桃']
        peaches=[c for c in own.get('hand',[]) if _name(c)=='桃']
        model=skill_model(observation,facts.get('skill_id')) or {}
        team_transfer=(any(e.get('op')=='TRANSFER_SELECTED' for e in model.get('executable_ir',{}).get('effects',[]))
                       and targets and all(pid in allies for pid in targets))
        if threatened and spent and len(spent)==len(peaches) and facts['selected_name']!='桃' and not team_transfer:
            points=-2.0
            row['terms'].append(dict(kind='LAST_PEACH_TEAM_SURVIVAL_RESERVE',points=points,threatened_allies=threatened))
            row['score']+=points
    result.update(policy='team_focus_v1',team_pressure=pressure,threatened_allies=threatened)
    return result


def choose_team_action(observation, actions):
    active=(observation.get('phase',{}).get('phase')=='PLAY' and not any(
        observation.get(key) for key in ('decision_window','response_windows','dying'))
        and any(a['type']=='END_PLAY_PHASE' for a in actions))
    if not active:return choose_action(observation,actions)
    result=evaluate_team_play(observation,actions)
    rows=[r for r in result['candidates'] if r['score'] is not None]
    if not rows:raise ValueError('no_assessed_play_action')
    selected=max(rows,key=lambda r:(r['score'],r['type']=='END_PLAY_PHASE',-len(r['unknowns']),r['action_id']))
    result['chosen_action_id']=selected['action_id']
    return deepcopy(next(a for a in actions if a['action_id']==selected['action_id'])),result


class TeamFocusPolicy:
    name='team_focus_v1'
    def choose(self,world,player,actions):
        return choose_team_action(world.observe(player),actions)
