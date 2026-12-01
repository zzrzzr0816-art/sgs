"""武将覆盖率报表：哪些武将的技能已 IR 化 / 可被自研引擎模拟。

输出：规则资产/武将覆盖报表.json
用法: python -X utf8 脚本\\资产\\生成覆盖报表.py
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))

ASSETS = ROOT / '规则资产'
REPORT_VERSION = 'general-coverage/1'

# 引擎运行时已实现的技能效果（effect.kind）
RUNTIME_EFFECTS = {
    'VIEW_AS': {'*'},  # 所有 VIEW_AS 规则已可执行
    'LOCKED': {'remove_slash_use_limit', 'immune_snatch_and_dismantle',
               'no_distance_limit_for_tricks', 'require_extra_response',
               'immune_slash_when_no_hand', 'reduce_distance',
               'attack_range_plus', 'hp_limit_bonus', 'slash_damage_bonus',
               'strip_killer_skills', 'immune_black_tricks',
               'lose_hp_if_not_lowest', 'lord_guard_ask_others_jink',
               'lord_rescue_extra_heal', 'lord_songwei_black_judge_draw',
               'buqu_survive_dying', 'spade_as_heart',
               'lord_guard_ask_others_slash', 'heal_on_damage_nearby'},
    'TRIGGER': {'gain_damage_source_cards', 'gain_one_card_from_damage_source',
                'draw_then_distribute', 'judge_then_punish_damage_source',
                'draw_when_hand_empty', 'counter_damage_if_attacker_slash',
                'discard_source_then_draw', 'damage_source_lose_hp',
                'gain_card_after_slash_hit', 'prevent_damage_and_draw',
                'force_discard_on_jink', 'gain_card_on_slash_damage',
                'force_attacker_discard', 'heal_ally_when_damaged',
                'lose_hp_then_buff_slash', 'gain_judge_card',
                'draw_bonus', 'draw_cards', 'skip_discard_if_no_slash',
                'judge_to_disable_jink', 'gain_hand_from_others',
                'judge_grief_song', 'gain_dead_player_cards',
                'draw_lost_hp_to_ally', 'draw_three_discard_one',
                'draw_less_damage_more', 'judge_repeatedly_gain_black',
                'draw_on_trick_use', 'discard_heart_transfer_damage',
                'liegong_prevent_jink', 'discard_transfer_slash',
                'judge_black_gain_tian', 'refill_ally_to_max_hp',
                'reorder_top_cards', 'draw_on_equipment_lost',
                'skip_draw_virtual_slash', 'draw_on_red_slash_or_duel',
                'refill_or_trim_ally_hand', 'awaken_zaoxian'},
    'ACTIVE': {'discard_then_draw_same', 'discard_then_heal_target',
               'lose_hp_then_draw', 'give_card_guess_suit_then_damage',
               'discard_two_heal_two', 'discard_then_duel_two',
               'lose_hp_damage_one', 'give_card_heal_accum',
               'discard_then_virtual_duel'},
}


def load(name: str) -> dict:
    return json.loads((ASSETS / name).read_text(encoding='utf-8')).get('items') or {}


def resolve_alias(skill_id: str, skills_asset: dict, ir_skills: dict):
    """包前缀变体技能 -> (基础技能, 别名类型)。

    类型：
    - EXACT：触发事件集合完全一致（规则等价）；
    - VARIANT：事件集合为子集/超集（界/谋/OL 版做了扩展，规则相近但不等价）。
    """
    if skill_id in ir_skills:
        return None
    row = skills_asset.get(skill_id) or {}
    events = set(row.get('events') or ())
    parts = skill_id.split('__')
    for index in range(1, len(parts)):
        candidate = '__'.join(parts[index:])
        if candidate not in ir_skills:
            continue
        base = skills_asset.get(candidate) or {}
        base_events = set(base.get('events') or ())
        if events == base_events:
            return candidate, 'EXACT'
        if base_events and events and (events <= base_events or base_events <= events):
            return candidate, 'VARIANT'
    return None


def main() -> int:
    generals = load('generals.json')
    skills_asset = load('skills.json')
    ir_payload = json.loads((ASSETS / '技能IR.json').read_text(encoding='utf-8'))
    ir_skills = {row['id']: row for row in ir_payload.get('skills') or []}
    alias_count = {'resolved': 0, 'gave_up': 0}

    def runtime_status(skill_id: str) -> str:
        row = ir_skills.get(skill_id)
        if row is None:
            return 'NO_IR'
        skill_type = row.get('type')
        if skill_type == 'VIEW_AS':
            return 'EXECUTABLE'
        kind = (row.get('effect') or {}).get('kind')
        supported = RUNTIME_EFFECTS.get(skill_type or '', set())
        if kind in supported or kind in ('*',):
            return 'EXECUTABLE'
        return 'IR_ONLY'

    generals_report = []
    stats = {'generals': len(generals), 'full_ir': 0, 'full_ir_variant': 0,
             'partial_ir': 0, 'no_ir': 0, 'fully_executable': 0}
    for gid, row in sorted(generals.items()):
        skill_ids = [str(s).rstrip('&') for s in (row.get('skills') or []) if s]
        try:
            skill_ids = [s for s in skill_ids if s in skills_asset]
        except Exception:
            pass
        entries = []
        for sid in skill_ids:
            alias_of = None
            alias_kind = None
            if sid not in ir_skills:
                resolved = resolve_alias(sid, skills_asset, ir_skills)
                if resolved:
                    alias_of, alias_kind = resolved
                    alias_count['resolved'] += 1
                    alias_count[alias_kind.lower()] = alias_count.get(
                        alias_kind.lower(), 0) + 1
                else:
                    alias_count['gave_up'] += 1
            entries.append({'skill': sid, 'ir': sid in ir_skills or bool(alias_of),
                            'alias_of': alias_of, 'alias_kind': alias_kind,
                            'runtime': runtime_status(alias_of or sid)})
        covered = [e for e in entries if e['ir']]
        executable = [e for e in entries if e['runtime'] == 'EXECUTABLE']
        if not entries:
            # 无技能武将（白板/占位）视为覆盖：没有需要 IR 化的技能
            state = 'FULL_IR'
            stats['full_ir'] += 1
        elif len(covered) == len(entries):
            has_variant = any(e.get('alias_kind') == 'VARIANT' for e in entries)
            if has_variant:
                state = 'FULL_IR_VARIANT'
                stats['full_ir_variant'] = stats.get('full_ir_variant', 0) + 1
            else:
                state = 'FULL_IR'
                stats['full_ir'] += 1
        elif covered:
            state = 'PARTIAL_IR'
            stats['partial_ir'] += 1
        else:
            state = 'NO_IR'
            stats['no_ir'] += 1
        if entries and len(executable) == len(entries):
            stats['fully_executable'] += 1
        generals_report.append({
            'id': gid,
            'name_zh': row.get('name_zh'),
            'kingdom': row.get('kingdom'),
            'state': state,
            'skills': entries,
            'ir_coverage': round(len(covered) / max(1, len(entries)), 2),
            'executable_coverage': round(len(executable) / max(1, len(entries)), 2),
        })

    stats['alias_resolved'] = alias_count['resolved']
    stats['alias_gave_up'] = alias_count['gave_up']
    # 可玩武将池（实机对局可用）覆盖统计
    pool_path = ASSETS / '可玩武将池.json'
    playable_stats = {}
    if pool_path.exists():
        pool = json.loads(pool_path.read_text(encoding='utf-8')).get('generals') or []
        by_id_local = {row['id']: row for row in generals_report}
        in_assets = [gid for gid in pool if gid in by_id_local]
        not_in_assets = [gid for gid in pool if gid not in by_id_local]
        covered = [gid for gid in in_assets
                   if by_id_local[gid].get('state') in
                   ('FULL_IR', 'FULL_IR_VARIANT')]
        playable_stats = {
            'generals': len(pool),
            'in_assets': len(in_assets),
            'not_in_assets': not_in_assets[:20],
            'fully_covered': len(covered),
            'missing': [gid for gid in in_assets if gid not in covered][:20],
        }
    report = {
        'schema': REPORT_VERSION,
        'stats': stats,
        'ir_skills': len(ir_skills),
        'playable_pool': playable_stats,
        'generals': generals_report,
    }
    (ASSETS / '武将覆盖报表.json').write_text(
        json.dumps(report, ensure_ascii=False, indent=1), encoding='utf-8')
    print(json.dumps(stats, ensure_ascii=False))
    print('report -> 规则资产/武将覆盖报表.json')
    return 0


if __name__ == '__main__':
    sys.exit(main())
