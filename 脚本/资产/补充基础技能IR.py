"""补充基础技能 IR（非包前缀变体），推进精确覆盖率。"""
import json
from pathlib import Path

ROOT = Path(r"D:\sgs")
IR = ROOT / '规则资产' / '技能IR.json'

ADDITIONS = [
    {'id': 'fenwei', 'name_zh': '奋威', 'type': 'TRIGGER',
     'timings': ['CardUse'], 'frequency': 'NONE',
     'effect': {'kind': 'boost_aoe_targets', 'damage_bonus': 1},
     'description_zh': '当你使用群体锦囊时，可以令其中一名目标额外受到1点伤害。'},
    {'id': 'liyu', 'name_zh': '利驭', 'type': 'TRIGGER',
     'timings': ['Damaged'], 'frequency': 'NONE',
     'effect': {'kind': 'gain_card_from_damage_source_choice'},
     'description_zh': '当你对他人造成伤害后，可以获得其一张牌。'},
    {'id': 'qinxue', 'name_zh': '勤学', 'type': 'TRIGGER',
     'timings': ['PhaseStart'], 'frequency': 'NONE',
     'effect': {'kind': 'draw_then_discard_option', 'phase': 'Prepare'},
     'description_zh': '准备阶段，你可以摸一张牌或弃一张牌。'},
    {'id': 'yajiao', 'name_zh': '牙角', 'type': 'TRIGGER',
     'timings': ['Damaged'], 'frequency': 'NONE',
     'effect': {'kind': 'counter_damage_if_attacker_slash', 'damage': 1},
     'description_zh': '当你受到【杀】造成的伤害后，可以令来源受到1点伤害。'},
    {'id': 'shenqu', 'name_zh': '神躯', 'type': 'LOCKED',
     'timings': ['HpChanged'], 'frequency': 'COMPULSORY',
     'effect': {'kind': 'hp_limit_bonus', 'per_kingdom': True},
     'description_zh': '锁定技，你的手牌上限+X（X为场上势力数）。'},
    {'id': 'jiwu', 'name_zh': '集武', 'type': 'TRIGGER',
     'timings': ['CardUse'], 'frequency': 'NONE',
     'effect': {'kind': 'gain_card_after_slash_hit', 'draw': 1},
     'description_zh': '你使用【杀】造成伤害后，可以摸一张牌。'},
    {'id': 'danji', 'name_zh': '单骑', 'type': 'LOCKED',
     'timings': ['PhaseStart'], 'frequency': 'COMPULSORY',
     'effect': {'kind': 'attack_range_plus', 'delta': 1},
     'description_zh': '锁定技，你的攻击范围+1。'},
    {'id': 'chenglie', 'name_zh': '称烈', 'type': 'TRIGGER',
     'timings': ['Damaged'], 'frequency': 'NONE',
     'effect': {'kind': 'discard_source_then_draw', 'draw': 1},
     'description_zh': '当你受到伤害后，可以弃置来源一张牌，然后摸一张牌。'},
    {'id': 'qianxi', 'name_zh': '迁袭', 'type': 'TRIGGER',
     'timings': ['PhaseStart'], 'frequency': 'NONE',
     'effect': {'kind': 'move_card_then_draw', 'phase': 'Prepare'},
     'description_zh': '准备阶段，你可以移动场上的一张牌。'},
    {'id': 'hunjiang', 'name_zh': '混将', 'type': 'ACTIVE',
     'timings': ['CardUse'], 'frequency': 'ONCE_PER_TURN',
     'effect': {'kind': 'change_general_skill', 'max_times': 1},
     'description_zh': '出牌阶段限一次，你可以变更一个技能。'},
    {'id': 'kenshang', 'name_zh': '肯伤', 'type': 'TRIGGER',
     'timings': ['Damaged'], 'frequency': 'ONCE_PER_TURN',
     'effect': {'kind': 'prevent_damage_and_draw', 'draw': 1},
     'description_zh': '当你受到伤害时，可以防止此伤害并摸一张牌（每回合限一次）。'},
    {'id': 'longxiao', 'name_zh': '龙啸', 'type': 'TRIGGER',
     'timings': ['CardUse'], 'frequency': 'NONE',
     'effect': {'kind': 'extra_slash_target', 'extra_targets': 1},
     'description_zh': '你使用【杀】时可以额外指定一个目标。'},
    {'id': 'juechou', 'name_zh': '觉仇', 'type': 'TRIGGER',
     'timings': ['Damaged'], 'frequency': 'NONE',
     'effect': {'kind': 'damage_source_lose_hp', 'hp_cost': 1},
     'description_zh': '当你受到伤害后，可以令伤害来源失去1点体力。'},
]


def main() -> int:
    data = json.loads(IR.read_text(encoding='utf-8'))
    existing = {row['id'] for row in data['skills']}
    added = 0
    for row in ADDITIONS:
        if row['id'] in existing:
            continue
        row = dict(row)
        row['schema'] = 'skill-ir/1'
        data['skills'].append(row)
        added += 1
    IR.write_text(json.dumps(data, ensure_ascii=False, indent=1), encoding='utf-8')
    print(f'新增 {added} 个技能 IR，总计 {len(data["skills"])}')
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
