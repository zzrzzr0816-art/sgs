"""检查武将建模（.source.json）与 武将原始信息 文本是否一致。

用途：官方公告更新技能文本后，自动列出「建模已过期（needs_rebuild）」的武将，
避免模型继续用旧技能文本生成 executable_ir。
输出：规则资产/建模一致性报告.json
"""
from __future__ import annotations

import hashlib
import json
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
SRC = ROOT / '武将原始信息'
MODELS = ROOT / '武将建模'
ASSETS = ROOT / '规则资产'


def normalize(text: str) -> str:
    return text.replace('\ufeff', '').replace('\r\n', '\n').strip()


def main() -> int:
    stale = []
    checked = 0
    for path in sorted(MODELS.rglob('*.source.json')):
        try:
            row = json.loads(path.read_text(encoding='utf-8'))
        except (OSError, ValueError):
            continue
        source = row.get('source') or {}
        rel = source.get('path')
        if not rel:
            continue
        txt_path = ROOT / rel
        if not txt_path.exists():
            stale.append({'template_id': row.get('template_id'),
                          'reason': 'source_txt_missing', 'path': rel})
            continue
        checked += 1
        txt_raw = txt_path.read_bytes()
        txt_text = normalize(txt_raw.decode('utf-8-sig', errors='ignore'))
        model_text = normalize(str(source.get('raw_text') or ''))
        sha_now = hashlib.sha256(txt_raw).hexdigest()
        sha_model = str(source.get('sha256') or '')
        problems = []
        if model_text != txt_text:
            problems.append('raw_text_changed')
        if sha_model and sha_model != sha_now:
            problems.append('sha256_changed')
        if problems:
            stale.append({'template_id': row.get('template_id'),
                          'display_name': row.get('display_name'),
                          'path': rel,
                          'problems': problems})
    report = {
        'schema': 'model-consistency/1',
        'checked': checked,
        'stale_count': len(stale),
        'stale': stale,
        'note': 'stale 武将需要按最新官方文本更新 .source.json 并重新 build 世界模型',
    }
    out = ASSETS / '建模一致性报告.json'
    out.write_text(json.dumps(report, ensure_ascii=False, indent=1),
                   encoding='utf-8')
    print(json.dumps({'checked': checked, 'stale': len(stale)},
                     ensure_ascii=False))
    for row in stale:
        print('stale:', row.get('template_id'), row.get('problems'))
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
