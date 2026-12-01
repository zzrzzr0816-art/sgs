"""差分测试场景定义（我方引擎与 FreeKill 对照）。

FreeKill 侧约定：opening_hands 的 name 用中文名、suit 用数字 1–4（1♠ 2♥ 3♣ 4♦），
每个座位必须给足发牌数量（2V2 为 5/4/4/5），否则会被默认发牌补满。
比较使用“前后增量”，避免默认发牌差异。
"""
from __future__ import annotations

from .engine import CardInstance, Game, RuleError

GENERALS = ['guanyu', 'zhaoyun', 'xuchu', 'luxun']
SUIT_NUM = {'spade': 1, 'heart': 2, 'club': 3, 'diamond': 4}
SUIT_NAME = {v: k for k, v in SUIT_NUM.items()}


def _card(card_id: str, suit: str, number: int, fk_name: str) -> dict:
    return {'name': fk_name, 'card_id': card_id, 'suit': SUIT_NUM[suit],
            'number': number}


def _fill(seat: int, count: int, filler='桃') -> list[dict]:
    cards = []
    for index in range(count):
        cards.append({'name': filler, 'card_id': 'peach',
                      'suit': SUIT_NUM['heart'], 'number': index + 1})
    return cards


def _hands(seat1: list[dict], counts: dict | None = None) -> dict:
    """按 2V2 发牌数量（默认 5/4/4/5）构造四家起手（其余用桃填充）。"""
    counts = counts or {1: 5, 2: 4, 3: 4, 4: 5}
    hands = {}
    for seat in (1, 2, 3, 4):
        base = seat1 if seat == 1 else []
        hands[seat] = list(base) + _fill(seat, max(0, counts.get(seat, 0) - len(base)))
    return hands


def state_view(state: dict) -> dict:
    players = {}
    for row in (state or {}).get('players') or ():
        seat = row.get('seat')
        if seat is None:
            continue
        hand = row.get('hand') or []
        equipment = row.get('equipment') or []
        players[str(seat)] = {
            'hp': row.get('hp'),
            'hand_count': int(row.get('hand_count')
                              if row.get('hand_count') is not None else len(hand)),
            'equipment_count': len(equipment),
            'alive': bool(row.get('alive', True)),
        }
    current = (state or {}).get('current') or {}
    return {'players': players, 'phase': (state or {}).get('phase'),
            'current_seat': current.get('seat') if isinstance(current, dict) else None}


def deltas(before: dict, after: dict) -> dict:
    result = {}
    before_players = (before or {}).get('players') or {}
    after_players = (after or {}).get('players') or {}
    for seat in set(before_players) | set(after_players):
        b = before_players.get(seat) or {}
        a = after_players.get(seat) or {}
        result[seat] = {
            'hp_delta': (a.get('hp') or 0) - (b.get('hp') or 0),
            'hand_delta': (a.get('hand_count') or 0) - (b.get('hand_count') or 0),
            'alive_after': a.get('alive'),
        }
    return result


SCENES = [
    {
        'name': 'slash_hits_no_jink',
        'hands': _hands([_card('slash', 'spade', 7, '杀')]),
        'hp': {},
        'action': {'seat': 1, 'name': '杀', 'card_id': 'slash',
                   'suit': SUIT_NUM['spade'], 'number': 7, 'targets': [2]},
        'response': None,   # 目标没有闪：abort 掉响应窗口 → 吃伤害
    },
    {
        'name': 'slash_jinked',
        'hands': _hands([_card('slash', 'spade', 8, '杀')]),
        'hp': {},
        'action': {'seat': 1, 'name': '杀', 'card_id': 'slash',
                   'suit': SUIT_NUM['spade'], 'number': 8, 'targets': [2]},
        'response': {'seat': 2, 'name': '闪', 'card_id': 'jink',
                     'suit': SUIT_NUM['diamond'], 'number': 5},
    },
    {
        'name': 'duel_damage',
        'hands': _hands([_card('duel', 'spade', 1, '决斗')]),
        'hp': {},
        'action': {'seat': 1, 'name': '决斗', 'card_id': 'duel',
                   'suit': SUIT_NUM['spade'], 'number': 1, 'targets': [2]},
        'response': None,   # 目标没有杀：取消响应 → 受 1 点伤害
    },
    {
        'name': 'nanman_hits_all',
        'hands': _hands([_card('savage_assault', 'spade', 7, '南蛮入侵')]),
        'hp': {},
        'action': {'seat': 1, 'name': '南蛮入侵', 'card_id': 'savage_assault',
                   'suit': SUIT_NUM['spade'], 'number': 7, 'targets': []},
        'response': None,   # 其余玩家都没有杀 → 各受 1 点伤害
    },
    {
        'name': 'wanjian_hits_all',
        'hands': _hands([_card('archery_attack', 'heart', 1, '万箭齐发')]),
        'hp': {},
        'action': {'seat': 1, 'name': '万箭齐发', 'card_id': 'archery_attack',
                   'suit': SUIT_NUM['heart'], 'number': 1, 'targets': []},
        'response': None,   # 其余玩家都没有闪 → 各受 1 点伤害
    },
    {
        'name': 'god_salvation_heals_all',
        'hands': _hands([_card('god_salvation', 'heart', 3, '桃园结义')]),
        'hp': {1: 2, 2: 3, 3: 3, 4: 2},
        'action': {'seat': 1, 'name': '桃园结义', 'card_id': 'god_salvation',
                   'suit': SUIT_NUM['heart'], 'number': 3, 'targets': []},
        'response': None,
    },
    {
        'name': 'wusheng_red_as_slash',
        'generals': ['guanyu', 'zhaoyun', 'zhangfei', 'luxun'],
        'hands': _hands([]),
        'hp': {},
        'skill': {'seat': 1, 'id': 'wusheng',
                  'cost': {'name': '桃', 'card_id': 'peach',
                           'suit': SUIT_NUM['heart'], 'number': 6},
                  'targets': [2]},
        'action': {'seat': 1, 'name': '桃', 'card_id': 'peach',
                   'suit': SUIT_NUM['heart'], 'number': 6, 'targets': [2]},
        'response': None,
    },
    {
        'name': 'longdan_jink_as_slash',
        'generals': ['zhaoyun', 'guanyu', 'zhangfei', 'luxun'],
        'hands': _hands([]),
        'hp': {},
        'skill': {'seat': 1, 'id': 'longdan',
                  'cost': {'name': '闪', 'card_id': 'jink',
                           'suit': SUIT_NUM['diamond'], 'number': 5},
                  'targets': [2]},
        'action': {'seat': 1, 'name': '闪', 'card_id': 'jink',
                   'suit': SUIT_NUM['diamond'], 'number': 5, 'targets': [2]},
        'response': None,
    },
    {
        'name': 'wushuang_slash_needs_two_jinks',
        'generals': ['lvbu', 'guanyu', 'zhaoyun', 'luxun'],
        'hands': _hands([], counts={1: 5, 2: 2, 3: 4, 4: 5}),
        'deal_counts': {1: 5, 2: 2, 3: 4, 4: 5},
        'hp': {},
        'action': {'seat': 1, 'name': '杀', 'card_id': 'slash',
                   'suit': SUIT_NUM['spade'], 'number': 7, 'targets': [2]},
        'response': {'seat': 2, 'card_id': 'jink',
                     'suit': SUIT_NUM['diamond'], 'number': 4},
        'response_script': [{'seat': 2, 'reply': 'card', 'use_response': True},
                            {'seat': 2, 'reply': 'cancel'}],
    },
    {
        'name': 'qingnang_discard_heal',
        'generals': ['huatuo', 'guanyu', 'zhaoyun', 'luxun'],
        'hands': _hands([]),
        'hp': {3: 2},
        'action': {'kind': 'active', 'seat': 1, 'skill': 'qingnang',
                   'cost': {'name': '桃', 'card_id': 'peach',
                            'suit': SUIT_NUM['heart'], 'number': 2},
                   'targets': [3]},
        'response': None,
    },
    {
        'name': 'kurou_hp_for_cards',
        'generals': ['huanggai', 'guanyu', 'zhaoyun', 'luxun'],
        'hands': _hands([]),
        'hp': {},
        'action': {'kind': 'active', 'seat': 1, 'skill': 'kurou',
                   'name': '苦肉', 'targets': []},
        'response': None,
    },
    {
        'name': 'yiji_draw_after_damage',
        'generals': ['guanyu', 'guojia', 'zhangfei', 'luxun'],
        'hands': _hands([_card('slash', 'spade', 12, '杀')]),
        'hp': {},
        'action': {'seat': 1, 'name': '杀', 'card_id': 'slash',
                   'suit': SUIT_NUM['spade'], 'number': 12, 'targets': [2]},
        'response': None,
        'trigger': {'seat': 2, 'skill': 'yiji'},
    },
    {
        'name': 'jianxiong_gain_damage_card',
        'generals': ['guanyu', 'caocao', 'zhaoyun', 'xuchu'],
        'hands': _hands([_card('slash', 'spade', 10, '杀')]),
        'hp': {},
        'action': {'seat': 1, 'name': '杀', 'card_id': 'slash',
                   'suit': SUIT_NUM['spade'], 'number': 10, 'targets': [2]},
        'response': None,
        'trigger': {'seat': 2, 'skill': 'jianxiong'},
    },
    {
        'name': 'fankui_steal_from_attacker',
        'generals': ['guanyu', 'simayi', 'zhaoyun', 'xuchu'],
        'hands': _hands([_card('slash', 'club', 10, '杀')]),
        'hp': {},
        'action': {'seat': 1, 'name': '杀', 'card_id': 'slash',
                   'suit': SUIT_NUM['club'], 'number': 10, 'targets': [2]},
        'response': None,
        'trigger': {'seat': 2, 'skill': 'fankui'},
    },
    {
        'name': 'peach_heals_one',
        'hands': _hands([_card('peach', 'heart', 6, '桃')]),
        'hp': {1: 2},
        'action': {'seat': 1, 'name': '桃', 'card_id': 'peach',
                   'suit': SUIT_NUM['heart'], 'number': 6, 'targets': []},
        'response': None,
    },
]


def run_our_engine(scene: dict) -> dict:
    game = Game(seed=1, general_ids=scene.get('generals') or GENERALS, hand_size=0)
    hands = scene.get('hands_detail') or scene.get('hands') or {}
    for seat, cards in hands.items():
        player = game.player(int(seat))
        player.hand = [CardInstance(card['card_id'], SUIT_NAME[int(card['suit'])],
                                    int(card['number'])) for card in cards]
    for seat, hp in (scene.get('hp') or {}).items():
        player = game.player(int(seat))
        player.hp = int(hp.get('hp') if isinstance(hp, dict) else hp)
    actions = scene.get('actions') or [scene['action']]
    for action in actions:
        game.phase = 'PLAY'
        game.current = int(action['seat'])
        targets = action.get('targets') or []
        skill = action.get('skill') or (scene.get('skill') if len(actions) == 1 else None)
        try:
            if action.get('kind') == 'active' and isinstance(action.get('skill'), str):
                cost = action.get('cost') or {}
                cost_cards = [cost['card_id']] if cost.get('card_id') else []
                targets = action.get('targets') or []
                game.use_active_skill(int(action['seat']), action['skill'],
                                      cards=cost_cards,
                                      target_seat=int(targets[0]) if targets else None)
            elif skill:
                game.play_skill_card(int(skill['seat']),
                                     skill['cost']['card_id'],
                                     int(targets[0]) if targets else None)
            else:
                game.play_card(int(action['seat']), action['card_id'],
                               int(targets[0]) if targets else None)
        except RuleError:
            break
    return _our_view(game)


def _our_view(game: Game) -> dict:
    players = {}
    for player in game.players:
        players[str(player.seat)] = {
            'hp': player.hp, 'hand_count': len(player.hand),
            'equipment_count': len(player.equipment), 'alive': player.alive,
        }
    return {'players': players, 'phase': None, 'current_seat': game.current}


def compare_deltas(scene: dict) -> list[str]:
    expected = deltas(scene.get('before') or {}, scene.get('after') or {})
    our_after = run_our_engine(scene)
    actual = deltas(scene.get('before') or {}, our_after)
    diffs = []
    for seat, exp in expected.items():
        act = actual.get(seat)
        if not act:
            diffs.append(f'{seat}: 我方缺该座位')
            continue
        for field in ('hp_delta', 'hand_delta', 'alive_after'):
            if exp.get(field) != act.get(field):
                diffs.append(f'{seat}.{field}: FreeKill={exp.get(field)} '
                             f'我方={act.get(field)}')
    return diffs
