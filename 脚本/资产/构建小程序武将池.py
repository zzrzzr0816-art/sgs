"""构建「微信小游戏三国杀」武将池资产（以 武将原始信息/ 的 351 个文本为准）。

输出：规则资产/小程序武将池.json
用法: python -X utf8 脚本\\资产\\构建小程序武将池.py
"""
from __future__ import annotations

import json
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
SRC = ROOT / '武将原始信息'
OUT = ROOT / '规则资产' / '小程序武将池.json'

SKILL_RE = re.compile(r'【([^】]+)】\s*(.+?)(?=\n【|\n（机制|\Z)', re.S)
MECH_NOTE_RE = re.compile(r'（机制[:：].*?）', re.S)


def parse_file(path: Path) -> dict:
    text = path.read_text(encoding='utf-8', errors='ignore').replace('\r', '')
    lines = [line.strip() for line in text.split('\n')]
    name = ''
    for line in lines:
        if line:
            name = line.lstrip('\ufeff').strip()
            break
    body = text
    skills = []
    for match in SKILL_RE.finditer(body):
        skill_name = match.group(1).strip()
        description = MECH_NOTE_RE.sub('', match.group(2)).strip()
        skills.append({'name': skill_name, 'description': description})
    return {'name': name or path.stem,
            'skills': skills}


def main() -> int:
    entries = []
    for path in sorted(SRC.rglob('*.txt')):
        relative = path.relative_to(SRC)
        parts = list(relative.parts[:-1])
        parsed = parse_file(path)
        prefix = '/'.join(parts)
        entries.append({
            'id': f'{prefix}/{parsed["name"]}',
            'name': parsed['name'],
            'prefix': parts[0] if parts else '',
            'pack': prefix,
            'skills': parsed['skills'],
            'source_file': str(relative).replace('\\', '/'),
        })
    payload = {
        'schema': 'mini-program-generals/1',
        'source': '武将原始信息/*.txt（微信小游戏三国杀武将原文，351 将）',
        'count': len(entries),
        'generals': entries,
    }
    OUT.write_text(json.dumps(payload, ensure_ascii=False, indent=1),
                   encoding='utf-8')
    skill_total = sum(len(row['skills']) for row in entries)
    print(f'小程序武将池: {len(entries)} 将，技能段 {skill_total} -> {OUT}')
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
