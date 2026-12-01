"""差分场景生成器（Phase 2）：用 FreeKill/ltk 生成脚本化场景的真实状态变化（golden）。

起手牌从 ltk 返回的 deck_probe（真实牌堆牌面）构造，确保每张牌都能精确落位。
流程：probe -> new_match(精确起手) -> 动作 -> 处理响应窗口 -> 记录前后状态。
输出：规则资产/差分场景.json
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))

from sgs_rules.scenes import GENERALS, SCENES, state_view  # noqa: E402

OUT = ROOT / '规则资产' / '差分场景.json'
DEAL_COUNTS = {1: 5, 2: 4, 3: 4, 4: 5}


def gen_face(card: dict) -> dict:
    return {'name': card['name'], 'suit': int(card['suit']), 'number': int(card['number'])}


def face(row: dict) -> dict:
    return {'name': row['name'], 'suit': int(row['suit']), 'number': int(row['number'])}


def build_hands(probe: list[dict], scene: dict, trans: dict) -> dict:
    """从本局牌堆中挑出合法起手牌面（牌面 name 用中文，额外记录 card_id 供自研引擎）。"""
    pool = [dict(row) for row in probe]
    used: set[int] = set()

    def take(name_en: str | None = None) -> dict | None:
        for row in pool:
            if row.get('id') in used:
                continue
            if name_en is not None and row.get('name') != name_en:
                continue
            used.add(row['id'])
            zh = trans.get(str(row['name']), str(row['name']))
            return {'name': zh, 'card_id': str(row['name']),
                    'suit': int(row['suit']), 'number': int(row['number'])}
        return None

    hands: dict[int, list[dict]] = {}
    for seat in (1, 2, 3, 4):
        count = DEAL_COUNTS[seat]
        cards = []
        if seat == 1:
            wanted_en = scene['action'].get('card_id') or 'slash'
            picked = take(wanted_en) or take()
            cards.append(picked)
            scene['action']['name'] = picked['name']
            scene['action']['card_id'] = picked['card_id']
            scene['action']['suit'] = picked['suit']
            scene['action']['number'] = picked['number']
        while len(cards) < count:
            picked = take()
            if picked is None:
                break
            cards.append(picked)
        hands[seat] = cards
    return hands


def settle(client, scene: dict, max_rounds: int = 10) -> list[dict]:
    """处理动作后的所有响应窗口：目标出闪/不出；出牌请求保留（表示已回到出牌阶段）。"""
    handled = []
    for _ in range(max_rounds):
        pending = client.call('pending_request')['result']
        requests = pending.get('requests') or []
        if not requests:
            break
        acted = False
        for request in requests:
            seat = int(request.get('seat'))
            command = str(request.get('command') or '')
            if command == 'PlayCard':
                continue  # 出牌阶段的请求：不是响应窗口
            response = scene.get('response')
            if (response and int(response['seat']) == seat
                    and command in ('AskForUseCard', 'AskForCard')):
                res = client.call('force_respond', seat=seat, card=face(response),
                                  evidence_frame=1)['result']
                handled.append({'action': 'respond', 'seat': seat,
                                'ok': bool(res.get('ok')), 'error': res.get('error')})
                acted = True
                break
            res = client.call('abort_pending', seat=seat, max_rounds=8)['result']
            aborted = int(res.get('aborted') or 0)
            handled.append({'action': 'abort', 'seat': seat,
                            'ok': bool(res.get('ok')), 'aborted': aborted})
            acted = True
            if aborted == 0:
                # abort 无效（响应请求未被消掉）：直接收尾，避免死循环刷请求
                return handled + [{'action': 'abort_ineffective', 'seat': seat}]
            break
        if not acted:
            break
    return handled


def main() -> int:
    from ltk引擎.client import LtkOracleClient

    results = []
    with LtkOracleClient() as client:
        import json as _json
        assets = _json.loads((ROOT / '规则资产' / 'translations.json')
                             .read_text(encoding='utf-8')).get('items') or {}
        probe_match = client.new_match(seed=1, generals=GENERALS)
        faces = client.call('export_match_deck')['result'].get('faces') or []
        probe = [dict(row, id=index) for index, row in enumerate(faces)]
        print('本局牌堆牌面:', len(probe))
        for scene in SCENES:
            hands = build_hands(probe, scene, assets)
            hands_fk = {str(seat): [face(card) for card in cards]
                        for seat, cards in hands.items()}
            nm = client.new_match(seed=1, generals=GENERALS, opening_hands=hands_fk)
            hp_patch = {str(seat): {'hp': hp}
                        for seat, hp in (scene.get('hp') or {}).items()}
            if hp_patch:
                client.import_full_state({'hp_by_seat': hp_patch})
            # 用 set_state 把手牌同步成场景需要的精确牌面（东方/英文 id 均按中文名匹配）
            client.call('set_state', patch={
                'evidence_frame': 1,
                'hand_faces': {str(seat): [gen_face(card) for card in cards]
                               for seat, cards in hands.items()}})
            check = client.observe(full=True)['state']
            hand_ok = True
            for seat, cards in hands.items():
                real = next((p for p in check['players'] if p['seat'] == seat), None)
                names = [x['name'] for x in (real or {}).get('hand') or []]
                want = sorted(card['name'] for card in cards)
                if sorted(names) != want:
                    hand_ok = False
            before = state_view(check)
            action = scene['action']
            play = client.call('force_play',
                               seat=action['seat'], card=face(action),
                               targets=action.get('targets') or [],
                               evidence_frame=1)['result']
            handled = settle(client, scene)
            after = state_view(client.observe(full=True)['state'])
            row = {'name': scene['name'], 'generals': GENERALS,
                   'hand_synced': bool(hand_ok),
                   'hands': hands_fk, 'hands_detail': hands,
                   'hp': hp_patch, 'action': action,
                   'before': before, 'after': after,
                   'freekill': {'ok': bool(play.get('ok')),
                                'error': play.get('error'),
                                'landed': play.get('landed'),
                                'responses': handled,
                                'deal_debug': nm.get('deal_debug')}}
            results.append(row)
            delta_view = {seat: (view.get('hp'), view.get('hand_count'))
                          for seat, view in (after.get('players') or {}).items()}
            print(f"{scene['name']}: ok={play.get('ok')} "
                  f"landed={play.get('landed')} deal={nm.get('deal_debug')} "
                  f"responses={handled} after={delta_view}")
    OUT.write_text(json.dumps({'schema': 'sgs-diff-scenes/1',
                               'source': 'FreeKill (GPLv3) 对照数据',
                               'scenes': results},
                              ensure_ascii=False, indent=1), encoding='utf-8')
    print(f'已写入 {OUT}，场景 {len(results)} 个')
    return 0


if __name__ == '__main__':
    sys.exit(main())
