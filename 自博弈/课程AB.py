# -*- coding: utf-8 -*-
"""课程阶段 A/B：价值网络一步前瞻 vs play_policy，分片并行跑，汇总胜率与置信区间。

用法：
    python -X utf8 自博弈/课程AB.py --model-dir 模型/课程_阶段5 --games 80 --shards 4
"""
from __future__ import annotations

import argparse
import json
import math
import subprocess
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
COURSE = ROOT / '输出报告' / '课程'
PY = sys.executable


def wilson(p, n, z=1.96):
    if n == 0:
        return (0.0, 0.0)
    denom = 1 + z * z / n
    centre = (p + z * z / (2 * n)) / denom
    half = z * math.sqrt(max(0.0, p * (1 - p) / n + z * z / (4 * n * n))) / denom
    return max(0.0, centre - half), min(1.0, centre + half)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--model-dir', required=True)
    ap.add_argument('--games', type=int, default=80)
    ap.add_argument('--shards', type=int, default=4)
    ap.add_argument('--seed0', type=int, default=990001)
    ap.add_argument('--label', default='')
    args = ap.parse_args()

    model_dir = Path(args.model_dir)
    if not (model_dir / 'value.pt').exists():
        raise SystemExit(f'找不到模型：{model_dir}')
    label = args.label or model_dir.name.replace('课程_', '')
    COURSE.mkdir(parents=True, exist_ok=True)

    per_shard = max(1, args.games // args.shards)
    processes = []
    outs = []
    for shard in range(args.shards):
        out = COURSE / f'AB_{label}_shard{shard}.jsonl'
        outs.append(out)
        cmd = [PY, '-X', 'utf8', str(ROOT / '自博弈' / '对抗_价值网络.py'),
               '--games', str(per_shard),
               '--seed0', str(args.seed0 + shard * 100000),
               '--model-dir', str(model_dir), '--out', str(out)]
        processes.append(subprocess.Popen(cmd, cwd=ROOT))
    for process in processes:
        process.wait()

    rows = []
    for out in outs:
        if not out.exists():
            continue
        for line in out.read_text(encoding='utf-8', errors='ignore').split('\n'):
            line = line.strip()
            if not line:
                continue
            try:
                rows.append(json.loads(line))
            except Exception:
                continue
    decided = [row for row in rows if row.get('winner_team') in (0, 1)]
    wins = sum(1 for row in decided if row.get('value_won'))
    losses = sum(1 for row in decided if row.get('fast_won'))
    total = len(decided)
    rate = wins / total if total else 0.0
    lo, hi = wilson(rate, total)
    summary = {
        'label': label,
        'model_dir': str(model_dir),
        'games': len(rows),
        'decided': total,
        'value_wins': wins,
        'fast_wins': losses,
        'value_winrate': round(rate, 4),
        'winrate_95ci': [round(lo, 4), round(hi, 4)],
        'unfinished': len(rows) - total,
        'errors': sum(1 for row in rows if row.get('error')),
        'avg_seconds': round(sum(row.get('seconds') or 0 for row in rows) / max(1, len(rows)), 1),
        'created': time.strftime('%Y-%m-%d %H:%M:%S'),
    }
    json_path = COURSE / f'AB_{label}.json'
    json_path.write_text(json.dumps({**summary, 'rows': rows}, ensure_ascii=False, indent=2), encoding='utf-8')

    lines = [
        f'# 课程 A/B · {label}',
        '',
        f'- 模型：`{model_dir}`',
        f'- A = play_policy（启发式，全阶段）',
        f'- B = 价值网络一步前瞻（PLAY 阶段），其余同 A',
        f'- 随机分配 A/B 到 1/4 或 2/3 队，交换座位偏差',
        f'- 对局：{total} 局（未完成 {summary["unfinished"]}，错误 {summary["errors"]}）',
        f'- B 胜率：**{rate:.1%}**（{wins} 胜 / {losses} 负）',
        f'- 95% 置信区间：{lo:.1%} ~ {hi:.1%}',
        '',
        '## 判定',
        '',
    ]
    if total < 60:
        lines.append('- 样本不足 60 局，只能看趋势，不能下结论。')
    elif lo > 0.5:
        lines.append('- 置信区间下界 > 50%，可以认为价值网络一步前瞻优于启发式。')
    elif hi < 0.5:
        lines.append('- 置信区间上界 < 50%，价值网络一步前瞻明显弱于启发式，需要改特征/搜索深度。')
    else:
        lines.append('- 置信区间跨过 50%，当前证据不足以判定强弱。')
    md_path = COURSE / f'AB_{label}.md'
    md_path.write_text('\n'.join(lines) + '\n', encoding='utf-8')
    print(json.dumps(summary, ensure_ascii=False))
    print('报告：', md_path)
    return 0


if __name__ == '__main__':
    sys.exit(main())
