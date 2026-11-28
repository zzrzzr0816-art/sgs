"""Rebuild package-organized rule templates. Strategy tags never become effects."""
from pathlib import Path
import hashlib
import json
import re
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from scripts.import_generals import parse_file
from world_model.standard_specs import SPECS
from world_model.standard_runtime import PROGRAMS
from world_model.card_rules import CardRulesMixin
from world_model.card_scope import TERMS,CARD_EFFECT_SCOPES,DEFAULT_OWN_COST_ZONES,XIAOJIE_COST_SCOPES
from world_model.timing import contract_for,EVENTS,WINDOWS,QUERIES,ALIASES,ACTIVATION_TYPES


def write(path, data):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data, ensure_ascii=False, indent=2) + '\n', encoding='utf8')


def build():
    out = ROOT / '模型'
    hp = {}
    for path in sorted((ROOT / '_hp_data').glob('*.json')):
        for row in json.loads(path.read_text(encoding='utf8')):
            hp[(row['series'], row['sub'], row['name'])] = row
    handbook_path = ROOT / '三国杀351武将_2v2配合与AI决策手册.md'
    handbook = handbook_path.read_text(encoding='utf8')
    characters = []
    total_skills = 0
    standard_skills = []
    bindings=json.loads((ROOT/'world_model/standard_source_bindings.json').read_text(encoding='utf8'))
    mechanisms = {
        'card_property': ('点数', '花色', '颜色', '视为', '当作'),
        'pindian': ('拼点',), 'seat_change': ('座次', '交换位置', '换位'),
        'character_change': ('武将牌', '更换武将', '变更武将'),
        'special_zone': ('置于', '武将牌上', '移出游戏'),
        'card_move': ('弃置', '获得', '交给', '置入', '置于'),
        'judgment': ('判定', '判定区'), 'damage': ('伤害',),
        'hp': ('体力',), 'response': ('打出', '响应', '使用'),
    }
    for path in sorted((ROOT / '武将文本').rglob('*.txt')):
        rel = path.relative_to(ROOT / '武将文本')
        entry = parse_file(path)
        series, sub = rel.parts[:2]
        row = hp.get((series, sub, path.stem))
        if row is None:
            # Some HP imports drop the displayed 极/志/界 prefix.
            row = hp.get((series, sub, re.sub(r'^[极志界]', '', path.stem)))
        if row is None:
            raise ValueError(f'Missing HP source: {rel}')
        if entry['display_name'] not in handbook:
            raise ValueError(f'Character missing from handbook: {rel}')
        skills = []
        for s in entry['skills']:
            text = s['rule_text']
            skills.append({
                'skill_id': s['skill_id'], 'name': s['display_name'],
                'source_text': text, 'evidence': s['evidence'],
                'status': 'UNCOMPILED', 'executable_ir': None,
                'activation_type':None,'timing':[],'optional':None,'priority':None,
                'mechanism_candidates': [k for k, words in mechanisms.items() if any(w in text for w in words)],
                'candidate_note': 'Lexical discovery only; not executable conditions/effects.',
                'required_ir_fields': ['activation', 'triggers', 'conditions', 'costs', 'targets',
                    'effects', 'usage_limits', 'duration', 'branches', 'choice_windows'],
                'open_questions': s['open_questions'],
            })
            if rel.as_posix()=='极/武/极孙尚香.txt' and s['display_name']=='枭捷':
                skills[-1]['card_scope_model']={'verification_status':'USER_CONFIRMED_SCOPE_ONLY_20261007',
                    'cost_choice':{'count':1,'operation':'DISCARD','candidate_scopes':XIAOJIE_COST_SCOPES},
                    'excluded':['OTHER_PLAYER_HAND','SPECIAL_ZONE','PUBLIC_ZONES'],
                    'note':'Scope reviewed only; full skill remains UNCOMPILED.'}
        tid = rel.with_suffix('').as_posix()
        if series == '标':
            for s in skills:
                if s['name'] not in SPECS:
                    raise ValueError(f"Missing standard skill rule model: {s['name']}")
                if hashlib.sha256(s['source_text'].encode('utf8')).hexdigest()!=bindings[s['skill_id']]:
                    raise ValueError(f"Standard source changed; re-review IR: {s['skill_id']}")
                s['rule_model']=json.loads(json.dumps(SPECS[s['name']],ensure_ascii=False))
                s['rule_model']['source_sha256']=entry['source']['sha256']
                if s['name']=='仁德':
                    s['rule_model']['user_override']={'date':'2026-10-07','original':'第二张回复1点体力','confirmed':'每个出牌阶段累计给出第二张，任选杀、火杀、雷杀、桃、酒之一视为使用；须满足正常使用限制，不可选闪；只触发一次。'}
                executable=s['rule_model']['execution_status']=='READY' and s['name'] in PROGRAMS
                s['status']='EXECUTABLE' if executable else 'MODELED_BLOCKED'
                s['executable_ir']=PROGRAMS[s['name']] if executable else None
                if executable:
                    s.update(contract_for(s['executable_ir']))
                    s['rule_model']['activation_type']=s['activation_type']
                    s['rule_model']['timing']=s['timing']
                    s['rule_model']['triggers']=[entry['event'] for entry in s['timing']]
                s['open_questions']=s['rule_model']['open_questions']
                standard_skills.append({'template_id':tid,'skill_id':s['skill_id'],'name':s['name'],
                    'status':s['status'],'open_questions':s['open_questions']})
        model = {
            'schema_version': 'character-template/1.0', 'template_id': tid,
            'general_id': entry['general_id'], 'display_name': entry['display_name'],
            'package': series, 'category': sub, 'rules_profile': 'wechat_miniprogram.2v2.user_confirmed_20261005',
            'revision': 'user_text_20261005', 'execution_status': 'UNCOMPILED',
            'base_state': {'initial_hp': row['hp'], 'max_hp': row['max'],
                'initial_armor': row['armor'] if isinstance(row['armor'], int) else 0,
                'armor_rule_note': row['armor'], 'marks_source': row['marks'],
                'gender': ('female' if path.stem in ('大乔','黄月英','孙尚香','小乔','甄姬') else 'male') if series=='标' else None,
                'gender_evidence': 'user_confirmed_20261007' if series=='标' else None, 'faction': None},
            'hp_source': {'path': '_hp_data', 'record': row, 'evidence': 'user_supplied'},
            'source': entry['source'], 'skills': skills,
            'plugin_contract': 'Only event primitives and scoped modifiers; no policy scores or direct result mutation.',
            'strategy_reference': {'path': handbook_path.name, 'use': 'reference_only_not_rule'},
        }
        dest = rel.with_suffix('.source.json') if series=='标' else rel.with_suffix('.json')
        if series == '标':
            model['execution_status']='EXECUTABLE' if all(s['status']=='EXECUTABLE' for s in skills) else 'PARTIAL_RULE_MODEL'
        write(out / dest, model)
        characters.append({'template_id': tid, 'name': path.stem, 'path': dest.as_posix(),
            'skill_count': len(skills), 'execution_status': model['execution_status']})
        total_skills += len(skills)
    if len(characters) != 351 or total_skills != 701:
        raise ValueError(f'Unexpected counts {len(characters)}/{total_skills}')
    sources = {}
    for name in ('三国杀2v2_AI_规则与策略决策模块_开发文档.md', handbook_path.name, 'cards/golden_2v2.json'):
        sources[name] = hashlib.sha256((ROOT / name).read_bytes()).hexdigest()
    write(out / '角色索引.json', {'schema_version': 'character-index/1.0', 'sources': sources,
        'stats': {'characters': len(characters), 'skills': total_skills,
            'executable_characters':sum(g['execution_status']=='EXECUTABLE' for g in characters)},
        'characters': characters})
    write(out/'标'/'建模进度.json',{'characters':26,'skills':standard_skills,
        'executable_skills':sum(s['status']=='EXECUTABLE' for s in standard_skills),
        'executable_characters':sum(g['execution_status']=='EXECUTABLE' and g['template_id'].startswith('标/') for g in characters),
        'world_coverage':'RULE_SLICE_NOT_COMPLETE_MATCH',
        'clarifications':{'unspecified_own_card_scope':['HAND','EQUIPMENT'],
            'jianxiong_same_name_scope':'PHASE', 'rende_recover_vs_virtual_card':'virtual_basic_use_at_cumulative_second',
            'rende_allowed_names':['杀','火杀','雷杀','桃','酒'], 'rende_respects_card_quota':True,
            'zhiheng_minimum_discard':1,'standard_gender':'user_confirmed_five_female_21_male'}})
    catalog = json.loads((ROOT / 'cards/golden_2v2.json').read_text(encoding='utf8'))
    definitions=json.loads(json.dumps(catalog['cards'],ensure_ascii=False))
    for definition in definitions:
        name=definition['display_name']; category=definition['card_type']
        supported=name in CardRulesMixin.TRICKS or name in ('杀','火杀','雷杀','闪','桃','酒','无懈可击') or category in ('武器','防具','坐骑（-1）','坐骑（+1）')
        definition['execution_status']='EXECUTABLE_BASE_RULE' if supported else 'NOT_IMPLEMENTED'
        definition['execution_evidence']='world_model/core.py + world_model/card_rules.py; local regression, no client verification'
        definition['source_rule_verification_status']=definition['rule_verification_status']
        definition['optional_effect_choices']='explicit external choice; no automatic strategic decisions'
        if name in CARD_EFFECT_SCOPES:
            definition['effect_card_scope']={'owner':'TARGET','zones':list(CARD_EFFECT_SCOPES[name]),
                'excluded':['SPECIAL_ZONE','PUBLIC_ZONES'],'verification_status':'USER_CONFIRMED_20261007'}
    write(out / '世界' / '卡牌模型.json', {
        'schema_version': 'card-model/1.0', 'source': 'cards/golden_2v2.json',
        'definitions': definitions, 'instances': catalog['copies'],
        'attribute_contract': {'printed': ['name', 'suit', 'rank'],
            'effective': ['name', 'suit', 'rank', 'color', 'category'],
            'contexts': ['use', 'response', 'judgment', 'pindian'],
            'virtual': {'subcards': 'explicit list, may be empty', 'cost_cards': 'separate from subcards',
                'no_rank': None, 'no_suit': None, 'derivation': 'must be explicitly configured'}}})
    write(out / '世界' / '用户确认规则.json', {
        'schema_version': 'rule-clarifications/1.0',
        'clarifications_20261007': {
            'empty_hand_pindian': {'can_initiate': False, 'can_be_target': False},
            'virtual_rank': {'status': 'unknown_deferred_until_concrete_rule', 'do_not_guess': True},
            'property_modification_scope': 'specific skill text determines affected context; not globally limited to judgment/pindian',
            'elemental_chain': {'direct_recipient_first': True,
                'living_chained_source_second': True, 'remaining_direction': 'COUNTERCLOCKWISE',
                'screen_seat_direction_mapping': 'seats 1->2->3->4 are COUNTERCLOCKWISE', 'execution_status': 'EXECUTABLE_WITH_DYING_CONTINUATION'},
            'rescue': {'order': 'actual_click_arrival_order', 'wine_self_only': True,
                'active_skill_self_rescue_at_hp_zero': True,
                'examples': ['刘伶/酒颂: trick-to-wine', '极曹植/遨想: virtual wine'],
                'name_note': 'user confirmed 刘伶/酒颂',
                'skill_rescue_execution': 'pending_skill_IR'},
            'nullification': {'scope': 'single_target_effect', 'can_nullify_nullification': True,
                'effect_not_whole_group_card': True, 'order':'actual_click_arrival_order',
                'execution_status': 'EXECUTABLE_SHARED_RESPONSE_WINDOWS', 'closure':'all living players explicitly pass in current generation; no automatic timeout'},
            'fire_attack': {'discard_match':'same_suit','verification_status':'user_confirmed_20261007'},
            'death_cards': {'default_destination': 'DISCARD_PILE', 'skill_disposition_precedes_default': True,
                'skills_resolve_sequentially_using_remaining_cards': True,
                'skill_order_rule': 'starting with current-turn actor, then current seat order',
                'outside_turn_order': 'pending', 'same_owner_multiple_skills_order': 'pending'},
            'seat_swap': {'seat_positions_and_turn_order_change': True,
                'seat_turn_order': [1,2,3,4], 'player_identity_team_and_other_state_unchanged': True},
            'identity_replace': {'example': '鲍三娘许身 permits chosen other player to become 关索',
                'replace': ['general_name','skill_group'], 'preserve': ['current_hp','max_hp'],
                'primitive': 'replace_character_identity', 'full_skill_execution': 'pending'}},
        'pindian': {
            'verification_status': 'user_confirmed', 'confirmed_date': '2026-10-07',
            'source_selection': {'zone': 'HAND', 'count': 1, 'selector': 'SELF'},
            'target_selection': {'zone': 'HAND', 'count': 1, 'selector': 'SELF', 'allow_refuse': False},
            'target_submission_is_discard': False,
            'user_operation_wording': '被发起拼点者的牌一旦被选去拼点则视为使用打出而非弃牌',
            'source_operation': 'PINDIAN_SUBMIT', 'target_operation': 'play_card',
            'target_triggers_card_used': False, 'source_triggers_card_played': False,
            'cleanup_operation': 'CARD_MOVE_NOT_DISCARD',
            'empty_hand_can_initiate': False, 'empty_hand_can_be_target': False,
            'open_questions': ['Timing of submission triggers and intervening skill effects']},
        'virtual_conversion': {
            'verification_status': 'user_confirmed', 'confirmed_date': '2026-10-07',
            'is_virtual': True, 'suit': None, 'color_is_independent_of_suit': True,
            'same_material_color_retained': True, 'mixed_red_black_color': None,
            'examples': ['丈八蛇矛转化杀', '袁绍/界袁绍转化万箭齐发'],
            'weimu': 'Black trick cannot select a Weimu owner as target, including virtual tricks',
            'rank_status': 'pending', 'material_attribute_basis': 'pending',
            'note': 'Specific skill permission, material restrictions and exceptions still use source text.'},
        'zhangba_shemao': {
            'verification_status': 'user_confirmed', 'confirmed_date': '2026-10-07',
            'materials': {'zone': 'HAND', 'count': 2},
            'result': {'name': '杀', 'virtual': True, 'suit': None,
                'color_by_materials': {'black+black': 'black', 'red+red': 'red', 'black+red': None},
                'rank_status': 'pending'},
            'renwang_shield_black_slash_condition': {'black+black': True, 'red+red': False, 'black+red': False},
            'note': 'Only black-slash color condition; not a claim of full armor resolution or guaranteed damage.',
            'open_questions': ['virtual rank', 'printed/effective material color basis',
                'materials containing colorless cards']}})
    write(out / '世界' / '规则配置.json', {
        'profile_id': 'wechat_miniprogram.2v2.user_confirmed_20261005',
        'verification_status': 'user_confirmed', 'initial_teams': [[1, 4], [2, 3]],
        'initial_turn_order': [1, 2, 3, 4], 'initial_hands': [4, 4, 4, 5],
        'seat_direction_1_2_3_4': 'COUNTERCLOCKWISE',
        'first_normal_turn_draw_p1': 1, 'normal_draw': 2, 'death_ally_draw': 1,
        'victory': 'both_enemy_players_dead', 'escape': 'escaping_team_loses',
        'teammate_hand_visibility': True, 'client_version': None,
        'zones': ['HAND', 'EQUIPMENT', 'JUDGE', 'SPECIAL_ZONE', 'DRAW_PILE', 'DISCARD_PILE',
            'PROCESSING', 'TABLE', 'OUT_OF_GAME'],
        'personal_zone_families': 4, 'special_subzones': 'dynamic named piles',
        'equipment_slots': ['weapon', 'armor', 'offensive_mount', 'defensive_mount'],
        'optional_equipment_slots': ['treasure'],
        'terms': {**{term:list(zones) for term,zones in TERMS.items()},
            '牌':'requires explicit effect or cost scope; never infer one universal scope',
            '你的牌':'requires skill-specific scope, no automatic interpretation'},
        'default_own_unqualified_cost_zones':list(DEFAULT_OWN_COST_ZONES),
        'card_effect_scopes':{name:list(zones) for name,zones in CARD_EFFECT_SCOPES.items()},
        'distance': 'shorter path on living seat ring + directed modifiers; min 1 for others',
        'judge_order': 'last placed first; explicit pile order, not screen coordinates',
        'sources': sources})
    from world_model.runtime_compiler import compile_all
    write(out/'世界'/'时机注册表.json',{'schema_version':'world-timing/1.0','events':sorted(EVENTS),
        'windows':sorted(WINDOWS),'queries':sorted(QUERIES),'aliases':ALIASES,'activation_types':sorted(ACTIVATION_TYPES),
        'rule':'Unknown timing is rejected. Registry addition requires a corresponding world emission/window/query implementation.'})
    compile_all(out)
    print(json.dumps({'characters': len(characters), 'skills': total_skills,
        'cards': len(catalog['copies']), 'executable_characters':sum(g['execution_status']=='EXECUTABLE' for g in characters),
        'standard_executable_skills':sum(s['status']=='EXECUTABLE' for s in standard_skills)}, ensure_ascii=True))


if __name__ == '__main__':
    build()
