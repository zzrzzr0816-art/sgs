# -*- coding: utf-8 -*-
"""分阶段课程门禁：检查一个阶段的数据是否达标，决定能否进入下一阶段。

用法：
    python -X utf8 自博弈/课程门禁.py --stage 1
    python -X utf8 自博弈/课程门禁.py --stage 1 --min-games 100 --data-dir 输出报告/课程/阶段1
"""
from __future__ import annotations

import argparse
import json
import sys
from collections import Counter
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from 自博弈.课程 import stage_config, EQUIPMENT  # noqa: E402

OUT_ROOT = ROOT / '输出报告' / '课程'


def load_rows(data_dir):
    rows = []
    for path in sorted(Path(data_dir).glob('*.jsonl')):
        for line in path.read_text(encoding='utf-8', errors='ignore').split('\n'):
            line = line.strip()
            if not line:
                continue
            try:
                rows.append(json.loads(line))
            except Exception:
                continue
    return rows


def evaluate(stage, data_dir=None, min_games=300):
    config = stage_config(stage)
    gate = config['gate']
    data_dir = Path(data_dir or OUT_ROOT / f'阶段{stage}')
    rows = load_rows(data_dir)
    usable = [row for row in rows if row.get('stage') in (None, stage)]

    games = len(usable)
    ended = sum(1 for row in usable if row.get('ended'))
    errors = sum(1 for row in usable if row.get('error'))
    deck_bad = sum(1 for row in usable if row.get('deck_ok') is False)
    decided = [row for row in usable if row.get('winner_team') in (0, 1)]
    team0 = sum(1 for row in decided if row['winner_team'] == 0)
    win0 = team0 / len(decided) if decided else None
    finish = ended / games if games else 0.0

    card_totals = Counter()
    for row in usable:
        card_totals.update(row.get('card_counts') or {})
    per_game = {name: card_totals.get(name, 0) / games for name in card_totals} if games else {}
    required = config.get('required_per_game') or {}

    def per_game_count(name):
        if name == '__装备__':
            return sum(card_totals.get(item, 0) for item in EQUIPMENT) / games if games else 0.0
        if name == '__延时__':
            return sum(card_totals.get(item, 0) for item in ('乐不思蜀', '兵粮寸断', '闪电')) / games if games else 0.0
        return card_totals.get(name, 0) / games if games else 0.0

    missing = {}
    for name, threshold in required.items():
        value = per_game_count(name)
        if value < threshold:
            missing[name] = {'per_game': round(value, 4), 'required': threshold}

    checks = {
        'games': {'value': games, 'required': min_games, 'pass': games >= min_games},
        'finish': {'value': round(finish, 4), 'required': gate['finish'],
                   'pass': games > 0 and finish >= gate['finish']},
        'errors': {'value': errors, 'required': gate['errors'], 'pass': errors <= gate['errors']},
        'deck_mismatch': {'value': deck_bad, 'required': 0, 'pass': deck_bad == 0},
        'win_rate_team0': {
            'value': round(win0, 4) if win0 is not None else None,
            'range': [gate['win_min'], gate['win_max']],
            'pass': win0 is not None and gate['win_min'] <= win0 <= gate['win_max'],
        },
    }
    passed = all(item['pass'] for item in checks.values()) and not missing
    return {
        'stage': stage,
        'name': config['name'],
        'data_dir': str(data_dir),
        'games': games,
        'ended': ended,
        'decided': len(decided),
        'team0_wins': team0,
        'team1_wins': len(decided) - team0,
        'avg_steps': round(sum(row.get('steps') or 0 for row in usable) / games, 1) if games else 0,
        'avg_seconds': round(sum(row.get('seconds') or 0 for row in usable) / games, 2) if games else 0,
        'avg_decisions': round(sum(len(row.get('decisions') or []) for row in usable) / games, 1) if games else 0,
        'card_per_game_top': {k: round(v, 3) for k, v in sorted(per_game.items(), key=lambda kv: -kv[1])[:15]},
        'required_missing': missing,
        'checks': checks,
        'passed': passed,
    }


def write_report(result):
    OUT_ROOT.mkdir(parents=True, exist_ok=True)
    json_path = OUT_ROOT / f'门禁_阶段{result["stage"]}.json'
    json_path.write_text(json.dumps(result, ensure_ascii=False, indent=2), encoding='utf-8')
    lines = [
        f'# 课程门禁 · 阶段{result["stage"]} {result["name"]}',
        '',
        f'- 数据：{result["games"]} 局（完成 {result["ended"]}，已分胜负 {result["decided"]}）',
        f'- 完成率：{(result["ended"] / result["games"] * 100) if result["games"] else 0:.1f}%',
        f'- 胜方：1/4 队 {result["team0_wins"]} : {result["team1_wins"]} 2/3 队',
        f'- 平均步数/决策/单局秒：{result["avg_steps"]} / {result["avg_decisions"]} / {result["avg_seconds"]}',
        f'- 结论：**{"通过" if result["passed"] else "未通过"}**',
        '',
        '## 检查项',
        '',
    ]
    for name, item in result['checks'].items():
        lines.append(f'- {name}: {item["value"]}（要求 {item.get("required", item.get("range"))}）'
                     f' {"✅" if item["pass"] else "❌"}')
    if result['required_missing']:
        lines += ['', '## 未达到的牌使用率', '']
        for name, detail in result['required_missing'].items():
            lines.append(f'- {name}: {detail["per_game"]}/局（要求 ≥ {detail["required"]}）')
    lines += ['', '## 每局用牌 Top', '']
    for name, value in result['card_per_game_top'].items():
        lines.append(f'- {name}: {value}/局')
    md_path = OUT_ROOT / f'门禁_阶段{result["stage"]}.md'
    md_path.write_text('\n'.join(lines) + '\n', encoding='utf-8')
    return json_path, md_path


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--stage', type=int, required=True)
    ap.add_argument('--data-dir', type=str, default=None)
    ap.add_argument('--min-games', type=int, default=300)
    args = ap.parse_args()
    result = evaluate(args.stage, args.data_dir, args.min_games)
    json_path, md_path = write_report(result)
    print(json.dumps({k: result[k] for k in ('stage', 'games', 'passed', 'required_missing')},
                     ensure_ascii=False))
    print('报告：', md_path)
    return 0 if result['passed'] else 1


if __name__ == '__main__':
    sys.exit(main())
