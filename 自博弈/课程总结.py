# -*- coding: utf-8 -*-
"""汇总分阶段课程结果：每阶段门禁、模型继承链、阶段 5 A/B，生成总结报告。

用法：
    python -X utf8 自博弈/课程总结.py
退出码 0 表示课程全部达标且 A/B 已出结果，1 表示还有缺口。
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
COURSE = ROOT / '输出报告' / '课程'
MODELS = ROOT / '模型'


def load(path):
    try:
        return json.loads(Path(path).read_text(encoding='utf-8'))
    except Exception:
        return None


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--ab-label', default='阶段5')
    ap.add_argument('--min-ab-games', type=int, default=60)
    args = ap.parse_args()

    rows = []
    missing = []
    for stage in range(1, 6):
        gate = load(COURSE / f'门禁_阶段{stage}.json')
        model = load(MODELS / f'课程_阶段{stage}' / 'manifest.json')
        if not gate:
            missing.append(f'阶段{stage} 没有门禁报告')
        elif not gate.get('passed'):
            missing.append(f'阶段{stage} 门禁未通过（{gate.get("games", 0)} 局）')
        if not model:
            missing.append(f'阶段{stage} 没有训练模型')
        rows.append({'stage': stage, 'gate': gate, 'model': model})

    ab = load(COURSE / f'AB_{args.ab_label}.json')
    if not ab:
        missing.append(f'没有 A/B 报告（AB_{args.ab_label}.json）')
    elif ab.get('decided', 0) < args.min_ab_games:
        missing.append(f'A/B 样本不足（{ab.get("decided", 0)} < {args.min_ab_games}）')

    lines = ['# 分阶段自博弈课程总结', '']
    lines += ['| 阶段 | 局数 | 完成率 | 胜率 1/4 队 | 错误 | 门禁 | 模型样本 | AUC | 继承 |',
              '|---|---|---|---|---|---|---|---|---|']
    for row in rows:
        gate = row['gate'] or {}
        model = row['model'] or {}
        checks = gate.get('checks') or {}
        finish = checks.get('finish', {}).get('value')
        win = checks.get('win_rate_team0', {}).get('value')
        final = model.get('final_val') or {}
        init = model.get('init') or ''
        inherit = Path(init).parent.name if init else '从零'
        lines.append('| %d | %s | %s | %s | %s | %s | %s | %s | %s |' % (
            row['stage'],
            gate.get('games', '-'),
            f'{finish:.1%}' if isinstance(finish, (int, float)) else '-',
            f'{win:.1%}' if isinstance(win, (int, float)) else '-',
            checks.get('errors', {}).get('value', '-'),
            '✅' if gate.get('passed') else '❌',
            model.get('train_samples', '-'),
            f'{final.get("auc", 0):.4f}' if final else '-',
            inherit))

    lines += ['', '## 阶段 5 A/B（价值网络一步前瞻 vs 启发式）', '']
    if ab:
        lines += [f'- 对局：{ab.get("decided", 0)} 局',
                  f'- B 胜率：**{ab.get("value_winrate", 0):.1%}**',
                  f'- 95% 置信区间：{ab.get("winrate_95ci", [0, 0])[0]:.1%} ~ {ab.get("winrate_95ci", [0, 0])[1]:.1%}']
    else:
        lines.append('- 尚未运行（用 `自博弈/课程AB.py --model-dir 模型/课程_阶段5`）')

    lines += ['', '## 结论', '']
    if missing:
        lines.append('**未完成**，缺口：')
        for item in missing:
            lines.append(f'- {item}')
    else:
        lines.append('**全部阶段门禁通过，阶段 5 模型与 A/B 报告齐全。**')

    report = COURSE / '课程总结.md'
    report.write_text('\n'.join(lines) + '\n', encoding='utf-8')
    print('报告：', report)
    print('缺口：', missing if missing else '无')
    return 0 if not missing else 1


if __name__ == '__main__':
    sys.exit(main())
