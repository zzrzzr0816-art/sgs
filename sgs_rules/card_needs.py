"""Runtime Compiler：从 Skill IR 推导武将 card_needs（决策辅助数据）。

card_needs 只描述“技能需要的材料/响应/判定配合/条件性装备联动”，
不改变规则合法性，装备联动一律放在 conditional 里，绝不标记为必备。
"""
from __future__ import annotations

import json
from pathlib import Path

SCHEMA = 'card-needs/1'

# 判定类效果（需要判定/改判配合）
JUDGE_EFFECTS = {
    'judge_to_disable_jink', 'gain_judge_card', 'judge_then_punish_damage_source',
    'judge_black_draw_two',
}
# 响应类效果
RESPONSE_EFFECTS = {
    'require_extra_response', 'counter_damage_if_attacker_slash',
    'force_discard_on_jink', 'gain_card_after_slash_hit',
}
# 条件性装备联动：需某类装备/武器才能发挥
EQUIPMENT_SYNERGY = {
    'axe': '贯石斧', 'eight_diagram': '八卦阵', 'vine': '藤甲',
    'nioh_shield': '仁王盾', 'kylin_bow': '麒麟弓',
}


def _suit_requirement(from_cards: dict) -> dict:
    req = {'count': int(from_cards.get('count') or 1)}
    if from_cards.get('suit'):
        req['suit'] = from_cards['suit']
    if from_cards.get('color'):
        req['color'] = from_cards['color']
    if from_cards.get('name'):
        req['name'] = from_cards['name']
    return req


def derive_card_needs(general_id: str, skills: list[str],
                      ir_map: dict[str, dict]) -> dict:
    """根据武将技能列表推导 card_needs（只依赖技能 IR，不引入角色专用世界规则）。"""
    materials: list[dict] = []
    response: list[dict] = []
    judge: list[dict] = []
    conditional_equipment: list[dict] = []
    executable: list[str] = []
    unimplemented: list[str] = []

    for skill_id in skills:
        row = ir_map.get(skill_id)
        if not row:
            unimplemented.append(skill_id)
            continue
        executable.append(skill_id)
        skill_type = row.get('type')
        view_as = row.get('view_as') or {}
        if view_as.get('from_cards'):
            material = _suit_requirement(view_as['from_cards'])
            material['skill'] = skill_id
            material['as_card'] = view_as.get('as_card')
            materials.append(material)
        effect = row.get('effect') or {}
        kind = effect.get('kind')
        if kind in JUDGE_EFFECTS or skill_type == 'VIEW_AS' and 'judge' in str(kind):
            judge.append({'skill': skill_id, 'kind': kind})
        if kind in RESPONSE_EFFECTS:
            response.append({'skill': skill_id, 'kind': kind,
                             'cards': effect.get('cards') or []})
        if kind == 'require_extra_response':
            response.append({'skill': 'slash_respond_extra',
                             'note': '目标需要两张【闪】才能抵消该角色的【杀】'})
        for equip_id, equip_name in EQUIPMENT_SYNERGY.items():
            if kind and equip_id in str(kind):
                conditional_equipment.append(
                    {'skill': skill_id, 'equipment': equip_id,
                     'name_zh': equip_name, 'required': False})
    return {
        'general': general_id,
        'card_materials': materials,
        'response_needs': response,
        'judge_support': judge,
        'conditional_equipment': conditional_equipment,
        'executable_skills': executable,
        'unimplemented_skills': unimplemented,
    }


def build_all(generals_asset: dict, ir_payload: dict) -> dict:
    ir_map = {row['id']: row for row in ir_payload.get('skills') or []}
    out = {}
    for gid, general in sorted(generals_asset.items()):
        skills = [str(s).rstrip('&') for s in (general.get('skills') or []) if s]
        needs = derive_card_needs(gid, skills, ir_map)
        if needs['executable_skills']:
            out[gid] = needs
    return {'schema': SCHEMA,
            'source': 'derived-from-skill-ir（技能材料/响应/判定/条件装备联动）',
            'generals': out}
