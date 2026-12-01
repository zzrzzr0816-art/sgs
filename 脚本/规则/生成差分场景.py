"""差分场景生成器（Phase 2）：用 FreeKill/ltk 生成脚本化场景的真实状态变化（golden）。

场景定义见 sgs_rules/scenes.py。输出：规则资产/差分场景.json
用法: python -X utf8 脚本\\规则\\生成差分场景.py
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))

from sgs_rules.scenes import SCENES, state_view  # noqa: E402

OUT = ROOT / '规则资产' / '差分场景.json'
GENERALS = ['guanyu', 'zhaoyun', 'xuchu', 'luxun']


def card_spec(card: dict) -> dict:
    return {'name': card['name'], 'suit': card['suit'], 'number': card['number']}


def main() -> int:
    from ltk引擎.client import LtkOracleClient, LtkError

    results = []
    with LtkOracleClient() as client:
        start = client.new_match(seed=1, generals=GENERALS)
        if not start.get('ok', True):
            print('new_match 失败:', start)
            return 1
        for scene in SCENES:
            name = scene['name']
            hands = {str(seat): [card_spec(card) for card in cards]
                     for seat, cards in scene['hands'].items()}
            deck = [card_spec(card) for card in scene.get('extra_deck') or []]
            nm = client.new_match(seed=1, generals=GENERALS, opening_hands=hands,
                                  extra_deck=deck)
            hp_patch = {str(seat): {'hp': hp}
                        for seat, hp in (scene.get('hp') or {}).items()}
            if hp_patch:
                client.import_full_state({'hp_by_seat': hp_patch})
            before = state_view(client.observe(full=True)['state'])
            action = scene['action']
            play = client.call('confirmed_play',
                               seat=action['seat'],
                               card=card_spec(action['card']),
                               targets=action.get('targets') or [],
                               evidence_frame=1, max_steps=200, max_ms=1500)['result']
            after = state_view(client.observe(full=True)['state'])
            row = {'name': name, 'generals': GENERALS,
                   'hands': hands, 'hp': hp_patch, 'extra_deck': deck,
                   'action': action, 'before': before, 'after': after,
                   'freekill': {'ok': bool(play.get('ok')),
                                'error': play.get('error')}}
            results.append(row)
            print(f"{name}: ok={play.get('ok')} err={play.get('error')}")
    OUT.write_text(json.dumps({'schema': 'sgs-diff-scenes/1',
                               'source': 'FreeKill (GPLv3) 对照数据',
                               'scenes': results},
                              ensure_ascii=False, indent=1), encoding='utf-8')
    print(f'已写入 {OUT}，场景 {len(results)} 个')
    return 0


if __name__ == '__main__':
    sys.exit(main())
