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
import math
from collections import Counter
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
GOLDEN = ROOT / '卡牌数据' / 'golden_2v2.json'

HP_VALUE = 2.0          # 1 点体力 = 2 分（与旧账目一致，便于解释）
CARD_VALUE = 1.0
DRAW_VALUE = 1.8
ELIMINATION_BONUS = 30.0   # 让对手减员是最高非终局收益（约 15 点体力）
RESCUE_DISCOUNT = 0.6      # 对方有桃时减员收益打折扣
SLASH = {'杀', '火杀', '雷杀'}
DODGE = {'闪'}
RESCUE = {'桃'}
NULLIFY = {'无懈可击'}
AOE_NEED = {'南蛮入侵': '杀', '万箭齐发': '闪'}

# 威胁权重：标签 × 该标签的质量分，得到“优先处理”的综合分
THREAT_WEIGHTS = {
    'growth': 0.8, 'draw': 0.6, 'damage': 0.5, 'support': 0.5, 'control': 0.4,
    'multi_slash': 0.3, 'defense': 0.2, 'heal': 0.2, 'sell_hp': -0.5,
}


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


def _hand_of(player):
    return [c for c in (player.get('hand') or ()) if isinstance(c, dict)]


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

    def rescue_prob(self, seat):
        """目标被队友救回的概率（按队友手牌数与桃的剩余量估）。"""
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

    def enemy_priority(self, seat):
        p = self.players.get(seat) or {}
        hp = int(p.get('hp') or 0)
        hand = int(p.get('hand_count') or 0)
        # 残血优先、手牌多优先（威胁/资源）
        return (5.0 / max(1, hp)) + 0.15 * hand


class Policy:
    def __init__(self):
        self.last_reason = ''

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
            return self._play_hybrid(client, view, actions, la.get('data'))
        # 其余窗口（响应/技能/选牌/弃牌）暂以引擎 AI 打底，避免未建模语义造成负收益。
        try:
            res = client.call('suggest_action', seat=seat)['result']
            if res.get('ok'):
                res = dict(res)
                res['reason'] = f"引擎AI打底：{res.get('reason') or ''}"
                return res
        except Exception:
            pass
        if not actions and command in ('AskForUseCard', 'AskForResponseCard'):
            return {'ok': True, 'command': command, 'kind': 'cancel',
                    'reason': '无合法牌可出，放弃'}
        choice = self._choose(view, command, actions, la.get('data'))
        if choice is None:
            return {'ok': False, 'error': 'no_assessed_choice'}
        return choice

    def _play_hybrid(self, client, view, actions, data):
        """出牌阶段：引擎 AI 打底，本策略在“明确更优”时覆盖。"""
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
        # 只有明显更优才覆盖，避免模型误差导致负收益
        if our_score >= max(0.8, ai_score + 0.4):
            return ours
        ai = dict(ai)
        ai['reason'] = f"引擎AI打底：{ai.get('reason') or ''}"
        return ai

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
            if tmax == 0 or name in AOE_NEED or not cands:
                options = [[]]
            elif tmax == 1:
                options = [[t] for t in cands]
            else:
                options = [cands[:tmax]] + [[t] for t in cands]
            for picked in options:
                score, reason = self._score_play(view, name, a.get('card_id'), picked)
                if score > best_score:
                    best, best_score, best_reason = (a, picked), score, reason
        if best is None or best_score < 0.2:
            return {'ok': True, 'command': 'PlayCard', 'kind': 'cancel',
                    'reason': f'最高期望{best_score:.1f}不足，结束出牌（留防御牌）'}
        a, targets = best
        card = self._card_brief(view, a.get('card_id'), a.get('card_name'))
        self.last_reason = best_reason
        return {'ok': True, 'command': 'PlayCard', 'kind': 'card', 'card': card,
                'targets': [view.seat2pid.get(s, s) for s in targets],
                'reason': best_reason, 'score': round(best_score, 2)}

    def _pick_targets(self, view, name, targets, tmax):
        if not targets:
            return []
        if name in AOE_NEED:
            return []
        tmax = 1 if tmax <= 0 else tmax
        ranked = sorted(targets, key=lambda s: view.enemy_priority(s), reverse=True)
        return ranked[:tmax]

    def _score_play(self, view, name, card_id, targets):
        if not name:
            return -1e9, ''
        hand = view.me.get('hand') or []
        card = next((c for c in hand if c.get('id') == card_id), None)
        cost = CARD_VALUE
        if name in SLASH:
            if not targets:
                return -1e9, '杀无目标'
            target = targets[0]
            if view.is_ally(target):
                ally_hp = int((view.players.get(target) or {}).get('hp') or 0)
                if ally_hp <= 1:
                    return -1e9, '不杀濒死队友'
                dmg = 1
                cost_hp = HP_VALUE * dmg
                benefit = view.ally_damage_benefit(target)
                if view.ally_has_dodge(target):
                    benefit += view.ally_response_benefit(target)
                return benefit - cost_hp - CARD_VALUE, \
                    f'杀队友{target}: 触发收益{benefit:.1f} − 体力{cost_hp:.1f}'
            p = view.players.get(target) or {}
            hc = int(p.get('hand_count') or 0)
            p_dodge = view.has_prob({'闪'}, hc, scale=1.25)
            hp = int(p.get('hp') or 0)
            dmg = 1 + (1 if (view.players.get(view.seat) or {}).get('drunk') else 0)
            risk = view.damage_risk(target) + view.target_risk(target)
            arch = view.archetype(target)
            priority = threat_of(arch) + 0.4 * view.seat_value(target)
            value = HP_VALUE * dmg * (1 - p_dodge) - risk + priority
            # 减员是最高非终局收益：能打到 0 时按概率一次性计入
            if hp <= dmg:
                kill_prob = (1 - p_dodge) * (1 - RESCUE_DISCOUNT * view.rescue_prob(target))
                value += ELIMINATION_BONUS * max(0.0, kill_prob)
            reason = f'杀{target}: 命中率{1-p_dodge:.0%}（其手牌{hc}，闪剩{(view.pool[0] or {}).get("闪",0)}），期望{value:.1f}'
            if risk:
                reason += f'；敌触发-{risk:.1f}'
            if abs(priority) >= 0.1:
                reason += f'；类型{priority:+.1f}'
            return value - cost, reason
        if name in RESCUE:
            hurt = [s for s in view.allies if (view.players.get(s) or {}).get('hp')
                    and int((view.players.get(s) or {}).get('hp')) < int((view.players.get(s) or {}).get('max_hp') or 4)]
            if not hurt:
                return -1e9, '无人受伤，桃保留'
            s = min(hurt, key=lambda x: int(view.players[x]['hp']))
            low = int(view.players[s]['hp'])
            value = HP_VALUE * (1.6 if low <= 1 else 1.0)
            return value - cost, f'桃救{s}（{low}血）'
        if name == '无中生有':
            return DRAW_VALUE * 2 - cost, '无中摸2'
        if name == '火攻':
            if not targets:
                return -1e9, '火攻无目标'
            target = targets[0]
            p = view.players[target]
            # 只需同花色即可支付；按牌堆花色比例近似
            p_suit = 0.25
            value = HP_VALUE * (1 - p_suit) - view.target_risk(target)
            if int(p.get('hp') or 0) <= 1:
                value += ELIMINATION_BONUS * (1 - p_suit) \
                    * (1 - RESCUE_DISCOUNT * view.rescue_prob(target))
            return value - cost, f'火攻{target}: 同花色概率约{p_suit:.0%}'
        if name == '五谷丰登':
            value = 0.0
            for s in view.allies:
                value += 1.2
            for s in view.enemies:
                value -= 1.0
            return value - cost, f'五谷: 我方{len(view.allies)}人受益'
        if name == '桃园结义':
            value = 0.0
            for s in view.allies:
                p = view.players[s]
                if int(p.get('hp') or 0) < int(p.get('max_hp') or 4):
                    value += HP_VALUE * 0.8
            for s in view.enemies:
                p = view.players[s]
                if int(p.get('hp') or 0) < int(p.get('max_hp') or 4):
                    value -= HP_VALUE * 0.8
            return value - cost, '桃园按双方受伤人数计'
        if name == '铁索连环':
            return 0.2 - cost, '铁索: 传导准备'
        if name in ('过河拆桥', '顺手牵羊'):
            if not targets:
                return -1e9, '拆顺无目标'
            target = targets[0]
            if view.is_ally(target):
                benefit = view.ally_card_loss_benefit(target, 'hand')
                return benefit - CARD_VALUE * 2, \
                    f'拆队友{target}: 失牌触发收益{benefit:.1f}'
            p = view.players.get(target) or {}
            hc = int(p.get('hand_count') or 0)
            p_dodge = view.has_prob({'闪'}, hc, scale=1.25)
            p_peach = view.has_prob({'桃'}, hc)
            risk = view.card_loss_risk(target) + view.target_risk(target)
            gain = 1.2 + 1.2 * p_dodge + 1.5 * p_peach - risk
            reason = f'{name}{target}: 拆中闪概率{p_dodge:.0%}/桃{p_peach:.0%}'
            if risk:
                reason += f'；敌失牌触发-{risk:.1f}'
            return gain - cost, reason
        if name in ('南蛮入侵', '万箭齐发'):
            need = AOE_NEED[name]
            total = 0.0
            detail = []
            for s in view.enemies:
                p = view.players[s]
                hc = int(p.get('hand_count') or 0)
                p_resp = view.has_prob({need}, hc)
                total += (HP_VALUE - view.damage_risk(s) - view.target_risk(s)) * (1 - p_resp)
                if int(p.get('hp') or 0) <= 1:
                    total += ELIMINATION_BONUS * (1 - p_resp) * 0.5
                detail.append(f'{s}:{1-p_resp:.0%}')
            for s in view.allies:
                if s == view.seat:
                    continue
                p = view.players[s]
                hc = int(p.get('hand_count') or 0)
                p_resp = view.has_prob({need}, hc)
                total -= HP_VALUE * (1 - p_resp) * 0.8
            return total - cost, f'{name}: 敌方命中{"、".join(detail)}'
        if name == '决斗':
            if not targets:
                return -1e9, '决斗无目标'
            target = targets[0]
            if view.is_ally(target):
                return -1e9, '不决斗队友'
            p = view.players[target]
            hc = int(p.get('hand_count') or 0)
            p_slash = view.has_prob({'杀', '火杀', '雷杀'}, hc)
            value = HP_VALUE * (1 - p_slash) - view.damage_risk(target) - view.target_risk(target)
            if int(p.get('hp') or 0) <= 1:
                value += ELIMINATION_BONUS * (1 - p_slash) \
                    * (1 - RESCUE_DISCOUNT * view.rescue_prob(target))
            return value - cost, f'决斗{target}: 其有杀概率{p_slash:.0%}'
        if name in ('乐不思蜀', '兵粮寸断'):
            if not targets:
                return -1e9, '延时无目标'
            target = targets[0]
            if view.is_ally(target):
                benefit = view.ally_target_benefit(target)
                return benefit - CARD_VALUE * 2, \
                    f'对队友{name}{target}: 成为目标触发收益{benefit:.1f}'
            p = view.players[target]
            if name == '乐不思蜀':
                phase_value = view.play_phase_value(target)
                arch = view.archetype(target)
                phase_value += 0.5 * max(0.0, threat_of(arch)) + 0.3 * view.seat_value(target)
                value = 0.75 * (phase_value + 1.0)
                reason = f'乐{target}: 断出牌阶段价值{phase_value:.1f}（判定逃脱约25%）'
            else:
                value = 0.75 * 3.0
                reason = f'兵{target}: 断摸牌2张（判定逃脱约25%）'
            value -= view.target_risk(target)
            return value - cost, reason
        if name == '闪电':
            return -1e9, '闪电不自放'
        # 装备/其他
        if card and card.get('sub_type') in (2, 3, 4):
            slot_empty = not any((e.get('sub_type') == card.get('sub_type'))
                                 for e in (view.me.get('equipment') or ()))
            base = 0.9 if slot_empty else 0.2
            risk = view.equip_exposure()
            reason = f'装备{name}'
            if risk:
                reason += f'；敌方装备联动风险-{risk:.1f}'
            return base - risk, reason
        if name == '酒':
            hand = view.me.get('hand') or ()
            has_slash = any((c.get('name') in SLASH) for c in hand)
            if not has_slash:
                return -1e9, '无杀不喝酒'
            p_dodge = min((view.has_prob({'闪'}, int((view.players[s] or {}).get('hand_count') or 0))
                           for s in view.enemies), default=1.0)
            value = 0.3 + HP_VALUE * (1 - p_dodge)
            return value, f'酒: 最佳目标命中率{1-p_dodge:.0%}，为下一杀增伤'
        return 0.2 - cost, f'{name} 未细评'

    # ---------- 响应 ----------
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
        keep = {'闪': 3.0, '桃': 4.0, '无懈可击': 2.5}
        ranked = sorted(hand, key=lambda c: (keep.get(c.get('name'), 0.8), c.get('number') or 0))
        need = 1
        try:
            if isinstance(data, list) and data and isinstance(data[3], dict):
                need = int(data[3].get('num') or 1)
        except Exception:
            need = 1
        picked = ranked[:max(1, need)]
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
