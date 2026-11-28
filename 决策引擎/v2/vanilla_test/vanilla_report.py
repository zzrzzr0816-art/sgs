"""A 组：素将实验统计报告（阶段一/阶段二/基础行为）。

用法：
  python -X utf8 -m 决策引擎.v2.vanilla_test.vanilla_report 临时文件/vanilla_stage1.json
"""
from __future__ import annotations

import json
import math
import sys
from pathlib import Path


def wilson(wins: int, total: int):
    if not total:
        return (None, None)
    z = 1.96
    p = wins / total
    denominator = 1 + z * z / total
    center = (p + z * z / (2 * total)) / denominator
    half = z * math.sqrt(p * (1 - p) / total
                         + z * z / (4 * total * total)) / denominator
    return (max(0.0, center - half), min(1.0, center + half))


def summarize(path: Path) -> dict:
    from 决策引擎.v2.verification.matchups import _behavior_summary

    data = json.loads(Path(path).read_text(encoding='utf-8'))
    rows = data['games']
    total = len(rows)
    terminal = sum(1 for row in rows if row.get('terminal'))
    draws = sum(1 for row in rows
                if row.get('terminal') and row.get('winnerTeam') is None)
    wins = sum(1 for row in rows if row.get('v2Win') is True)
    losses = sum(1 for row in rows if row.get('v2Win') is False)
    decided = wins + losses
    errors = [row for row in rows if row.get('errors')]
    illegal = sum(row.get('illegalActions') or 0 for row in rows)
    rule_errors = sum(row.get('ruleErrors') or 0 for row in rows)
    skill_decisions = sum(row.get('skillDecisions') or 0 for row in rows)
    behavior = _behavior_summary([row['behavior'] for row in rows
                                  if row.get('behavior')])
    rows_with_behavior = [row for row in rows if row.get('behavior')]
    rounds = [row['behavior']['rounds'] for row in rows_with_behavior]
    low, high = wilson(wins, decided)
    return {
        'mode': data.get('mode'),
        'games': total,
        'terminal': terminal,
        'terminalRate': round(terminal / total, 4) if total else None,
        'draws': draws,
        'unfinished': total - terminal,
        'errors': len(errors),
        'errorDetail': [row['errors'][0] for row in errors[:3]],
        'illegalActions': illegal,
        'ruleErrors': rule_errors,
        'skillDecisions': skill_decisions,
        'wins': wins,
        'losses': losses,
        'decided': decided,
        'rate': round(wins / decided, 4) if decided else None,
        'wilson': [None if low is None else round(low, 4),
                   None if high is None else round(high, 4)],
        'avgRounds': round(sum(rounds) / len(rounds), 2) if rounds else None,
        'maxRounds': max(rounds) if rounds else None,
        'behavior': behavior,
        'vanilla': _vanilla_signals(rows_with_behavior),
    }


def _vanilla_signals(rows: list[dict]) -> dict:
    """阶段三的五项基础战略指标（按回合口径，双方合并统计）。"""
    turns = [turn for row in rows for turn in row['behavior']['turns']]
    wine_turns = [turn for turn in turns if turn['wine']]
    wine_slash = [turn for turn in wine_turns if turn['slashes']]
    low_hp = [turn for turn in turns if 0 < turn['hpStart'] <= 2]
    low_hp_peach = [turn for turn in low_hp if turn['peach']]
    healthy = [turn for turn in turns if turn['hpStart'] > 2]
    healthy_peach = [turn for turn in healthy if turn['peach']]
    opportunity = [turn for turn in turns if turn['attackOpportunity']]
    executed = [turn for turn in opportunity if turn['attacked']]
    kill_turns = [turn for turn in turns if turn['killOpportunity']]
    return {
        'wineTurns': len(wine_turns),
        'wineSlashTurns': len(wine_slash),
        'wineConversion': (round(len(wine_slash) / len(wine_turns), 4)
                           if wine_turns else None),
        'lowHpTurns': len(low_hp),
        'lowHpPeachTurns': len(low_hp_peach),
        'healthyTurns': len(healthy),
        'healthyPeachTurns': len(healthy_peach),
        'lowHpPeachRate': (round(len(low_hp_peach) / len(low_hp), 4)
                           if low_hp else None),
        'healthyPeachRate': (round(len(healthy_peach) / len(healthy), 4)
                             if healthy else None),
        'killOpportunityTurns': len(kill_turns),
        'kills': sum(turn['kills'] for turn in turns),
        'focusSwitches': sum(row['behavior']['summary'][side]['focusSwitches']
                             for row in rows for side in ('V2', 'OLD')
                             if side in row['behavior']['summary']),
        'turns': len(turns),
    }


def main() -> None:
    for argument in sys.argv[1:]:
        result = summarize(Path(argument))
        print(f"=== {Path(argument).name} ===")
        print(json.dumps({key: value for key, value in result.items()
                          if key not in ('behavior',)}, ensure_ascii=False,
                         indent=2))
        for side, values in result['behavior'].items():
            print(side, json.dumps({key: values[key] for key in (
                'turns', 'attacks', 'slashes', 'hits', 'damage', 'dodge',
                'peach', 'wine', 'skills', 'drawn', 'discarded', 'netHand',
                'aur', 'aurBroad', 'hce', 'hitRate')}, ensure_ascii=False))


if __name__ == '__main__':
    main()
