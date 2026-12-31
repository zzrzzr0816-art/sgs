# -*- coding: utf-8 -*-
import json

from 决策核心 import VERSION, evaluate_box, health_check, recommend


def test_recommend_has_version_and_top():
    result = recommend('极貂蝉 志徐氏 刘禅 刘焉', top=3)
    assert result['version'] == VERSION
    assert result['top'][0] == result['best']
    assert len(result['top']) <= 3


def test_health_check_passes():
    result = health_check()
    assert result['ok'] is True
    assert result['generals'] == 351
    assert result['zero_scores'] == []


def test_annotations_are_cleaned():
    result = evaluate_box('T1极貂蝉 4号位志徐氏 极貂蝉（1号位）')
    assert {row['general'] for row in result['generals']} == {'极貂蝉', '志徐氏'}
    assert result['duplicates'] == ['极貂蝉']


def test_string_input_and_aliases():
    result = evaluate_box('苏菲 极貂婵 志徐氏 刘禅')
    names = {row['general'] for row in result['generals']}
    assert names == {'苏飞', '极貂蝉', '志徐氏', '刘禅'}
    assert result['missing'] == []
    assert result['best'] is not None


def test_duplicates_are_removed():
    result = evaluate_box('苏飞 苏飞 极貂蝉 极貂蝉')
    assert result['duplicates'] == ['苏飞', '极貂蝉']
    assert len(result['generals']) == 2


def test_missing_ir_has_suggestions():
    result = evaluate_box('极貂蝉 谋小乔')
    assert result['missing'] == ['谋小乔']
    assert result['missing_detail'][0]['suggestions']
    assert result['best'] is None
    assert '至少需要 2' in result['error']


def test_too_few_generals():
    result = evaluate_box('极貂蝉')
    assert result['best'] is None
    assert '至少需要 2' in result['error']


def test_weak_box_picks_extra_turn_combo():
    result = evaluate_box('刘禅 苏飞 凌统 刘焉 刘琦 刘表 华佗 界黄盖 界张角 界张辽')
    best = result['best']
    assert {best['a'], best['b']} == {'刘禅', '刘焉'}
    assert best['combo_bonus'] >= 2.0


def test_known_combo_pair_wins():
    result = evaluate_box(
        '极貂蝉 志徐氏 极孙尚香 志孙权 谋诸葛亮 神吕布 极刘备 华佗 界黄盖 界张角')
    best = result['best']
    assert {best['a'], best['b']} == {'极貂蝉', '志徐氏'}
    assert best['combo_bonus'] >= 6.0


def test_seats_are_one_of_standard_assignments():
    result = evaluate_box('极貂蝉 志徐氏 极孙尚香 志孙权 谋诸葛亮 神吕布')
    seats = tuple(result['best']['seats'])
    assert seats in {(1, 4), (4, 1), (2, 3), (3, 2)}


def test_result_is_json_serializable():
    result = evaluate_box('极貂蝉 志徐氏 刘禅 刘焉')
    json.dumps(result, ensure_ascii=False)
