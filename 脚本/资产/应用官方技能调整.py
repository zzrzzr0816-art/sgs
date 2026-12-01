"""应用官方公告中的武将技能调整到 武将原始信息/*.txt。

规则：只处理 status=pending 且给出完整 new_text 的条目；先校验 txt 中仍含 old_text
（或已含 new_text 则跳过），再逐技能行替换描述；保持 UTF-8-sig + CRLF。
输出：规则资产/官方调整应用报告.json
"""
from __future__ import annotations

import json
import hashlib
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
ASSETS = ROOT / '规则资产'
SRC = ROOT / '武将原始信息'
ADJUSTMENTS = ASSETS / '官方技能调整.json'


def parse_skill_lines(text: str) -> dict[str, str]:
    rows = {}
    for match in re.finditer(r'【([^】]+)】\s*([^\r\n]*)', text):
        rows[match.group(1).strip()] = match.group(2).strip()
    return rows


def main() -> int:
    payload = json.loads(ADJUSTMENTS.read_text(encoding='utf-8'))
    applied = []
    skipped = []
    for item in payload.get('adjustments') or []:
        if item.get('status') != 'pending':
            skipped.append({'id': item['id'], 'reason': item.get('status')})
            continue
        new_text = item.get('new_text') or ''
        old_text = item.get('old_text') or ''
        if not new_text:
            skipped.append({'id': item['id'], 'reason': 'no_new_text'})
            continue
        path = SRC / (item['general'] + '.txt')
        if not path.exists():
            skipped.append({'id': item['id'], 'reason': f'missing {path}'})
            continue
        raw = path.read_bytes()
        text = raw.decode('utf-8-sig', errors='ignore').replace('\r\n', '\n')
        skills = parse_skill_lines(text)
        current = skills.get(item['skill'])
        if current is None:
            skipped.append({'id': item['id'], 'reason': 'skill_not_found'})
            continue
        if current == new_text:
            skipped.append({'id': item['id'], 'reason': 'already_applied'})
            continue
        if old_text and old_text not in text:
            skipped.append({'id': item['id'], 'reason': 'old_text_mismatch',
                            'current': current})
            continue
        new_line = f'【{item["skill"]}】 {new_text}'
        updated = re.sub(r'【' + re.escape(item['skill']) + r'】[^\r\n]*',
                         new_line.replace('\\', r'\\'), text, count=1)
        if updated == text:
            skipped.append({'id': item['id'], 'reason': 'replace_noop'})
            continue
        path.write_bytes(updated.encode('utf-8-sig').replace(
            b'\n', b'\r\n'))
        applied.append({
            'id': item['id'],
            'general': item['general'],
            'skill': item['skill'],
            'path': str(path.relative_to(ROOT)).replace('\\', '/'),
            'sha256_before': hashlib.sha256(raw).hexdigest(),
            'sha256_after': hashlib.sha256(path.read_bytes()).hexdigest(),
            'source_urls': item.get('source_urls') or [],
        })

    report = {
        'schema': 'official-adjustment-application/1',
        'adjustments_file': '规则资产/官方技能调整.json',
        'applied': applied,
        'skipped': skipped,
    }
    out = ASSETS / '官方调整应用报告.json'
    out.write_text(json.dumps(report, ensure_ascii=False, indent=1),
                   encoding='utf-8')
    print(json.dumps({'applied': len(applied), 'skipped': len(skipped)},
                     ensure_ascii=False))
    for row in applied:
        print('applied:', row['general'], row['skill'])
    for row in skipped:
        print('skipped:', row['id'], row.get('reason'))
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
