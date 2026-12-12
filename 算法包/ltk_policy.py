# -*- coding: utf-8 -*-
"""ltk（新月杀）决策策略：给定 client + 座位，输出与 ltk `suggest_action` 同 schema 的建议。

用途：
    1) 影子对局里替换 `client.call("suggest_action", seat)`——只读，不推进；
    2) 自测时作为我方座位策略（配合 apply 推进）。

设计：
    - 只读 observe(seat) / legal_actions(seat)，不写状态；
    - 牌堆账本 + 敌方留牌信念（闪/桃/无懈/杀/酒）；
    - 候选按“期望团队收益”打分，输出可解释 reason；
    - 处理不了/无候选时返回 ok=False，由调用方回退，不猜。
"""
from __future__ import annotations

import json
import os
from collections import Counter
from pathlib import Path

from .config import (
    AI_OVERRIDE_MARGIN, AI_OVERRIDE_MIN, CARD_VALUE, DRAW_VALUE,
    ELIMINATION_BONUS, END_PLAY_THRESHOLD, HP_VALUE, RESCUE_DISCOUNT,
    THREAT_WEIGHTS,
)

ROOT = Path(__file__).resolve().parents[1]
GOLDEN = ROOT / '卡牌数据' / 'golden_2v2.json'

SLASH = {'杀', '火杀', '雷杀'}
DODGE = {'闪'}
RESCUE = {'桃'}
NULLIFY = {'无懈可击'}


def threat_of(arch) -> float:
    tags = (arch or {}).get('tags') or {}
    quality = (arch or {}).get('quality') or {}
    total = 0.0
    for tag, weight in THREAT_WEIGHTS.items():
        total += weight * tags.get(tag, 0.0) * quality.get(tag, 0.5)
    return round(total, 2)


def _load_deck():
    try:
        data = json.loads(GOLDEN.read_text(encoding='utf-8'))
    except Exception:
        return None
    names = []
    for c in data.get('copies') or ():
        name = c.get('printed_name')
        if name:
            names.append(name)
    return Counter(names) if names else None


DECK = _load_deck()


def _face(card):
    return {
        'id': card.get('id'),
        'name': card.get('name'),
        'suit': card.get('suit'),
        'number': card.get('number'),
        'sub_type': card.get('sub_type'),
        'type': card.get('type'),
        'skill_names': card.get('skill_names') or [],
    }


class View:
    """从 ltk state 提取决策所需的最小视图。"""

    def __init__(self, state, seat):
        self.state = state or {}
        self.seat = seat
        players = self.state.get('players') or []
        self.players = {p.get('seat'): p for p in players if isinstance(p, dict)}
        self.pid2seat = {p.get('player_id'): p.get('seat') for p in players if isinstance(p, dict)}
        self.seat2pid = {s: pid for pid, s in self.pid2seat.items() if pid is not None}
        me = self.players.get(seat) or {}
        self.me = me
        self.team = me.get('team')
        self.allies = [s for s, p in self.players.items() if p.get('team') == self.team]
        self.enemies = [s for s, p in self.players.items()
                        if p.get('team') is not None and p.get('team') != self.team
                        and p.get('alive', True)]
        self.discard = [c.get('name') for c in (self.state.get('discard_pile') or ())
                        if isinstance(c, dict) and c.get('name')]
        self.draw_count = int(self.state.get('draw_pile_count') or 0)
        self.current = (self.state.get('current') or {}).get('seat')
        self.phase = self.state.get('phase')
        self.known = self._known_cards()
        self.pool = self._unknown_pool()
        self.triggers = self._load_triggers()

    def _load_triggers(self):
        from .triggers import TriggerIndex
        enemy_names, ally_names = {}, {}
        for s in self.enemies:
            name = (self.players.get(s) or {}).get('general_name') or ''
            if name:
                enemy_names[s] = name
        for s in self.allies:
            if s == self.seat:
                continue
            name = (self.players.get(s) or {}).get('general_name') or ''
            if name:
                ally_names[s] = name
        self.ally_triggers = TriggerIndex.for_general_names(ally_names)
        return TriggerIndex.for_general_names(enemy_names)

    def ally_damage_benefit(self, seat):
        return self.ally_triggers.damage_risk(seat)

    def ally_card_loss_benefit(self, seat, zone='hand'):
        return self.ally_triggers.card_loss_risk(seat, zone)

    def ally_target_benefit(self, seat):
        return self.ally_triggers.target_risk(seat)

    def ally_response_benefit(self, seat):
        return self.ally_triggers.response_risk(seat)

    def ally_has_dodge(self, seat):
        hand = (self.players.get(seat) or {}).get('hand') or ()
        return any(c.get('name') in DODGE for c in hand)

    def archetype(self, seat):
        """本局该座位的武将类型标签（从 IR 推导，缓存）。"""
        cache = getattr(self, '_arch_cache', None)
        if cache is None:
            cache = self._arch_cache = {}
        if seat not in cache:
            from .archetypes import classify
            from .triggers import runtime_skills
            name = (self.players.get(seat) or {}).get('general_name') or ''
            cache[seat] = classify(runtime_skills(name))
        return cache[seat]

    def seat_value(self, seat):
        """座次价值：1 先手、2/3 连招、4 起手 5 张且后手。"""
        from .positions import seat_score
        arch = self.archetype(seat)
        return seat_score(seat, arch.get('tags'), arch.get('quality'))

    def kill_potential(self, seat):
        """本回合手里可对该目标造成的期望伤害（粗略，用于发现减员路线）。"""
        from .cards import profile_for
        player = self.players.get(seat) or {}
        hand_count = int(player.get('hand_count') or 0)
        total = 0.0
        has_wine = False
        has_slash = False
        for card in self.me.get('hand') or ():
            profile = profile_for(card.get('name'))
            if not profile or not profile.damage:
                continue
            names = set(profile.response_names)
            hit = 1 - self.has_prob(names, hand_count, scale=1.25) if names else 0.8
            total += profile.damage * hit
            has_slash = has_slash or bool(names)
            has_wine = has_wine or profile.wine
        if has_wine and has_slash:
            total += 1.0
        return round(total, 2)

    def dependency(self, seat):
        """对手依赖档案（靠什么运转），按技能 IR 缓存。"""
        cache = getattr(self, '_dep_cache', None)
        if cache is None:
            cache = self._dep_cache = {}
        if seat not in cache:
            from .dependence import dependency_profile
            from .triggers import runtime_skills
            name = (self.players.get(seat) or {}).get('general_name') or ''
            cache[seat] = dependency_profile(runtime_skills(name))
        return cache[seat]

    def deny_value(self, seat):
        """拆/顺掉对手依赖牌的期望收益。"""
        dep = self.dependency(seat)
        hand_count = int((self.players.get(seat) or {}).get('hand_count') or 0)
        if hand_count <= 0:
            return 0.0
        if dep.get('names'):
            probability = self.has_prob(dep['names'], hand_count)
        elif dep.get('multi_target'):
            probability = 0.4
        else:
            return 0.0
        payoff = 1.5 + 0.5 * dep.get('damage_payoff', 0.0) + (0.8 if dep.get('multi_target') else 0.0)
        return round(probability * payoff, 2)

    def play_phase_value(self, seat):
        from .triggers import listeners, norm_stage, runtime_skills
        player = self.players.get(seat) or {}
        name = player.get('general_name') or ''
        value = 1.0 + 0.3 * min(int(player.get('hand_count') or 0), 6)
        for skill in runtime_skills(name):
            ir = skill.get('executable_ir') or {}
            nodes = listeners(ir)
            if not nodes:
                value += 1.2                      # 主动技只能在自己出牌阶段用
            for node in nodes:
                stage = norm_stage(node.get('stage') or '')
                if stage == 'PHASE_START_PLAY':
                    value += 0.8
                elif stage in ('CARD_USING', 'CARD_USE_END', 'CARD_USE_CONFIRMED',
                               'TARGET_CONFIRMED', 'PHASE_ACTIVE_WINDOW'):
                    value += 0.4
                for effect in node.get('effects') or ():
                    op = str((effect or {}).get('op') or '').upper()
                    if any(token in op for token in ('PHASE', 'QUEUE_TURN', 'INSERT_PHASE',
                                                     'EXTRA_TURN', 'SKIP_PHASE')):
                        value += 1.5
                    elif 'GRANT' in op:
                        value += 1.0
        return value

    def damage_risk(self, seat):
        return self.triggers.damage_risk(seat)

    def card_loss_risk(self, seat, zone='hand'):
        return self.triggers.card_loss_risk(seat, zone)

    def target_risk(self, seat):
        return self.triggers.target_risk(seat)

    def equip_exposure(self):
        return self.triggers.equip_exposure()

    def _known_cards(self):
        seen = Counter(self.discard)
        for p in self.players.values():
            for zone in ('hand', 'equipment', 'judge'):
                for c in p.get(zone) or ():
                    if isinstance(c, dict) and c.get('name'):
                        seen[c['name']] += 1
        return seen

    def _unknown_pool(self):
        """未知池 = 全牌堆 - 已见（含我方/队友手牌、装备、判定、弃牌堆）。"""
        if DECK is None:
            return None, 0
        rest = Counter(DECK)
        for name, count in self.known.items():
            if name in rest:
                rest[name] = max(0, rest[name] - count)
        total = sum(rest.values())
        return rest, total

    def enemy_hand_total(self):
        return sum(int((self.players.get(s) or {}).get('hand_count') or 0)
                   for s in self.enemies)

    def has_prob(self, names, hand_count, scale=1.0):
        pool, total = self.pool
        if not pool or total <= 0 or hand_count <= 0:
            return 0.0
        stock = sum(pool.get(n, 0) for n in names)
        if stock <= 0:
            return 0.0
        p = min(0.95, stock / total * scale)
        return 1.0 - (1.0 - p) ** hand_count

    def focus_target(self):
        """团队集火目标：敌人中血量最低、座次价值最高者。"""
        if not self.enemies:
            return None
        def key(seat):
            hp = int((self.players.get(seat) or {}).get('hp') or 0)
            # 1/4 队先打 2 号：他是 2、3 连动里先手的那一个
            return (hp, -self.seat_value(seat))
        return min(self.enemies, key=key)

    def rescue_prob(self, seat):
        team = (self.players.get(seat) or {}).get('team')
        mates = [s for s, p in self.players.items()
                 if p.get('team') == team and s != seat and p.get('alive', True)]
        hand = sum(int((self.players.get(s) or {}).get('hand_count') or 0) for s in mates)
        return min(0.9, self.has_prob({'桃'}, hand))

    def me_hp(self):
        return int(self.me.get('hp') or 0)

    def is_ally(self, seat):
        player = self.players.get(seat) or {}
        return player.get('team') == self.team


_SKILL_INDEX = {}
_IR_SKILLS = {}


def _skill_index(client):
    if _SKILL_INDEX:
        return _SKILL_INDEX
    try:
        generals = client.call('list_generals')['result'].get('generals') or []
    except Exception:
        return _SKILL_INDEX
    for general in generals:
        for skill in general.get('skills') or ():
            if skill.get('id'):
                _SKILL_INDEX[skill['id']] = {'name': skill.get('name'),
                                             'general': general.get('name')}
    return _SKILL_INDEX


def _ir_skills(general_name):
    if general_name in _IR_SKILLS:
        return _IR_SKILLS[general_name]
    from .triggers import runtime_skills
    table = {}
    for skill in runtime_skills(general_name):
        table[skill.get('name')] = skill
    _IR_SKILLS[general_name] = table
    return table


def _flatten_effects(ir):
    if not isinstance(ir, dict):
        return []
    effects = list(ir.get('effects') or ())
    for node in ir.get('listeners') or ():
        if isinstance(node, dict):
            effects.extend(node.get('effects') or ())
    return effects


class Policy:
    def __init__(self):
        self.last_reason = ''
        self._skill_uses = {}

    # ---------- 入口 ----------
    def suggest(self, client, seat):
        try:
            state = client.observe(seat)['state']
            la = client.legal_actions(seat=seat)
        except Exception as exc:                       # noqa: BLE001
            return {'ok': False, 'error': f'observe_failed:{exc}'}
        view = View(state, seat)
        command = la.get('command') or ''
        actions = la.get('actions') or []
        if command in ('PlayCard',):
            if (os.environ.get('SGS_ALGO_AI') == '1' or view.team == 1
                    or (os.environ.get('SGS_SEAT1_AI') == '1' and view.seat == 1)
                    or (os.environ.get('SGS_SEAT4_AI') == '1' and view.seat == 4)):
                # 2/3 号位 AI 本身更强，避免负收益覆盖
                ai_only = self._ai(client, seat, command)
                if ai_only:
                    return ai_only
            if os.environ.get('SGS_ALGO_PURE') == '1':
                pure = self._play(view, actions)
                if pure:
                    return pure
            return self._play_hybrid(client, view, actions, la)
        # 1/4 号位弃牌改用本地价值排序（可选，默认关闭）
        if (os.environ.get('SGS_DISCARD_LOCAL') == '1' and view.team == 0
                and command == 'AskForUseActiveSkill'):
            data = la.get('data')
            if isinstance(data, list) and 'discard' in str(data[0] if data else ''):
                local_discard = self._discard(view, actions, data)
                if local_discard:
                    return local_discard
        # 默认沿用引擎 AI；只有 AI 不可用时才用本地兜底，避免负收益覆盖。
        if os.environ.get('SGS_LOCAL_WINDOWS') != '1':
            ai = self._ai(client, seat, command)
            if ai is not None:
                return ai
        if command in ('AskForUseCard', 'AskForResponseCard'):
            return self._respond(view, actions, la.get('data'))
        if command == 'AskForUseActiveSkill':
            data = la.get('data')
            if isinstance(data, list) and 'discard' in str(data[0] if data else ''):
                return self._discard(view, actions, data) or self._cancel(command, '无可用主动技')
            return self._cancel(command, '无可用主动技')
        if command in ('AskForChoices', 'AskForCardChosen', 'AskForAG'):
            return self._choose(view, command, actions, la.get('data')) or self._cancel(command, '无评估')
        if not actions and command in ('AskForUseCard', 'AskForResponseCard'):
            return self._cancel(command, '无合法牌可出')
        choice = self._choose(view, command, actions, la.get('data'))
        if choice is None:
            return {'ok': False, 'error': 'no_assessed_choice'}
        return choice

    def _play_hybrid(self, client, view, actions, legal=None):
        """出牌阶段：引擎 AI 打底，本策略在“明确更优”时覆盖。"""
        active = self._active_skill_action(client, view, legal)
        if active is not None:
            return active
        ours = self._play(view, actions)
        try:
            ai = client.call('suggest_action', seat=view.seat)['result']
        except Exception:
            ai = None
        if not isinstance(ai, dict) or not ai.get('ok'):
            return ours
        if ours is None or ours.get('kind') != 'card':
            ai = dict(ai)
            ai['reason'] = f"引擎AI打底：{ai.get('reason') or ''}"
            return ai
        ai_card = ai.get('card') or {}
        ai_legal = next((a for a in actions if a.get('card_id') == ai_card.get('id')), None)
        if ai_legal is None:
            ai = dict(ai)
            ai['reason'] = f"引擎AI打底：{ai.get('reason') or ''}"
            return ai
        ai_targets = [view.pid2seat.get(t, t) for t in (ai.get('targets') or ())
                      if t in (ai_legal.get('legal_targets') or ())]
        ai_score, _ = self._score_play(view, ai_legal.get('card_name'), ai_legal.get('card_id'), ai_targets)
        our_score = float(ours.get('score') or -1e9)
        # 否决明显亏的 AI 出牌：结束出牌保牌
        if ours.get('kind') == 'cancel' and ai_score < -0.5:
            return ours
        # 1/4 队的 1 号位残血时保命：不再主动进攻，留闪/桃
        if (view.team == 0 and view.seat == 1 and view.me_hp() <= 2
                and ours.get('kind') == 'cancel'):
            return ours
        # 酒杀铺垫：手里有杀、对面有人 ≤2 血时，先喝酒
        if ours.get('kind') == 'card' and (ours.get('card') or {}).get('name') == '酒':
            low = min((int((view.players.get(s) or {}).get('hp') or 9) for s in view.enemies),
                      default=9)
            has_slash = any((c.get('name') in SLASH) for c in (view.me.get('hand') or ()))
            if has_slash and low <= 2:
                return ours
        margin = float(os.environ.get('SGS_ALGO_MARGIN', '2.0'))
        floor = float(os.environ.get('SGS_ALGO_MIN', '3.0'))
        if our_score >= max(floor, ai_score + margin) or our_score >= 0.5 * ELIMINATION_BONUS:
            return ours
        ai = dict(ai)
        ai['reason'] = f"引擎AI打底：{ai.get('reason') or ''}"
        return ai

    def _ai(self, client, seat, command):
        try:
            res = client.call('suggest_action', seat=seat)['result']
            if res.get('ok'):
                res = dict(res)
                res['reason'] = f"引擎AI打底：{res.get('reason') or ''}"
                return res
        except Exception:
            pass
        return None

    def _cancel(self, command, reason):
        return {'ok': True, 'command': command, 'kind': 'cancel', 'reason': reason}

    def _respond_hybrid(self, client, view, actions, data, command):
        if not actions:
            return self._cancel(command, '无合法响应，放弃')
        ours = self._respond(view, actions, data)
        if not ours or ours.get('kind') != 'card':
            return ours
        name = (ours.get('card') or {}).get('name')
        hp = view.me_hp()
        hand = view.me.get('hand') or ()
        if name == '桃' or name == '无懈可击':
            return ours
        if name == '闪':
            if hp <= 2 or sum(1 for c in hand if c.get('name') == '闪') > 1:
                return ours
        elif name in ('杀', '火杀', '雷杀'):
            if hp > 1 or sum(1 for c in hand if c.get('name') in ('杀', '火杀', '雷杀')) > 1:
                return ours
        return self._ai(client, view.seat, command) or ours

    def _skill_hybrid(self, client, view, actions, data, command):
        from .triggers import effect_utility, listeners, runtime_skills
        skill_name = ''
        if isinstance(data, list) and data:
            skill_name = str(data[0])
        meta = _skill_index(client).get(skill_name) or {}
        if meta.get('name'):
            skill_name = meta['name']
        skills = runtime_skills((view.me or {}).get('general_name') or '')
        for skill in skills:
            if str(skill.get('name') or '') != skill_name:
                continue
            ir = skill.get('executable_ir') or {}
            nodes = listeners(ir) or ([ir] if isinstance(ir, dict) else [])
            benefit = 0.0
            cost = 0.3
            for node in nodes:
                value, _ = effect_utility(node.get('effects') or ())
                benefit += value
                if node.get('optional') is False:
                    cost = 0.1
                if node.get('limit') or node.get('limited'):
                    cost += 0.2
                if any(str((e or {}).get('op')) == 'LOSE_HP' for e in (node.get('effects') or ())):
                    cost += HP_VALUE
            if benefit >= cost:
                return {'ok': True, 'command': command, 'kind': 'button', 'button': '1',
                        'reason': f'{skill_name}: 收益{benefit:.1f} ≥ 成本{cost:.1f}，发动'}
            return {'ok': True, 'command': command, 'kind': 'button', 'button': '0',
                    'reason': f'{skill_name}: 收益{benefit:.1f} < 成本{cost:.1f}，不发动'}
        return self._ai(client, view.seat, command) or {'ok': True, 'command': command,
                                                         'kind': 'button', 'button': '1',
                                                         'reason': '无IR，默认发动'}

    # ---------- 分派 ----------
    def _choose(self, view, command, actions, data):
        if command in ('PlayCard',):
            return self._play(view, actions)
        if command in ('AskForUseCard', 'AskForResponseCard'):
            return self._respond(view, actions, data)
        if command == 'AskForUseActiveSkill':
            return self._active_skill(view, actions, data)
        if command == 'AskForSkillInvoke':
            return self._skill_invoke(view, data)
        if command == 'AskForChoices':
            return self._choices(view, data)
        if command == 'AskForCardChosen':
            return self._card_chosen(view, data)
        if command == 'AskForAG':
            return self._pick_list(view, data)
        if command == 'DiscardCard':
            return self._discard(view, actions, data)
        if command in ('EmptyRequest',):
            return {'ok': True, 'command': command, 'kind': 'cancel', 'reason': '空请求'}
        return None

    # ---------- 出牌 ----------
    def _active_skill_action(self, client, view, legal):
        """主动技：按 IR 的结构化费用/次数/效果算收益，不按技能名。"""
        if os.environ.get('SGS_ACTIVE_SKILLS') == '0':
            return None
        try:
            skills = ((legal or {}).get('ui_candidates') or {}).get('skills') or []
            if not skills:
                return None
            meta = _skill_index(client)
            general = (view.me or {}).get('general_name') or ''
            ir_table = _ir_skills(general)
            key_base = (view.current, view.phase)
            from .hand_value import pick as hand_pick, card_value
            from .config import HP_VALUE, ELIMINATION_BONUS
            best = None
            for skill_id in skills:
                name = (meta.get(skill_id) or {}).get('name')
                skill = ir_table.get(name)
                if not skill:
                    continue
                ir = skill.get('executable_ir') or {}
                uses = self._skill_uses.get((skill_id,) + key_base, 0)
                limit = ir.get('limit')
                if limit and str(ir.get('limit_scope') or '').upper() == 'PHASE' and uses >= int(limit):
                    continue
                budget = ir.get('round_budget')
                if isinstance(budget, dict) and uses >= int(budget.get('maximum') or 5):
                    continue
                escalating = ir.get('escalating_discard')
                offer = ir.get('hand_offer')
                contest = ir.get('contest')
                if escalating:
                    cost_n = int(escalating.get('base') or 1) + int(escalating.get('increment') or 0) * uses
                    damage = float(escalating.get('damage') or 1)
                    mode = 'compare'
                elif isinstance(offer, dict):
                    cost_n, damage, mode = 1, 0.0, 'offer'
                elif isinstance(contest, dict):
                    cost_n, damage, mode = 1, 0.0, 'contest'
                else:
                    continue
                hand = view.me.get('hand') or ()
                if len(hand) < cost_n:
                    continue
                if mode == 'compare':
                    cheap = sorted(hand, key=lambda c: card_value(view, c, 'cost'))
                    pool = cheap[:max(cost_n, (len(cheap) + 1) // 2)]
                    cost_cards = sorted(pool, key=lambda c: int(c.get('number') or 7))[:cost_n]
                    our_sum = sum(int(c.get('number') or 7) for c in cost_cards)
                    win_p = min(0.85, max(0.25, 0.5 + (7 - our_sum) / 13.0))
                    targets, removal = [], 0.0
                    for target in view.enemies:
                        equipment = (view.players.get(target) or {}).get('equipment') or ()
                        value = sum(card_value(view, c) for c in equipment) if equipment else 2.5
                        if value > removal:
                            removal, targets = value, [target]
                    benefit = damage * win_p * HP_VALUE + removal
                    if targets:
                        target_hp = int((view.players.get(targets[0]) or {}).get('hp') or 0)
                        if target_hp <= damage:
                            benefit += 0.5 * ELIMINATION_BONUS * win_p
                else:
                    cost_cards = hand_pick(view, hand, cost_n, context='cost')
                    benefit = 2.5
                    targets = self._skill_targets(
                        view, ir.get('target') or {}, _flatten_effects(ir),
                        prefer_enemy=mode == 'contest')
                if mode != 'compare' and targets:
                    target_hp = int((view.players.get(targets[0]) or {}).get('hp') or 0)
                    if target_hp <= 1:
                        benefit = max(benefit, HP_VALUE + 0.5 * ELIMINATION_BONUS * 0.7)
                cost_value = sum(card_value(view, c, 'cost') for c in cost_cards)
                score = benefit - cost_value
                if os.environ.get('SGS_DEBUG_ACTIVE') == '1':
                    print('[active-skill]', name, 'mode', mode, 'cost_n', cost_n,
                          'benefit', round(benefit, 2), 'cost', round(cost_value, 2),
                          'score', round(score, 2), flush=True)
                if score <= 0.3:
                    continue
                target_spec = ir.get('target') or {}
                if target_spec.get('other') and not targets:
                    continue
                if best is None or score > best[0]:
                    best = (score, skill_id, name, targets, cost_cards, key_base, uses)
            if best is None:
                return None
            score, skill_id, name, targets, cost_cards, key_base, uses = best
            self._skill_uses[(skill_id,) + key_base] = uses + 1
            return {
                'ok': True, 'command': 'PlayCard', 'kind': 'skill',
                'skill': skill_id, 'cards': [_face(c) for c in cost_cards],
                'cost_cards': [_face(c) for c in cost_cards],
                'targets': [view.seat2pid.get(s) for s in targets if view.seat2pid.get(s)],
                'score': round(score, 2),
                'reason': f'主动技:{name} 收益{score:.1f}',
            }
        except Exception:
            if os.environ.get('SGS_DEBUG_ACTIVE') == '1':
                import traceback
                traceback.print_exc()
            return None


    def _skill_targets(self, view, spec, effects, prefer_enemy=False):
        from .cards import profile_for  # noqa: F401
        text = ' '.join(str((e or {}).get('op') or '') for e in effects).upper()
        support = any(token in text for token in ('RECOVER', 'HEAL', 'DRAW', 'GAIN')) and not prefer_enemy
        pool = view.allies if support else view.enemies
        pool = [s for s in pool if s != view.seat] if spec.get('other') else [view.seat]
        if spec.get('requires_hand'):
            pool = [s for s in pool if int((view.players.get(s) or {}).get('hand_count') or 0) > 0]
        if not pool:
            return []
        if support:
            pool.sort(key=lambda s: (int((view.players.get(s) or {}).get('hp') or 0), s))
        else:
            pool.sort(key=lambda s: (int((view.players.get(s) or {}).get('hp') or 9), s))
        count = spec.get('max') or spec.get('count') or 1
        try:
            count = max(1, min(int(count), len(pool)))
        except (TypeError, ValueError):
            count = 1
        return pool[:count]

    def _skill_cost(self, view, ir):
        count = 0
        offer = ir.get('hand_offer')
        if isinstance(offer, dict):
            count = 1
        escalating = ir.get('escalating_discard')
        if isinstance(escalating, dict):
            try:
                count = max(count, int(escalating.get('base') or 1))
            except (TypeError, ValueError):
                count = max(count, 1)
        if count <= 0:
            return []
        hand = [c for c in (view.me.get('hand') or ()) if isinstance(c, dict)]
        def keep(card):
            name = card.get('name') or ''
            if name == '桃':
                return 100
            if name in ('闪',):
                return 80
            if name == '无懈可击':
                return 70
            if name == '杀':
                return 40
            return 20
        hand.sort(key=keep)
        return hand[:count]

    def _play(self, view, actions):
        best, best_score, best_reason = None, -1e9, ''
        for a in actions:
            if a.get('type') != 'PLAY_CARD':
                continue
            name = a.get('card_name')
            raw_targets = a.get('legal_targets') or ()
            # legal_targets 是玩家 id，不是座位；内部统一换算成座位
            cands = [view.pid2seat.get(t, t) for t in raw_targets if isinstance(t, int)]
            tmax = int(a.get('target_max') or 0)
            from .cards import profile_for as _profile_for
            _prof = _profile_for(name)
            if tmax == 0 or (_prof and _prof.aoe) or not cands:
                options = [[]]
            elif tmax == 1:
                options = [[t] for t in cands]
            else:
                options = [cands[:tmax]] + [[t] for t in cands]
            for picked in options:
                score, reason = self._score_play(view, name, a.get('card_id'), picked)
                if score > best_score:
                    best, best_score, best_reason = (a, picked), score, reason
        if best is None or best_score < END_PLAY_THRESHOLD:
            return {'ok': True, 'command': 'PlayCard', 'kind': 'cancel',
                    'reason': f'最高期望{best_score:.1f}不足，结束出牌（留防御牌）'}
        a, targets = best
        card = self._card_brief(view, a.get('card_id'), a.get('card_name'))
        self.last_reason = best_reason
        return {'ok': True, 'command': 'PlayCard', 'kind': 'card', 'card': card,
                'targets': [view.seat2pid.get(s, s) for s in targets],
                'reason': best_reason, 'score': round(best_score, 2)}

    def _score_play(self, view, name, card_id, targets):
        from .cards import profile_for
        profile = profile_for(name)
        if profile is None:
            return 0.2 - CARD_VALUE, f'{name} 无卡牌规则'
        if profile.wine:
            return self._score_wine(view)
        if profile.delayed_phase:
            return self._score_delayed(view, profile, targets)
        if profile.damage:
            if profile.aoe:
                return self._score_aoe(view, profile)
            return self._score_attack(view, profile, targets)
        if profile.control:
            return self._score_control(view, profile, targets)
        if profile.recover:
            return self._score_recover(view, profile, targets)
        if profile.select_all:
            value = 1.2 * len(view.allies) - 1.0 * len(view.enemies)
            return value - CARD_VALUE, f'{name}: 我方{len(view.allies)}人受益'
        if profile.draw or profile.recast_draw:
            amount = max(1, profile.draw or profile.recast_draw)
            return DRAW_VALUE * amount - CARD_VALUE, f'{name} 摸{amount}'
        if profile.equip_slot:
            return self._score_equip(view, profile, card_id)
        if profile.toggle_chain:
            return 0.2 - CARD_VALUE, '铁索：传导准备'
        return 0.2 - CARD_VALUE, f'{name} 未细评'

    def _score_wine(self, view):
        from .cards import profile_for
        hand = view.me.get('hand') or ()
        has_attack = any((p := profile_for(c.get('name'))) and p.damage
                         and '闪' in p.response_names for c in hand)
        if not has_attack:
            return -1e9, '无杀不喝酒'
        p_dodge = min((view.has_prob({'闪'}, int((view.players[s] or {}).get('hand_count') or 0))
                       for s in view.enemies), default=1.0)
        return 0.3 + HP_VALUE * (1 - p_dodge), f'酒: 最佳目标命中率{1-p_dodge:.0%}，为下一杀增伤'

    def _score_attack(self, view, profile, targets):
        if not targets:
            return -1e9, '无目标'
        target = targets[0]
        player = view.players.get(target) or {}
        hand_count = int(player.get('hand_count') or 0)
        if view.is_ally(target):
            ally_hp = int(player.get('hp') or 0)
            if ally_hp <= profile.damage:
                return -1e9, '不杀濒死队友'
            benefit = view.ally_damage_benefit(target)
            if view.ally_has_dodge(target):
                benefit += view.ally_response_benefit(target)
            cost = HP_VALUE * profile.damage + CARD_VALUE
            return benefit - cost, f'打队友{target}: 触发收益{benefit:.1f} − 体力{HP_VALUE*profile.damage:.1f}'
        names = set(profile.response_names)
        if profile.reveal_hand:
            p_resp = 0.7
        elif names:
            p_resp = view.has_prob(names, hand_count, scale=1.25)
        else:
            p_resp = 0.0
        arch = view.archetype(target)
        priority = threat_of(arch) + 0.4 * view.seat_value(target)
        if view.focus_target() == target:
            priority += 0.8
        # 1/4 队的 1 号位先手：优先压 2 号，别让他带着 2、3 连动滚起来
        if view.team == 0 and view.seat == 1 and target == 2 and (1 - p_resp) > 0.2:
            priority += 1.2

        risk = view.damage_risk(target) + view.target_risk(target)
        value = HP_VALUE * profile.damage * (1 - p_resp) - risk + priority
        hp = int(player.get('hp') or 0)
        if view.kill_potential(target) >= hp:
            priority += 4.0        # 本回合能减员：优先推进击杀线
        if hp <= profile.damage:
            kill_prob = (1 - p_resp) * (1 - RESCUE_DISCOUNT * view.rescue_prob(target))
            value += ELIMINATION_BONUS * max(0.0, kill_prob)
        reason = (f'{profile.name}{target}: 命中率{1-p_resp:.0%}'
                  f'（其手牌{hand_count}），期望{value:.1f}')
        if risk:
            reason += f'；敌触发-{risk:.1f}'
        if abs(priority) >= 0.1:
            reason += f'；类型{priority:+.1f}'
        return value - CARD_VALUE, reason

    def _score_aoe(self, view, profile):
        total = 0.0
        detail = []
        for seat in view.enemies:
            player = view.players[seat]
            hand_count = int(player.get('hand_count') or 0)
            names = set(profile.response_names)
            p_resp = view.has_prob(names, hand_count) if names else 0.0
            total += (HP_VALUE * profile.damage - view.damage_risk(seat)
                      - view.target_risk(seat)) * (1 - p_resp)
            if int(player.get('hp') or 0) <= profile.damage:
                total += ELIMINATION_BONUS * (1 - p_resp) * 0.5
            detail.append(f'{seat}:{1-p_resp:.0%}')
        for seat in view.allies:
            if seat == view.seat:
                continue
            player = view.players[seat]
            hand_count = int(player.get('hand_count') or 0)
            names = set(profile.response_names)
            p_resp = view.has_prob(names, hand_count) if names else 0.0
            total -= HP_VALUE * profile.damage * (1 - p_resp) * 0.8
        return total - CARD_VALUE, f'{profile.name}: 敌方命中{"、".join(detail)}'

    def _score_control(self, view, profile, targets):
        if not targets:
            return -1e9, '无目标'
        target = targets[0]
        player = view.players.get(target) or {}
        hand_count = int(player.get('hand_count') or 0)
        if view.is_ally(target):
            benefit = view.ally_card_loss_benefit(target, 'hand')
            return benefit - CARD_VALUE * 2, f'拆队友{target}: 失牌触发收益{benefit:.1f}'
        p_dodge = view.has_prob({'闪'}, hand_count, scale=1.25)
        p_peach = view.has_prob({'桃'}, hand_count)
        risk = view.card_loss_risk(target) + view.target_risk(target)
        deny = view.deny_value(target)
        gain = 1.2 + 1.2 * p_dodge + 1.5 * p_peach + deny - risk
        reason = f'{profile.name}{target}: 拆中闪{p_dodge:.0%}/桃{p_peach:.0%}'
        if deny:
            reason += f'；断其依赖+{deny:.1f}'
        if risk:
            reason += f'；敌失牌触发-{risk:.1f}'
        return gain - CARD_VALUE, reason

    def _score_recover(self, view, profile, targets):
        if profile.aoe:
            value = 0.0
            for seat in view.allies:
                player = view.players[seat]
                if int(player.get('hp') or 0) < int(player.get('max_hp') or 4):
                    value += HP_VALUE * 0.8 * profile.recover
            for seat in view.enemies:
                player = view.players[seat]
                if int(player.get('hp') or 0) < int(player.get('max_hp') or 4):
                    value -= HP_VALUE * 0.8 * profile.recover
            return value - CARD_VALUE, f'{profile.name}: 按双方受伤人数计'
        hurt = [s for s in view.allies
                if int((view.players.get(s) or {}).get('hp') or 0)
                < int((view.players.get(s) or {}).get('max_hp') or 4)]
        if not hurt:
            return -1e9, '无人受伤，桃保留'
        target = min(hurt, key=lambda s: int((view.players[s] or {}).get('hp') or 0))
        low = int((view.players[target] or {}).get('hp') or 0)
        value = HP_VALUE * profile.recover * (1.6 if low <= 1 else 1.0)
        return value - CARD_VALUE, f'{profile.name}救{target}（{low}血）'

    def _score_equip(self, view, profile, card_id):
        hand_card = next((c for c in (view.me.get('hand') or ()) if c.get('id') == card_id), {})
        sub_type = hand_card.get('sub_type')
        slot_empty = not any((e.get('sub_type') == sub_type)
                             for e in (view.me.get('equipment') or ()))
        base = 0.9 if slot_empty else 0.2
        risk = view.equip_exposure()
        reason = f'装备{profile.name}'
        if risk:
            reason += f'；敌方装备联动风险-{risk:.1f}'
        return base - risk, reason

    def _score_delayed(self, view, profile, targets):
        if not targets:
            return -1e9, '延时无目标'
        target = targets[0]
        if view.is_ally(target):
            benefit = view.ally_target_benefit(target)
            return benefit - CARD_VALUE * 2, f'对队友{profile.name}{target}: 成为目标触发收益{benefit:.1f}'
        escape = 0.25
        if profile.delayed_phase == 'PLAY':
            phase_value = view.play_phase_value(target)
            arch = view.archetype(target)
            phase_value += 0.5 * max(0.0, threat_of(arch)) + 0.3 * view.seat_value(target)



            value = (1 - escape) * (phase_value + 1.0)
            reason = f'{profile.name}{target}: 断出牌阶段价值{phase_value:.1f}（判定逃脱约25%）'
        elif profile.delayed_phase == 'DRAW':
            value = (1 - escape) * 3.0
            reason = f'{profile.name}{target}: 断摸牌2张（判定逃脱约25%）'
        else:
            value = 1.0
            reason = f'{profile.name}{target}: 延时'
        value -= view.target_risk(target)
        return value - CARD_VALUE, reason

    def _respond(self, view, actions, data):
        best, best_score, best_reason = None, -1e9, ''
        for a in actions:
            name = a.get('card_name')
            score, reason = self._score_response(view, name, a)
            if score > best_score:
                best, best_score, best_reason = a, score, reason
        # 放弃
        give_up = 0.0
        if best is None or best_score <= give_up:
            return {'ok': True, 'command': 'AskForResponseCard', 'kind': 'cancel',
                    'reason': '评估为放弃（保留牌）'}
        card = self._card_brief(view, best.get('card_id'), best.get('card_name'))
        return {'ok': True, 'command': 'AskForResponseCard', 'kind': 'card', 'card': card,
                'targets': [], 'reason': best_reason, 'score': round(best_score, 2)}

    def _score_response(self, view, name, action):
        hp = view.me_hp()
        if name in DODGE:
            # 避免伤害的价值：残血必出；健康时可留闪
            value = HP_VALUE * (1.0 if hp <= 2 else 0.55)
            return value - CARD_VALUE, f'出闪（{hp}血，伤害价值{value:.1f}）'
        if name in SLASH:
            return 1.6 - CARD_VALUE, '出杀响应（南蛮/决斗）'
        if name in RESCUE:
            return HP_VALUE * 1.5 - CARD_VALUE, '桃救濒死'
        if name in NULLIFY:
            return 1.2 - CARD_VALUE, '无懈关键锦囊'
        return 0.1, f'{name} 一般响应'

    # ---------- 弃牌 / 技能 ----------
    def _discard(self, view, actions, data):
        # ltk 弃牌通过 AskForUseActiveSkill(discard_skill) 或 DiscardCard；此处按手牌价值排序
        hand = view.me.get('hand') or []
        if not hand:
            return None
        from .hand_value import discard_plan as hand_discard_plan
        ranked = hand_discard_plan(view, hand, 99)
        need = 1
        try:
            if isinstance(data, list) and data and isinstance(data[3], dict):
                need = int(data[3].get('num') or 1)
        except Exception:
            need = 1
        from .hand_value import discard_plan as hand_discard_plan
        picked = hand_discard_plan(view, hand, max(1, need))
        cards = [_face(c) for c in picked]
        return {'ok': True, 'command': 'DiscardCard', 'kind': 'discard',
                'cards': cards, 'count': len(cards), 'reason': f'弃{len(cards)}张最低价值牌'}

    def _active_skill(self, view, actions, data):
        # discard_skill（弃牌阶段）优先走弃牌逻辑
        try:
            skill = data[0] if isinstance(data, list) and data else ''
        except Exception:
            skill = ''
        if 'discard' in str(skill):
            return self._discard(view, actions, data)
        if actions:
            a = actions[0]
            return {'ok': True, 'command': 'AskForUseActiveSkill', 'kind': 'skill',
                    'skill': a.get('skill') or skill, 'targets': [], 'reason': '发动可用技能'}
        return {'ok': True, 'command': 'AskForUseActiveSkill', 'kind': 'cancel',
                'reason': '无可用主动技'}

    def _skill_invoke(self, view, data):
        skill = ''
        if isinstance(data, list) and data:
            skill = str(data[0])
        hp = view.me_hp()
        # 通用保守：卖血/限定技在低血时不发；其余默认发动
        risky = any(k in skill for k in ('ku_rou', 'kurou', '苦肉'))
        if risky and hp <= 1:
            return {'ok': True, 'command': 'AskForSkillInvoke', 'kind': 'button', 'button': '0',
                    'reason': f'{skill}：1血不卖'}
        return {'ok': True, 'command': 'AskForSkillInvoke', 'kind': 'button', 'button': '1',
                'reason': f'{skill}：发动'}

    def _choices(self, view, data):
        # data[0] 是可选值列表；能选就选第一个，不默认放弃
        try:
            options = data[0] if isinstance(data, list) and data else None
            if isinstance(options, list) and options:
                return {'ok': True, 'command': 'AskForChoices', 'kind': 'choice',
                        'value': options[0], 'reason': f'选{options[0]}'}
        except Exception:
            pass
        return {'ok': True, 'command': 'AskForChoices', 'kind': 'cancel',
                'reason': '无可选值，放弃'}

    def _card_chosen(self, view, data):
        return {'ok': True, 'command': 'AskForCardChosen', 'kind': 'cancel',
                'reason': '选牌默认放弃'}

    def _pick_list(self, view, data):
        # AskForAG：[[card ids], ...]；取第一张（五谷等公开牌）
        try:
            ids = data[0] if isinstance(data, list) and data else None
            if isinstance(ids, list) and ids:
                return {'ok': True, 'command': 'AskForAG', 'kind': 'choice',
                        'value': ids[0], 'reason': f'取牌{ids[0]}'}
        except Exception:
            pass
        return {'ok': True, 'command': 'AskForAG', 'kind': 'cancel', 'reason': '默认不选'}

    # ---------- 工具 ----------
    def _card_brief(self, view, card_id, name):
        for c in view.me.get('hand') or ():
            if c.get('id') == card_id:
                return _face(c)
        return {'id': card_id, 'name': name}
