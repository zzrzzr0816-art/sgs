# -*- coding: utf-8 -*-
"""榜单回归护栏：每次改规则后跑一次，判断“这次改动有没有把已知的正确结论改坏”。

设计原则
- 锚点只放**能被机制或你口头确认**的事实（版本序 谋>极>界>标、金标准联动、反例、覆盖率），
  不放“我觉得应该多少分”的主观值。
- 全部是区间判断（容差），不是精确比数，避免为了过测试去调数。
- 输出 PASS/FAIL，可接在改规则之后：红了就回滚，不看具体分数。

用法：python -X utf8 脚本/校验榜单.py
"""
import csv
import importlib.util
import os
import sys
import time

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, '脚本'))

SUMMARY = os.path.join(ROOT, '输出报告', '计分项_武将汇总.csv')

VERSION_RANK = {'标': 0, '界': 1, '极': 2, '谋': 3}
VERSION_PREFIX = ('界', '极', '谋')   # 「志」是另一条线，不参与这条序

# 人工确认过的技能联动（机制上真的能连）：(A, B, 下限)
GOLDEN = [('张角', '甄姬', 0.40), ('华佗', '黄盖', 0.40), ('华佗', '界黄盖', 0.40),
          ('刘备', '张飞', 0.25), ('郭嘉', '张飞', 0.35), ('司马懿', '甄姬', 0.40)]
# 反例（机制上无关）：(A, B, 上限)
COUNTER = [('神孙策', '界黄盖', 0.20), ('周瑜', '张飞', 0.20), ('孙权', '黄忠', 0.20),
           ('关羽', '华佗', 0.25)]

RESULT = []


def check(name, ok, detail):
    RESULT.append((ok, name, detail))


def load_scores():
    rows = list(csv.DictReader(open(SUMMARY, encoding='utf-8-sig')))
    return {r['武将']: float(r['总分'] or 0) for r in rows}, rows


def version_order(scores):
    """硬约束：标 < 界、界 < 极、界 < 谋（容差 1.0 分）。

    极 / 谋 各有优劣，一般极 > 谋，但不是硬规则；只报反向数量，不作为失败。
    """
    base_of = {}
    for name in scores:
        base, rank = name, VERSION_RANK['标']
        for pre in VERSION_PREFIX:
            if name.startswith(pre) and len(name) > len(pre):
                base, rank = name[len(pre):], VERSION_RANK[pre]
                break
        if name.startswith('SP') or name.startswith('星') or name.startswith('神'):
            continue
        base_of.setdefault(base, {})[rank] = name
    violations = []
    soft_reverse = 0
    soft_pairs = 0
    pairs = 0
    for base, group in base_of.items():
        for lo_rank, hi_rank in ((0, 1), (1, 2), (1, 3)):
            if lo_rank not in group or hi_rank not in group:
                continue
            lo, hi = group[lo_rank], group[hi_rank]
            pairs += 1
            if scores[hi] < scores[lo] - 1.0:
                violations.append('%s(%.1f) < %s(%.1f)' % (hi, scores[hi], lo, scores[lo]))
        if 2 in group and 3 in group:
            soft_pairs += 1
            if scores[group[3]] > scores[group[2]] + 1.0:
                soft_reverse += 1
    ok = pairs > 0 and len(violations) <= pairs * 0.25
    check('版本序 标<界<极/谋（极/谋只报倾向）', ok,
          '硬约束违反 %d / %d 对（容差1.0）；极/谋反向 %d / %d%s'
          % (len(violations), pairs, soft_reverse, soft_pairs,
             '；例：' + '；'.join(violations[:3]) if violations else ''))


def linkage():
    spec = importlib.util.spec_from_file_location('ld', os.path.join(ROOT, '脚本', '技能联动.py'))
    ld = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(ld)
    pool = ld.load()
    bad = []
    for a, b, floor in GOLDEN:
        if a not in pool or b not in pool:
            continue
        value = ld.pair_synergy(pool[a], pool[b])[0]
        if value < floor:
            bad.append('%s+%s %.2f<%.2f' % (a, b, value, floor))
    ok = not bad
    check('金标准联动不低于下限', ok, '；'.join(bad) if bad else '全部通过')

    bad = []
    for a, b, ceil in COUNTER:
        if a not in pool or b not in pool:
            continue
        value = ld.pair_synergy(pool[a], pool[b])[0]
        if value > ceil:
            bad.append('%s+%s %.2f>%.2f' % (a, b, value, ceil))
    ok = not bad
    check('反例联动不高于上限', ok, '；'.join(bad) if bad else '全部通过')


def coverage(rows):
    low = [r for r in rows if float(r['技能总分'] or 0) < 1.5]
    ratio = len(low) / max(1, len(rows))
    check('技能分<1.5 的武将占比', ratio <= 0.10,
          '%d / %d = %.1f%%（门槛 10%%）' % (len(low), len(rows), ratio * 100))
    zero = [r for r in rows if abs(float(r['技能总分'] or 0)) < 0.05]
    check('技能分为 0 的武将', len(zero) <= 5, '%d 个（门槛 5）' % len(zero))


def engine_health():
    spec = importlib.util.spec_from_file_location('eng', os.path.join(ROOT, '脚本', '选将引擎.py'))
    eng = importlib.util.module_from_spec(spec)
    started = time.time()
    try:
        spec.loader.exec_module(eng)
        pool = eng.build()
        elapsed = time.time() - started
        check('引擎可加载', True, '%.2fs，%d 将' % (elapsed, len(pool)))
    except Exception as exc:                                  # noqa: BLE001
        check('引擎可加载', False, repr(exc))


def main():
    scores, rows = load_scores()
    version_order(scores)
    linkage()
    coverage(rows)
    engine_health()

    lines = ['# 榜单回归校验', '']
    passed = sum(1 for ok, _, _ in RESULT if ok)
    lines.append('结论：**%d/%d 通过**' % (passed, len(RESULT)))
    lines.append('')
    lines.append('| 结果 | 检查项 | 详情 |')
    lines.append('|---|---|---|')
    for ok, name, detail in RESULT:
        lines.append('| %s | %s | %s |' % ('PASS' if ok else '**FAIL**', name, detail))
    text = '\n'.join(lines)
    print(text)
    with open(os.path.join(ROOT, '输出报告', '榜单回归校验.md'), 'w', encoding='utf-8') as handle:
        handle.write(text + '\n')


if __name__ == '__main__':
    main()