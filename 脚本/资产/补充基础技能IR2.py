"""补充第二批基础技能 IR（非包前缀变体）。"""
import json
from pathlib import Path

IR = Path(r"D:\sgs") / '规则资产' / '技能IR.json'

ADDITIONS = [
    {'id': 'zhaxiang', 'name_zh': '诈降', 'type': 'TRIGGER',
     'timings': ['Damaged'], 'frequency': 'NONE',
     'effect': {'kind': 'lose_hp_then_buff_slash', 'hp_cost': 1},
     'description_zh': '当你受到伤害后，可以失去1点体力，然后本回合你的【杀】伤害+1。'},
    {'id': 'quhu', 'name_zh': '屈虎', 'type': 'TRIGGER',
     'timings': ['Damaged'], 'frequency': 'ONCE_PER_TURN',
     'effect': {'kind': 'force_attacker_discard', 'discard': 1},
     'description_zh': '当你受到伤害后，可以令伤害来源弃置一张牌。'},
    {'id': 'botu', 'name_zh': '博图', 'type': 'TRIGGER',
     'timings': ['PhaseEnd'], 'frequency': 'NONE',
     'effect': {'kind': 'extra_turn_if_discarded_types', 'types': 4},
     'description_zh': '弃牌阶段结束时，若你本回合弃置过四种花色，可以进行一个额外回合。'},
    {'id': 'mengjin', 'name_zh': '猛进', 'type': 'TRIGGER',
     'timings': ['CardRespond'], 'frequency': 'NONE',
     'effect': {'kind': 'force_discard_on_jink', 'discard': 1},
     'description_zh': '当你使用的【杀】被【闪】抵消时，可以弃置其一张牌。'},
    {'id': 'chongzhen', 'name_zh': '冲阵', 'type': 'TRIGGER',
     'timings': ['CardUse'], 'frequency': 'NONE',
     'effect': {'kind': 'gain_card_on_slash_damage', 'gain': 1},
     'description_zh': '你使用【杀】造成伤害后，可以获得其一张牌。'},
    {'id': 'zhongyi', 'name_zh': '忠义', 'type': 'TRIGGER',
     'timings': ['Damaged'], 'frequency': 'NONE',
     'effect': {'kind': 'heal_ally_when_damaged', 'heal': 1},
     'description_zh': '当你受到伤害后，可以令一名友方角色回复1点体力。'},
    {'id': 'jiuzhu', 'name_zh': '救主', 'type': 'TRIGGER',
     'timings': ['Damaged'], 'frequency': 'NONE',
     'effect': {'kind': 'redirect_damage_to_self', 'damage': 1},
     'description_zh': '当你受到伤害时，可以令一名友方角色代替你承受此伤害。'},
    {'id': 'zhanshen', 'name_zh': '战神', 'type': 'LOCKED',
     'timings': ['CardUse'], 'frequency': 'COMPULSORY',
     'effect': {'kind': 'slash_damage_bonus', 'delta': 1},
     'description_zh': '锁定技，你使用【杀】造成的伤害+1。'},
    {'id': 'xianfu', 'name_zh': '先辅', 'type': 'TRIGGER',
     'timings': ['GameStart'], 'frequency': 'NONE',
     'effect': {'kind': 'choose_ally_share_damage'},
     'description_zh': '游戏开始时，你可以选择一名其他角色；当你或该角色受到伤害后，另一方可摸牌。'},
    {'id': 'chouce', 'name_zh': '筹策', 'type': 'TRIGGER',
     'timings': ['JudgeFinish'], 'frequency': 'NONE',
     'effect': {'kind': 'judge_black_draw_two', 'draw': 2},
     'description_zh': '你的判定牌生效后，若为黑色，你可以摸两张牌。'},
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
    print(f'新增 {added}，总计 {len(data["skills"])}')
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
