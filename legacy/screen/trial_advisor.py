from sgs_core.paths import PROJECT_ROOT  # noqa: E402
"""Conditional basic-card advice from explicitly corrected video observations.

This is NOT GameWorld reconstruction or a legal-action authority. Opponent card
identities remain unknown. Uses existing structured card contracts and local
heuristic scoring; never aliases characters or dispatches input.
"""
from copy import deepcopy
import hashlib
import json
from pathlib import Path

from 决策引擎.play_policy import evaluate_play
from 世界模型.card_models import rule_for, registry

ROOT = PROJECT_ROOT
BASE_NAMES = ('杀', '火杀', '雷杀', '桃', '无中生有', '酒')
SUPPORTED = tuple(BASE_NAMES) + tuple(n for n, r in registry().items()
                                    if any(e['op'] == 'EQUIP' for e in r['effects']))


def integer(value, label, low=0, high=99):
    if type(value) is not int or not low <= value <= high:
        raise ValueError(f'{label}必须填写{low}～{high}之间的整数')
    return value


def advise(snapshot):
    if snapshot.get('confirmed') is not True or snapshot.get('phase') != 'PLAY':
        raise ValueError('请先核对当前画面，并确认现在是自己的出牌阶段')
    raw_players = snapshot.get('players', [])
    if len(raw_players) != 4 or {p.get('id') for p in raw_players} != {'P1','P2','P3','P4'}:
        raise ValueError('需要完整填写四名角色的公开状态')
    players = {}
    for p in raw_players:
        pid = p['id']
        hp = integer(p.get('hp'), f'{pid}体力', 0, 20)
        maximum = integer(p.get('max_hp'), f'{pid}体力上限', 1, 20)
        if hp > maximum:
            raise ValueError(f'{pid}体力不能超过上限')
        team = integer(p.get('team'), f'{pid}阵营', 0, 1)
        count = integer(p.get('hand_count'), f'{pid}手牌数量', 0, 99)
        general = p.get('general_id')
        if not isinstance(general, str) or not general.strip() or len(general) > 100:
            raise ValueError(f'{pid}请填写画面中的真实武将名或完整ID')
        equipment = p.get('equipment', [])
        if not isinstance(equipment, list) or len(equipment) > 4:
            raise ValueError(f'{pid}装备格式不正确')
        equips = []
        for i, name in enumerate(equipment):
            if name not in registry() or not any(e['op'] == 'EQUIP' for e in rule_for(name)['effects']):
                raise ValueError(f'不支持的装备：{name}')
            equips.append(dict(uid=f'{pid}:equipment:{i}', name=name,
                               category=rule_for(name)['category']))
        players[pid] = dict(player_id=pid, seat=int(pid[1:]), team=team, hp=hp,
            max_hp=maximum, alive=hp > 0, hand_count=count, hand=[], equipment=equips,
            judge=[], chained=p.get('chained') is True, template_id=general,
            skills=[], disabled_skills=[], rules={'hand_limit':hp},
            in_range=p.get('in_range') is True, label=p.get('label', pid))
    own = players['P1']
    if sum(p['team'] == own['team'] for p in players.values()) != 2:
        raise ValueError('2v2需要两名我方、两名对方，请核对队伍')
    if not own['alive']:
        raise ValueError('当前只支持自己存活时的普通出牌阶段')
    hand = snapshot.get('hand', [])
    if not isinstance(hand, list) or len(hand) > 40 or own['hand_count'] != len(hand):
        raise ValueError('自己的手牌数量须与下方已核对的手牌行数一致（最多40张）')
    excluded = []
    for i, c in enumerate(hand):
        if not isinstance(c, dict) or c.get('confirmed') is not True:
            raise ValueError('每张手牌必须经过人工确认，不能直接采纳识别候选')
        name = c.get('name')
        if name not in registry():
            raise ValueError(f'未知牌名：{name}')
        suit, rank = c.get('suit'), c.get('rank')
        if suit not in (None, '', 'spade', 'club', 'heart', 'diamond'):
            raise ValueError('花色格式不正确')
        if rank not in (None, ''):
            integer(rank, '点数', 1, 13)
        own['hand'].append(dict(uid=f'manual:{i}',name=name,suit=suit or None,rank=rank or None,
            color='red' if suit in ('heart','diamond') else 'black' if suit in ('spade','club') else None,
            category=rule_for(name)['category']))
    slash_used = integer(snapshot.get('slash_used'), '本阶段已使用杀次数', 0, 99)
    wine_used = integer(snapshot.get('wine_used'), '本回合已使用酒次数', 0, 99)
    # No guessed hidden hands, draws, character skills or canonical runtime world.
    observation = dict(viewer='P1',revision=1,players=players,character_models={},
                       phase={'phase':'PLAY'},decision_window={},response_windows=[],dying=[])
    actions = []

    def add(kind, name=None, uid=None, targets=()):
        params = dict(targets=list(targets))
        if uid:
            params['uid'] = uid
        if name:
            params['name'] = name
        row = dict(actor='P1',revision=1,type=kind,operation='use_card' if uid else 'end_phase',
                   parameters=params)
        row['action_id'] = 'conditional:' + hashlib.sha256(json.dumps(row,sort_keys=True).encode()).hexdigest()[:16]
        actions.append(row)

    for c in own['hand']:
        name = c['name']
        if name not in SUPPORTED:
            excluded.append(dict(name=name,reason='此版不比较该牌的主动用法；响应牌保留'))
            continue
        rule = rule_for(name)
        if not any(a.get('event') == 'PHASE_ACTIVE_WINDOW' and a.get('phase') == 'PLAY'
                   for a in rule['activation']):
            continue
        if name in ('杀','火杀','雷杀'):
            if slash_used:
                excluded.append(dict(name=name,reason='本阶段已用杀；此版不推导额外次数技能或装备联动'))
                continue
            for pid, target in players.items():
                if target['alive'] and pid != 'P1' and target['team'] != own['team'] and target['in_range']:
                    add('USE_CARD', name,c['uid'],[pid])
            if not any(a['parameters'].get('uid') == c['uid'] for a in actions):
                excluded.append(dict(name=name,reason='尚无人工确认在攻击范围内的存活对手'))
        elif name == '桃':
            if own['hp'] < own['max_hp']:
                add('USE_CARD',name,c['uid'],['P1'])
            else:
                excluded.append(dict(name=name,reason='自己未受伤；保留救援'))
        elif name == '酒':
            if wine_used == 0:
                add('USE_CARD',name,c['uid'],['P1'])
            else:
                excluded.append(dict(name=name,reason='本回合已用酒；此版不推导额外次数'))
        else:
            add('USE_CARD',name,c['uid'],['P1'] if name == '无中生有' else [])
    add('END_PLAY_PHASE')
    packet = evaluate_play(observation, actions)
    packet['candidate_scope'] = 'CONDITIONAL_BASE_CARD_SUBSET_NOT_LEGAL_ACTION_SET'
    packet['complete_skill_chain_projection'] = False
    packet['complete_comparison'] = False
    for row in packet['candidates']:
        row['skill_chain_projection_complete'] = False
        row['unknowns'].append('CHARACTER_SKILLS_NOT_PROJECTED_IN_TRIAL')
    assessed = [r for r in packet['candidates'] if r['score'] is not None]
    ordered = sorted(assessed,key=lambda r:(r['score'],r['type']=='END_PLAY_PHASE'),reverse=True)
    by_id = {a['action_id']:a for a in actions}
    labels = {pid:p['label'] for pid,p in players.items()}

    def describe(row):
        action = by_id[row['action_id']]
        params = action['parameters']; name = params.get('name')
        targets = params.get('targets',[])
        text = ('在本版已比较的用法中，倾向保留手牌' if not name else
                '使用'+name+(' → '+'、'.join(labels[p] for p in targets) if targets and targets != ['P1'] else ''))
        explanations = {'无中生有':'基础效果为摸两张；摸到什么和无懈响应未知',
                        '桃':'自己已受伤，基础效果恢复一点体力',
                        '酒':'仅当之后有可用杀时考虑；不承诺后续命中',
                        '杀':'基础伤害收益依赖对方未成功响应，不能当作必定命中',
                        '火杀':'属性伤害还受连环、装备和技能影响，需额外核对',
                        '雷杀':'属性伤害还受连环、装备和技能影响，需额外核对'}
        return dict(text=text,score=row['score'],card_name=name,targets=targets,
                    reason=explanations.get(name,'局部启发式比较，未覆盖武将技能及所有装备联动'),
                    rule_ref=row.get('rule_ref'),unknowns=row['unknowns'],terms=row['terms'])
    warnings = ['这是人工纠正局面的条件性基础牌建议，不是全量合法动作、完整武将决策或最优策略。',
                '未推断或填充对手手牌；武将名字原样保留，未将谋/极版替换为普通版。',
                '出牌次数、距离、阵营、状态必须由你核对；技能、判定区和未填写状态可能改变结论。']
    if excluded:
        warnings.append('存在未纳入比较的牌或用法，不能把保留手牌理解为整个游戏应当结束出牌。')
    result = dict(status='CONDITIONAL_ADVICE',recommendation=describe(ordered[0]),
                alternatives=[describe(r) for r in ordered[1:5]],warnings=warnings,excluded=excluded,
                executable=False,legal_action_set_complete=False,model_api_calls=0,
                manual_snapshot=deepcopy(snapshot),evaluation_audit=packet)
    if snapshot.get('skill_mode') is True:
        from .trial_skill_adapter import project
        result['skill_advice'] = project(snapshot)
    return result
