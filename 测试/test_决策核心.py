# -*- coding: utf-8 -*-
"""决策核心（重建版选将评分）的冒烟测试。"""
from 决策核心 import general_names, general_profile, total_score
from 决策核心.选将 import evaluate_box

SAMPLE = ['界黄盖', '华佗', '界张角', '界甄姬', '神吕布', '极貂蝉',
          '志张角', '谋诸葛亮', '极刘备', '神孙策']


def test_all_generals_have_skill_profiles():
    names = general_names()
    assert len(names) >= 351
    for name in names:
        profile = general_profile(name)
        assert profile is not None
        assert profile['skills'], name
        assert set(profile['components']) == {
            'offense', 'control', 'support', 'resource',
            'survive', 'tempo', 'cost', 'bonus'}
        for skill in profile['skills']:
            assert skill['source'] in ('IR', 'TEXT', 'IR+TEXT', 'TEXT+MODES')


def test_option_branches_are_counted():
    """志张角【众信】的「伤害+1」在 options 里，不能被丢掉。"""
    profile = general_profile('志张角')
    skill = next(item for item in profile['skills'] if item['name'] == '众信')
    assert skill['options'], '众信 应有 option 分支'
    assert skill['components']['offense'] > 0
    assert skill['chosen_option'] is not None


def test_key_cards_are_extracted_per_skill():
    zhangfei = general_profile('张飞')
    cards = {card['card'] for card in zhangfei['key_cards']}
    assert '杀' in cards
    huatuo = general_profile('华佗')
    assert '桃' in {card['card'] for card in huatuo['key_cards']}


def test_draft_is_strength_first():
    result = evaluate_box(SAMPLE)
    scores = {row['general']: row['score'] for row in result['generals']}
    best = max(
        ((a, b) for i, a in enumerate(SAMPLE) for b in SAMPLE[i + 1:]),
        key=lambda pair: scores[pair[0]] + scores[pair[1]])
    chosen = result['best']
    assert {chosen['a'], chosen['b']} == set(best), (chosen, best)
    assert chosen['decided_by'] == 'strength'


def test_missing_ir_is_flagged_not_crashing():
    result = evaluate_box(SAMPLE + ['极马云騄'])
    assert '极马云騄' in result['missing']
    assert result['best'] is not None


def test_total_score_uses_interference_multiplier():
    components = {'offense': 2.0, 'control': 1.0, 'support': 1.0}
    # v3: (2×1.0 + 1×0.55) × (1 + 0.20×1) = 3.06
    assert abs(total_score(components) - 3.06) < 1e-9
