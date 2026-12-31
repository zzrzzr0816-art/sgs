# -*- coding: utf-8 -*-
"""校正体力上限：用运行时模型（历史交付/…/模型/**/*.json 的 base_state.max_hp）
对齐 输出报告/技能IR_353.json 的 hp，结果写进 规则资产/血量修正.json（数据修正，不改代码）。

用法：
  python -X utf8 脚本/校正体力.py            # 只报告差异
  python -X utf8 脚本/校正体力.py --write    # 写入 规则资产/血量修正.json
"""
from __future__ import annotations

import glob
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
REPORT = ROOT / '输出报告'
MODEL_BASE = ROOT / '历史交付' / '三国杀算法迭代交接_20261029' / '模型'
HP_FILE = ROOT / '规则资产' / '血量修正.json'


def load_ir():
    return json.loads((REPORT / '技能IR_353.json').read_text(encoding='utf-8'))


def load_models():
    """name -> (max_hp, template_id)，只认带 base_state 的运行时模型。"""
    out = {}
    for p in glob.glob(str(MODEL_BASE / '**' / '*.json'), recursive=True):
        if p.endswith('.source.json') or '规则IR' in p:
            continue
        try:
            d = json.loads(Path(p).read_text(encoding='utf-8'))
        except Exception:
            continue
        if not isinstance(d, dict) or 'base_state' not in d:
            continue
        tid = d.get('template_id') or ''
        name = tid.split('/')[-1]
        hp = (d['base_state'] or {}).get('max_hp')
        if name and hp:
            out[name] = (int(hp), tid)
    return out


def main():
    write = '--write' in sys.argv
    ir = {g['name']: g for g in load_ir()}
    models = load_models()

    diff = {}
    for name, g in ir.items():
        if name not in models:
            continue
        real, _tid = models[name]
        if int(g.get('hp') or 4) != real:
            diff[name] = real

    print('可对照 %d 将，体力不一致 %d 将' % (len(models), len(diff)))
    by_delta = {}
    for name, real in diff.items():
        cur = int(ir[name].get('hp') or 4)
        by_delta.setdefault((cur, real), []).append(name)
    for (cur, real), names in sorted(by_delta.items(), key=lambda kv: -len(kv[1])):
        print('  IR %d -> 实际 %d：%d 将  %s' % (cur, real, len(names), '、'.join(names[:12])))

    if not write:
        print('（未写入，加 --write 才落盘）')
        return 0

    data = {}
    if HP_FILE.exists():
        data = json.loads(HP_FILE.read_text(encoding='utf-8'))
    data.setdefault('说明', '当前体力 ≠ 体力上限的武将。血量分 = 当前×2 + (上限−当前)×1；当前体力越低，濒死门槛也按低血算。')
    for name, real in diff.items():
        entry = data.get(name) or {}
        entry['上限'] = real
        entry.setdefault('当前', real)
        data[name] = entry
    HP_FILE.write_text(json.dumps(data, ensure_ascii=False, indent=1), encoding='utf-8')
    print('已写入 %s（%d 条）' % (HP_FILE.relative_to(ROOT), len(data) - 1))
    return 0


if __name__ == '__main__':
    sys.exit(main())