"""全量技能清单 + 提示模板覆盖（task-26）。

覆盖三条链路：
1. 静态数据导出（文档资料/技能清单.json）可加载、有中文名比例达标；
2. 全量名称注入后，通用句式（是否发动X/你可以发动X/将X当Y）能判出技能名；
3. i18n 里的 #skill-ask 提示句能被解析回对应技能；不认识的提示不猜。
"""
import json
import os
import random
import sys

import pytest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

from 屏幕桥接 import skill_prompts  # noqa: E402

CATALOG_PATH = os.path.join(ROOT, '文档资料', '技能清单.json')
STATS_PATH = os.path.join(ROOT, '文档资料', '技能清单_统计.json')


@pytest.fixture(scope='module')
def catalog():
    if not os.path.isfile(CATALOG_PATH):
        pytest.skip('技能清单未导出（先运行 脚本/export_skill_catalog.py）')
    data = json.load(open(CATALOG_PATH, encoding='utf-8'))
    return data['skills']


@pytest.fixture(scope='module')
def stats():
    if not os.path.isfile(STATS_PATH):
        pytest.skip('技能清单统计未导出')
    return json.load(open(STATS_PATH, encoding='utf-8'))


def _names(catalog):
    return [row['name_zh'] for row in catalog
            if row.get('name_zh') and len(row['name_zh']) >= 2]


def test_catalog_is_exported_with_enough_skills(catalog):
    assert len(catalog) >= 4000
    assert all(row.get('id') for row in catalog)
    names = _names(catalog)
    assert len(names) >= 3500
    assert len(set(names)) >= 2800
    types = {row['type'] for row in catalog}
    for expected in ('ACTIVE', 'TRIGGER', 'TRANSFORM', 'LOCKED', 'UNKNOWN'):
        assert expected in types, expected


def test_catalog_stats_show_high_name_and_sentence_coverage(stats):
    assert stats['name_hit_rate'] >= 0.95
    assert stats['ask_hit_rate'] >= 0.95
    assert stats['generic_hit_rate'] >= 0.95
    assert stats['failed_file_count'] == 0


def test_generic_name_injection_covers_most_skill_names(catalog):
    names = _names(catalog)
    sample = names[::max(1, len(names) // 300)][:300]
    hits = 0
    for name in sample:
        row = skill_prompts.parse_prompt('是否发动%s' % name,
                                         buttons=('确定', '取消'),
                                         skill_names=[name])
        if row.get('skill') == name:
            hits += 1
    assert hits / len(sample) >= 0.97, (hits, len(sample))


def test_generic_templates_by_type(catalog):
    buckets = {}
    for row in catalog:
        if row.get('name_zh') and len(row['name_zh']) >= 2:
            buckets.setdefault(row['type'], []).append(row['name_zh'])
    for skill_type, expected in (('ACTIVE', 0.95), ('TRIGGER', 0.95),
                                 ('TRANSFORM', 0.95), ('LOCKED', 0.95)):
        names = buckets.get(skill_type) or []
        if not names:
            continue
        sample = names[::max(1, len(names) // 120)][:120]
        templates = skill_prompts.GENERIC_TEMPLATES.get(skill_type,
                                                        ('是否发动{name}',))
        hits = 0
        for name in sample:
            for template in templates:
                row = skill_prompts.parse_prompt(template.format(name=name),
                                                 buttons=('确定', '取消'),
                                                 skill_names=[name])
                if row.get('skill') == name:
                    hits += 1
                    break
        rate = hits / len(sample)
        assert rate >= expected, (skill_type, hits, len(sample))


def test_i18n_ask_prompts_parse_back_to_their_skill(catalog):
    samples = []
    for row in catalog:
        name = row.get('name_zh') or ''
        if len(name) < 2:
            continue
        for prompt in row.get('prompts') or ():
            if name in (prompt or ''):
                samples.append((name, prompt))
                break
    rng = random.Random(26)
    rng.shuffle(samples)
    samples = samples[:200]
    hits = 0
    for name, prompt in samples:
        row = skill_prompts.parse_prompt(prompt, buttons=('确定', '取消'),
                                         skill_names=[name])
        if row.get('skill') == name:
            hits += 1
    assert hits / max(1, len(samples)) >= 0.95


def test_single_char_skill_names_only_when_known_context():
    for name in ('抚', '酒', '义'):
        row = skill_prompts.parse_prompt('你可发动%s，令目标回复1点体力' % name,
                                         buttons=('确定', '取消'),
                                         skill_names=[name])
        assert row.get('skill') == name and row['status'] == 'CONFIRMED'
    # 没有上下文技能名时，单字不会乱撞出技能
    row = skill_prompts.parse_prompt('请弃牌1张', buttons=('确定', '取消'))
    assert row['kind'] == 'CARD_PROMPT'


def test_curated_skills_keep_conversion_cost_target_fields():
    guose = skill_prompts.parse_prompt('你可以发动国色，将方块牌当乐不思蜀',
                                        buttons=('确定', '取消'))
    assert guose['skill'] == '国色' and guose['status'] == 'CONFIRMED'
    assert guose['conversion'] == {'from': '方块牌', 'to': '乐不思蜀'}
    liuli = skill_prompts.parse_prompt('是否发动流离，弃一张牌，将此杀转移给灬',
                                        buttons=('确定', '取消'))
    assert liuli['skill'] == '流离'
    assert liuli['cost_type'] == 'CARD' and liuli['target'] == 'TRANSFER'
    leiji = skill_prompts.parse_prompt('是否发动雷击，选择武将判定他可能受到2点伤害',
                                        buttons=('确定', '取消'))
    assert leiji['skill'] == '雷击' and leiji['timing'] == 'ASK'


def test_unknown_and_non_skill_prompts_never_invent_a_skill():
    garbage = skill_prompts.parse_prompt('身份亍也王占初髟', buttons=('确定',))
    assert garbage['kind'] == 'UNKNOWN' and garbage['skill'] is None
    card_prompt = skill_prompts.parse_prompt('点击确定弃牌', buttons=('确定', '取消'))
    assert card_prompt['kind'] == 'CARD_PROMPT' and card_prompt['skill'] is None


def test_catalog_names_are_loaded_into_parser():
    names = skill_prompts.catalog_names()
    assert len(names) >= 2800
    assert '国色' in names and '流离' in names
    entry = skill_prompts.catalog_skill('流离')
    assert entry and entry.get('type') in ('TRIGGER', 'ACTIVE', 'TRANSFORM',
                                           'LOCKED', 'UNKNOWN')

# ---- task-27：描述式提示 / 技能名横幅 / 变体 -------------------------

QIMOU_DESC = ('限定技，出牌阶段，你可以失去任意点体力，然后直到回合结束，'
              '你计算与其他角色的距离-X，且你可以多使用X张【杀】（X为你失去的体力值）。')
KUANGGU_DESC = ('锁定技，当你对距离1以内的一名角色造成1点伤害后，'
                '你回复1点体力并摸1张牌。')
QIMOU_PROMPT = ('牌阶段，你可以失去任意点体力，然后直到：．与其他角色的距离一又，'
                '且你可以多侠用又张')


def test_description_prompt_matches_qimou_not_kuanggu():
    matched = skill_prompts.match_description_prompt(
        QIMOU_PROMPT,
        [{'name': '奇谋', 'source_text': QIMOU_DESC, 'actor': 'SELF'},
         {'name': '狂骨', 'source_text': KUANGGU_DESC, 'actor': 'SELF'}])
    assert matched and matched['skill'] == '奇谋'
    assert matched['actor'] == 'SELF'
    assert matched['jaccard'] >= 0.3
    assert matched['signature'] == 'LOSE_HP_DISTANCE_SLASH'
    assert matched['fields']['cost_type'] == 'HP'


def test_description_prompt_view_as_and_transfer_signatures():
    guose = ('你可以发动国色，将方块牌当乐不思蜀'
             if False else '出牌阶段，你可以将一张方块牌当【乐不思蜀】使用')
    matched = skill_prompts.match_description_prompt(
        guose, [{'name': '国色', 'source_text':
                 '出牌阶段限一次，你可以将一张方块牌当【乐不思蜀】使用。',
                 'actor': 'SELF'}])
    assert matched and matched['skill'] == '国色'
    assert matched['signature'] == 'VIEW_AS'
    liuli = skill_prompts.match_description_prompt(
        '当你成为杀的目标时，你可以弃置一张牌，将杀的目标转移给一名其他角色',
        [{'name': '流离', 'source_text':
          '当你成为【杀】的目标时，你可以弃置一张牌并将此【杀】转移给其他角色。',
          'actor': 'SELF'}])
    assert liuli and liuli['skill'] == '流离'
    assert liuli['signature'] in ('TRANSFER', 'LOSE_HP')


def test_skill_banner_parses_concatenated_and_noisy_names():
    banner = skill_prompts.parse_skill_banner('狂骨奇谋')
    assert set(banner['skills']) >= {'狂骨', '奇谋'}
    noisy = skill_prompts.parse_skill_banner('狂目奇谋',
                                             fuzzy_names=['狂骨', '奇谋'])
    assert '奇谋' in noisy['skills']
    assert '狂骨' in noisy['fuzzy']
    garbage = skill_prompts.parse_skill_banner('礼盒招募')
    assert not garbage['skills'] and not garbage['fuzzy']


def test_identify_variant_standard_weiyan_to_boundary_weiyan():
    variant = skill_prompts.identify_variant(
        '神话/风/魏延', '魏延', ['狂骨', '奇谋'])
    assert variant is not None
    assert variant['template_id'] == '界限/风界/界魏延'
    assert variant['name'] == '界魏延'
    skills = {item['name']: item for item in variant['skills']}
    assert set(skills) == {'狂骨', '奇谋'}
    assert skills['狂骨']['passive'] is True
    assert skills['奇谋']['passive'] is False
    # 只有狂骨（标准版）时不算换版
    assert skill_prompts.identify_variant('神话/风/魏延', '魏延', ['狂骨']) is None
    assert skill_prompts.identify_variant('', '', ['狂骨', '奇谋']) is None


def test_passive_skill_detection():
    assert skill_prompts.is_passive_skill(
        '狂骨', 'TRIGGERED_MANDATORY', 'LOCKED') is True
    assert skill_prompts.is_passive_skill('奇谋', 'LIMITED', 'LIMITED') is False

