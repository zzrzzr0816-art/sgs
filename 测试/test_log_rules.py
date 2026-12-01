"""规则引擎与真实日志的差分校验测试（Phase 2）。"""
from pathlib import Path

import json

from sgs_rules.log_rules import (check_samples, check_session_dir_full,
                                 parse_observation_samples, parse_rule_samples,
                                 split_card)

ROOT = Path(__file__).resolve().parents[1]


def test_split_card_symbols():
    assert split_card('杀♠10') == ('杀', 'spade', 10)
    assert split_card('火杀♥A') == ('火杀', 'heart', 1)
    assert split_card('桃') == ('桃', None, None)
    assert split_card('闪♦K') == ('闪', 'diamond', 13)


SAMPLE_LOG = '''
[第1轮·出牌阶段] 3号位·许褚 使用【杀♠10】（目标待确认）
[第1轮·出牌阶段] 1号位·魏延 受到1点伤害（来自 3号位·许褚 的【杀♠10】）（普通）
[第1轮·出牌阶段] 2号位·关羽 使用【桃♥6】
[第1轮·出牌阶段] 2号位·关羽 回复1点体力
[第2轮·出牌阶段] 1号位·魏延 使用【火杀♦3】
[第2轮·出牌阶段] 2号位·许褚 受到1点伤害（来自 1号位·魏延 的【火杀♦3】）（火）
'''


def test_parse_and_check_samples():
    samples = parse_rule_samples(SAMPLE_LOG)
    assert [s.kind for s in samples] == ['damage', 'heal', 'damage']
    assert samples[0].card == '杀' and samples[0].amount == 1
    assert samples[1].card == '桃' and samples[1].amount == 1
    assert samples[2].card == '火杀' and samples[2].amount == 1
    report = check_samples(samples)
    assert report.samples == 3
    assert report.matched == 3
    assert report.mismatched == 0


def test_mismatch_is_reported():
    from sgs_rules.log_rules import RuleSample
    report = check_samples([RuleSample(kind='damage', card='杀', amount=0)])
    assert report.mismatched == 1
    assert report.errors


def test_unsupported_card_not_counted():
    from sgs_rules.log_rules import RuleSample
    report = check_samples([RuleSample(kind='damage', card='???', amount=1)])
    assert report.matched == 0
    assert report.mismatched == 0
    assert report.by_kind['damage'].get('unsupported') == 1


def test_real_session_logs_match_engine_rules():
    base = ROOT / '对局记录'
    if not base.exists():
        import pytest
        pytest.skip('没有对局记录')
    sessions = sorted([p for p in base.iterdir() if p.is_dir()],
                      key=lambda p: p.stat().st_mtime, reverse=True)[:3]
    supported = matched = 0
    for session in sessions:
        report = check_session_dir_full(session)
        for stats in report.by_kind.values():
            supported += stats['total'] - stats.get('unsupported', 0)
        matched += report.matched
    if supported == 0:
        import pytest
        pytest.skip('没有可解析的规则样本')
    # 引擎已建模板的牌：真实日志里的伤害/回复必须与规则一致（≥90%）
    assert matched / max(1, supported) >= 0.9, f'{matched}/{supported}'


def test_observation_hp_drop_yields_damage_sample(tmp_path):
    obs = tmp_path / "observations.jsonl"
    frames = [
        {"stage": "PLAY", "own_seat": 1, "observed_at": "2026-12-01T10:00:00+00:00",
         "board": {"SELF": {"hp": 4}, "TOP": {"hp": 4}}},
        {"stage": "PLAY", "own_seat": 1, "observed_at": "2026-12-01T10:00:01+00:00",
         "board": {"SELF": {"hp": 4}, "TOP": {"hp": 3}}},
    ]
    obs.write_text("\n".join(json.dumps(row) for row in frames), encoding="utf-8")
    log = ("10:00:00 [第1轮] 1号位·许褚 使用【杀♠10】\n")
    samples = parse_observation_samples(obs, log)
    assert samples, "应当从血量下降推导出伤害样本"
    assert samples[0].kind == "damage" and samples[0].amount == 1
    report = check_samples(samples)
    assert report.matched == report.samples
