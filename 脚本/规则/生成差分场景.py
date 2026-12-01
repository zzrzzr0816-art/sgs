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


def deal_counts_for(scene: dict) -> dict:
    return dict(scene.get('deal_counts') or DEAL_COUNTS)


def gen_face(card: dict) -> dict:
    return {'name': card['name'], 'suit': int(card['suit']), 'number': int(card['number'])}


def face(row: dict) -> dict:
    return {'name': row['name'], 'suit': int(row['suit']), 'number': int(row['number'])}


FILLER_NAMES = ('桃', '酒', '过河拆桥', '顺手牵羊', '无中生有', '五谷丰登',
                '铁索连环', '乐不思蜀', '兵粮寸断', '闪电')


def build_hands(probe: list[dict], scene: dict, trans: dict) -> dict:
    """从本局牌堆挑合法起手：动作牌 + 响应牌（若场景需要）+ 无干扰填充牌。

    填充牌刻意避开 闪/杀，避免我们的引擎被手牌里的意外响应干扰；
    场景需要的响应牌（如目标手里的闪）单独精确放入对应座位。
    """
    pool = [dict(row) for row in probe]
    used: set[int] = set()
    zh_to_en = {str(value): str(key) for key, value in (trans or {}).items()
                if isinstance(value, str)}

    def take_by_name(name_en: str | None, suits: tuple | None = None):
        for row in pool:
            key = (row.get('name'), row.get('suit'), row.get('number'))
            if row.get('id') in used or key in getattr(take_by_name, 'faces', set()):
                continue
            if name_en is not None and str(row.get('name')) != name_en:
                continue
            if suits is not None and int(row.get('suit')) not in suits:
                continue
            used.add(row['id'])
            take_by_name.faces = getattr(take_by_name, 'faces', set())
            take_by_name.faces.add((row.get('name'), row.get('suit'), row.get('number')))
            zh = trans.get(str(row['name']), str(row['name']))
            return {'name': zh, 'card_id': str(row['name']),
                    'suit': int(row['suit']), 'number': int(row['number'])}
        return None

    # 技能对费用牌的要求（花色/牌名）
    SKILL_COST_RULE = {
        'wusheng': {'suits': (2, 4)},      # 红色（♥/♦）
        'jijiu': {'suits': (2, 4)},
        'qingguo': {'suits': (1, 3)},      # 黑色（♠/♣）
        'longdan': {'name': 'jink'},
    }
    skill = scene.get('skill') or {}
    skill_rule = SKILL_COST_RULE.get(skill.get('id') or '', {})

    hands: dict[int, list[dict]] = {1: [], 2: [], 3: [], 4: []}
    # 1) 动作牌（固定给 seat1；技能场景用技能费用牌）
    actions = scene.get('actions') or [scene['action']]
    for action in actions:
        cost = action.get('cost') or {}
        action_en = (cost.get('card_id') or action.get('card_id')
                     or skill_rule.get('name')
                     or (skill or {}).get('cost', {}).get('card_id') or 'slash')
        card = (take_by_name(action_en, skill_rule.get('suits'))
                or take_by_name(action_en) or take_by_name(None))
        hands[1].append(card)
        action.update({'name': card['name'], 'card_id': card['card_id'],
                       'suit': card['suit'], 'number': card['number']})
        if cost:
            cost.update({'name': card['name'], 'card_id': card['card_id'],
                         'suit': card['suit'], 'number': card['number']})
    if skill and actions:
        skill['cost'].update({'name': actions[0]['name'],
                              'card_id': actions[0]['card_id'],
                              'suit': actions[0]['suit'],
                              'number': actions[0]['number']})
    if skill and actions:
        skill['cost'].update({'name': actions[0]['name'],
                              'card_id': actions[0]['card_id'],
                              'suit': actions[0]['suit'],
                              'number': actions[0]['number']})
    # 2) 场景响应牌（如目标手里的闪）
    response = scene.get('response')
    if response:
        resp_en = response.get('card_id') or 'jink'
        resp_card = take_by_name(resp_en)
        if resp_card:
            hands[int(response['seat'])].append(resp_card)
            response.update({'name': resp_card['name'],
                             'card_id': resp_card['card_id'],
                             'suit': resp_card['suit'],
                             'number': resp_card['number']})
    # 3) 无干扰填充（按场景发牌数量）
    counts = deal_counts_for(scene)
    for seat in (1, 2, 3, 4):
        while len(hands[seat]) < counts.get(seat, 0):
            filler = None
            for name in FILLER_NAMES:
                filler = take_by_name(zh_to_en.get(name))
                if filler:
                    break
            if filler is None:
                break  # 不用任意牌兜底，避免把杀/闪混进起手干扰响应
            hands[seat].append(filler)
    return hands
def settle(client, scene: dict, max_rounds: int = 10) -> list[dict]:
    """处理动作后的所有响应窗口：目标出闪/不出（submit_input 驱动影子请求）。"""
    handled = []
    for _ in range(max_rounds):
        pending = client.call('pending_request')['result']
        requests = pending.get('requests') or []
        if not requests:
            break
        trigger = scene.get('trigger') or {}
        request = None
        for row in requests:
            command = str(row.get('command') or '')
            if command == 'PlayCard':
                continue
            # 场景需要接受的触发窗口：留给主流程（不在这里取消）
            if (command == 'AskForSkillInvoke' and trigger.get('seat') is not None
                    and int(row.get('seat')) == int(trigger['seat'])):
                return handled
            request = row
            break
        if request is None:
            break
        seat = int(request.get('seat'))
        command = str(request.get('command') or '')
        response = scene.get('response')
        if (response and int(response['seat']) == seat
                and command in ('AskForUseCard', 'AskForCard')):
            res = client.call('submit_input', seat=seat,
                              input={'reply': 'card', 'card': face(response),
                                     'targets': []})['result']
            handled.append({'action': 'respond', 'seat': seat,
                            'ok': bool(res.get('ok')), 'error': res.get('error')})
        else:
            res = client.call('submit_input', seat=seat,
                              input={'reply': 'cancel'})['result']
            handled.append({'action': 'cancel', 'seat': seat,
                            'ok': bool(res.get('ok')), 'error': res.get('error')})
        if not handled[-1].get('ok'):
            handled.append({'action': 'settle_ineffective', 'seat': seat,
                            'error': handled[-1].get('error')})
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
            generals = scene.get('generals') or GENERALS
            nm = client.new_match(seed=1, generals=generals, opening_hands=hands_fk)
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
            actions = scene.get('actions') or [scene['action']]
            handled = []
            play = {}
            for index, action in enumerate(actions, start=1):
                skill = (scene.get('skill') if len(actions) == 1 else None)
                if isinstance(action.get('skill'), dict):
                    skill = action['skill']
                if action.get('kind') == 'active':
                    cost = action.get('cost') or {}
                    cost_cards = [face(cost)] if cost.get('card_id') else []
                    play = client.call('force_skill',
                                       seat=action['seat'], skill=action['skill'],
                                       cost_cards=cost_cards,
                                       targets=action.get('targets') or [],
                                       evidence_frame=index)['result']
                elif skill:
                    play = client.call('play_view_as',
                                       seat=skill['seat'], skill=skill['id'],
                                       cost_cards=[face(skill['cost'])],
                                       targets=skill.get('targets') or [],
                                       evidence_frame=index)['result']
                elif action.get('kind') == 'submit':
                    play = client.call('submit_input', seat=action['seat'],
                                       input={'reply': 'card', 'card': face(action),
                                              'targets': action.get('targets') or []})['result']
                else:
                    play = client.call('force_play',
                                       seat=action['seat'], card=face(action),
                                       targets=action.get('targets') or [],
                                       evidence_frame=index)['result']
                handled.append({'action': 'play', 'index': index,
                                'ok': bool(play.get('ok')),
                                'error': play.get('error')})
                # 场景显式响应脚本（如无双：目标先出一张闪，再不出）
                script = (action.get('response_script')
                          or (scene.get('response_script')
                              if index == len(actions) else []) or [])
                for item in script:
                    payload = {'reply': item.get('reply') or 'cancel'}
                    if item.get('reply') == 'card' and item.get('use_response'):
                        payload['card'] = face(scene['response'])
                    answer = client.call('submit_input', seat=item['seat'],
                                         input=payload)['result']
                    handled.append({'action': 'script_response',
                                    'seat': item['seat'],
                                    'ok': bool(answer.get('ok')),
                                    'error': answer.get('error')})
                handled.extend(settle(client, scene))
            trigger = scene.get('trigger') or {}
            if trigger:
                pending_after = client.call('pending_request')['result'].get('requests') or []
                for row in pending_after:
                    if (str(row.get('command') or '') == 'AskForSkillInvoke'
                            and int(row.get('seat')) == int(trigger['seat'])):
                        accept = client.call('submit_input', seat=trigger['seat'],
                                             input={'reply': 'choice', 'value': True})['result']
                        handled.append({'action': 'trigger_accept',
                                        'seat': trigger['seat'],
                                        'skill': trigger.get('skill'),
                                        'ok': bool(accept.get('ok')),
                                        'error': accept.get('error')})
                handled.extend(settle(client, scene))
            after = state_view(client.observe(full=True)['state'])
            row = {'name': scene['name'], 'generals': scene.get('generals') or GENERALS,
                   'hand_synced': bool(hand_ok),
                   'hands': hands_fk, 'hands_detail': hands,
                   'hp': hp_patch, 'action': scene['action'],
                   'actions': actions,
                   'skill': scene.get('skill'),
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
