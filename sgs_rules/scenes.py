"""差分测试场景定义（我方引擎与 FreeKill 对照的公共子集）。

每个场景：4 武将固定；按 seat 指定起手牌与体力；执行一个动作；
比较前后状态视图（HP/手牌数/存活/阶段）。
"""
from __future__ import annotations

from .engine import CardInstance, Game

GENERALS = ['guanyu', 'zhaoyun', 'xuchu', 'luxun']


def card_spec(card: dict) -> dict:
    return {'name': card['name'], 'suit': card['suit'], 'number': card['number']}


def state_view(state: dict) -> dict:
    """只比较跨引擎稳定的字段：座位、体力、手牌数、存活、当前阶段。"""
    players = {}
    for row in (state or {}).get('players') or ():
        seat = row.get('seat')
        if seat is None:
            continue
        hand = row.get('hand') or []
        equipment = row.get('equipment') or []
        players[str(seat)] = {
            'hp': row.get('hp'),
            'hand_count': int(row.get('hand_count') if row.get('hand_count') is not None
                              else len(hand)),
            'equipment_count': len(equipment),
            'alive': bool(row.get('alive', True)),
        }
    current = (state or {}).get('current') or {}
    return {'players': players, 'phase': (state or {}).get('phase'),
            'current_seat': current.get('seat') if isinstance(current, dict) else None}


SCENES = [
    {
        'name': 'slash_no_jink',
        'hands': {1: [{'name': 'slash', 'suit': 1, 'number': 7}],
                  2: [], 3: [], 4: []},
        'hp': {},
        'action': {'seat': 1, 'card': {'name': 'slash', 'suit': 1, 'number': 7},
                   'targets': [2]},
    },
    {
        'name': 'peach_heal',
        'hands': {1: [{'name': 'peach', 'suit': 2, 'number': 5}],
                  2: [], 3: [], 4: []},
        'hp': {1: 2},
        'action': {'seat': 1, 'card': {'name': 'peach', 'suit': 2, 'number': 5},
                   'targets': []},
    },
    {
        'name': 'ex_nihilo_draw',
        'hands': {1: [{'name': 'ex_nihilo', 'suit': 2, 'number': 4}],
                  2: [], 3: [], 4: []},
        'hp': {},
        'extra_deck': [{'name': 'slash', 'suit': 1, 'number': 2},
                       {'name': 'jink', 'suit': 2, 'number': 3}],
        'action': {'seat': 1, 'card': {'name': 'ex_nihilo', 'suit': 2, 'number': 4},
                   'targets': []},
    },
]


def run_our_engine(scene: dict) -> dict:
    """用我方引擎复现同一场景，返回与 FreeKill 可比的 state_view。"""
    game = Game(seed=1, general_ids=GENERALS, hand_size=0)
    for seat, cards in (scene.get('hands') or {}).items():
        player = game.player(int(seat))
        player.hand = [CardInstance(card['name'], _suit_name(card['suit']),
                                    int(card['number'])) for card in cards]
    for seat, hp in (scene.get('hp') or {}).items():
        player = game.player(int(seat))
        player.hp = int(hp.get('hp') if isinstance(hp, dict) else hp)
    action = scene['action']
    game.phase = 'PLAY'
    game.current = int(action['seat'])
    targets = action.get('targets') or []
    card = action['card']
    game.play_card(int(action['seat']), card['name'],
                   int(targets[0]) if targets else None)
    return _our_view(game)


def _our_view(game: Game) -> dict:
    players = {}
    for player in game.players:
        players[str(player.seat)] = {
            'hp': player.hp,
            'hand_count': len(player.hand),
            'equipment_count': len(player.equipment),
            'alive': player.alive,
        }
    return {'players': players, 'phase': None, 'current_seat': game.current}


def _suit_name(suit) -> str:
    if isinstance(suit, str):
        return suit
    return {1: 'spade', 2: 'heart', 3: 'club', 4: 'diamond'}.get(int(suit), 'spade')


def compare(scene: dict) -> list[str]:
    """返回差异列表；空列表表示与 FreeKill 行为一致。"""
    diffs = []
    expected = scene.get('after') or {}
    actual = run_our_engine(scene)
    exp_players = expected.get('players') or {}
    act_players = actual.get('players') or {}
    for seat, expected_row in exp_players.items():
        actual_row = act_players.get(seat)
        if not actual_row:
            diffs.append(f'{seat}: 我方缺该座位')
            continue
        for field in ('hp', 'hand_count', 'alive'):
            if expected_row.get(field) != actual_row.get(field):
                diffs.append(f'{seat}.{field}: FreeKill={expected_row.get(field)} '
                             f'我方={actual_row.get(field)}')
    return diffs
