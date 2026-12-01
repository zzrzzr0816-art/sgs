"""Phase 1：从 FreeKill / 新月杀 Lua 资产中提取卡牌、武将、技能元数据与中文翻译。

输出到 规则资产/：
  cards.json        卡牌定义（id、类型、关联技能、伤害/被动等属性）
  generals.json     武将定义（id、势力、体力上限、技能列表）
  skills.json       技能元数据（id、触发时机事件、频率、是否主动/转化/触发）
  translations.json 中文名/描述（Fk:loadTranslationTable 提取）
  report.json       提取统计与告警

只做“规则事实的结构化表达”，不复制 Lua 实现代码（GPL 合规：事实性数据重新表达）。
"""
from __future__ import annotations

import json
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
OUT = ROOT / '规则资产'
SOURCES = [ROOT / '研究资料' / 'FreeKill', ROOT / '研究资料' / 'FreeKillCore',
           ROOT / '研究资料' / 'FreeKill扩展', ROOT / '研究资料' / '工具' / 'deps']

ASSET_VERSION = 'freekill-assets/1'


# ---------------------------------------------------------------- Lua 扫描工具
def _skip_string(text: str, i: int) -> int:
    """i 指向字符串起始字符（'/"/[），返回字符串结束后的位置。"""
    if text.startswith('[[', i):
        j = text.find(']]', i + 2)
        return len(text) if j < 0 else j + 2
    quote = text[i]
    i += 1
    while i < len(text):
        if text[i] == '\\':
            i += 2
            continue
        if text[i] == quote:
            return i + 1
        i += 1
    return len(text)


def _skip_comment(text: str, i: int) -> int:
    if text.startswith('--[[', i):
        j = text.find(']]', i + 4)
        return len(text) if j < 0 else j + 2
    j = text.find('\n', i)
    return len(text) if j < 0 else j


def find_blocks(text: str, marker: str) -> list[tuple[int, int]]:
    """找到 `marker{...}` 形式的块，返回 (开始, 结束)（基于花括号扫描，忽略字符串/注释）。"""
    blocks = []
    pos = 0
    while True:
        idx = text.find(marker, pos)
        if idx < 0:
            break
        brace = text.find('{', idx)
        if brace < 0:
            break
        depth = 0
        i = brace
        while i < len(text):
            ch = text[i]
            if ch in '"\'':
                i = _skip_string(text, i)
                continue
            if text.startswith('--', i):
                i = _skip_comment(text, i)
                continue
            if ch == '{':
                depth += 1
            elif ch == '}':
                depth -= 1
                if depth == 0:
                    break
            i += 1
        blocks.append((idx, i + 1))
        pos = i + 1
    return blocks


_FIELD_RE = re.compile(
    r'(?P<key>[A-Za-z_][\w]*)\s*=\s*'
    r'(?P<value>true|false|[-+]?\d+(?:\.\d+)?|"(?:[^"\\]|\\.)*"|'
    r'[A-Za-z_][\w.]*|\[\[.*?\]\])',
    re.S)


def parse_fields(block: str) -> dict:
    fields = {}
    for match in _FIELD_RE.finditer(block):
        key, value = match.group('key'), match.group('value')
        if key in fields:
            continue
        if value in ('true', 'false'):
            fields[key] = value == 'true'
        elif re.fullmatch(r'[-+]?\d+', value):
            fields[key] = int(value)
        elif re.fullmatch(r'[-+]?\d+\.\d+', value):
            fields[key] = float(value)
        elif value.startswith('"') or value.startswith('[['):
            inner = value[2:-2] if value.startswith('[[') else value[1:-1]
            fields[key] = inner.replace('\\"', '"')
        else:
            fields[key] = value
    return fields


# ---------------------------------------------------------------- 提取器
def iter_lua_files():
    for root in SOURCES:
        if not root.exists():
            continue
        for path in root.rglob('*.lua'):
            if any(part in ('thirdparty', 'test') for part in path.parts):
                continue
            yield path


def extract_cards():
    cards = {}
    for path in iter_lua_files():
        if not any(part in ('pkg', 'packages', 'extension') for part in path.parts):
            continue
        try:
            text = path.read_text(encoding='utf-8', errors='ignore')
        except OSError:
            continue
        if 'CreateCard' not in text:
            continue
        for start, end in find_blocks(text, 'fk.CreateCard'):
            fields = parse_fields(text[start:end])
            name = fields.get('name')
            if not isinstance(name, str) or not name:
                continue
            derived = name.startswith('&')
            if derived:
                name = name.lstrip('&')
            if not name or name in cards:
                continue
            cards[name] = {
                'id': name,
                'name': name,
                'derived': derived,
                'type': _type_text(fields.get('type')),
                'skill': _one(fields.get('skill')),
                'sub_type': fields.get('sub_type'),
                'is_damage_card': fields.get('is_damage_card'),
                'is_passive': fields.get('is_passive'),
                'damage_type': fields.get('damage_type'),
                'source_file': str(path.relative_to(ROOT)),
            }
    return cards


def _type_text(value):
    if isinstance(value, str) and value.startswith('Card.Type'):
        raw = value.split('.')[-1].lower()
        if raw.startswith('type'):
            raw = raw[4:]
        return raw
    return value


def _one(value):
    if isinstance(value, str) and '{' in value:
        names = re.findall(r'"([^"]+)"', value)
        return names[0] if names else None
    return value


def extract_generals():
    generals = {}
    # 第一个参数不一定是 `extension`（不同扩展包变量名不同），放宽为任意标识符
    general_re = re.compile(
        r'General:new\(\s*[A-Za-z_][\w.]*\s*,\s*"([^"]+)"\s*,\s*"([^"]+)"\s*,\s*(\d+)[^)]*\)')
    next_re = re.compile(r'General:new\(')
    for path in iter_lua_files():
        try:
            text = path.read_text(encoding='utf-8', errors='ignore')
        except OSError:
            continue
        if 'General:new' not in text:
            continue
        matches = list(general_re.finditer(text))
        bounds = [m.start() for m in next_re.finditer(text)]
        for match in matches:
            gid, kingdom, hp = match.group(1), match.group(2), int(match.group(3))
            # 只看“本条定义到下一条 General:new 之间”的内容，避免跨武将串味。
            following = [bound for bound in bounds if bound > match.start()]
            tail_end = following[0] if following else min(len(text), match.end() + 800)
            tail = text[match.end():tail_end]
            skills = []
            for block in ('addSkills', 'addRelatedSkills'):
                for inner in re.findall(block + r'\s*\{([^}]*)\}', tail):
                    skills.extend(re.findall(r'"([^"]+)"', inner))
            if gid in generals:
                continue
            generals[gid] = {
                'id': gid,
                'kingdom': kingdom,
                'max_hp': hp,
                'skills': skills,
                'source_file': str(path.relative_to(ROOT)),
            }
    return generals


def extract_skills():
    skills = {}
    skill_re = re.compile(r'fk\.CreateSkill\s*\{')
    for path in iter_lua_files():
        try:
            text = path.read_text(encoding='utf-8', errors='ignore')
        except OSError:
            continue
        if 'CreateSkill' not in text:
            continue
        for start, end in find_blocks(text, 'fk.CreateSkill'):
            fields = parse_fields(text[start:end])
            name = fields.get('name')
            if not isinstance(name, str) or not name:
                continue
            if name in skills:
                continue
            # 同一文件内寻找效果/频率信息（技能实现通常同文件）
            events = re.findall(r'addEffect\s*\(\s*fk\.([A-Za-z_][\w]*)', text)
            frequency = None
            freq_match = re.search(r'frequency\s*=\s*Skill\.([A-Za-z_][\w]*)', text)
            if freq_match:
                frequency = freq_match.group(1)
            skills[name] = {
                'id': name,
                'events': sorted(set(events)),
                'frequency': frequency,
                'source_file': str(path.relative_to(ROOT)),
            }
    return skills


def extract_translations():
    table = {}
    translation_re = re.compile(r'Fk:loadTranslationTable\s*\{')
    entry_re = re.compile(r'\[\s*"(?P<key>[^"]+)"\s*\]\s*=\s*(?P<value>.*?)(?=,\s*\[|\Z)', re.S)
    for path in iter_lua_files():
        try:
            text = path.read_text(encoding='utf-8', errors='ignore')
        except OSError:
            continue
        if 'loadTranslationTable' not in text:
            continue
        for start, end in find_blocks(text, 'Fk:loadTranslationTable'):
            block = text[start:end]
            for match in entry_re.finditer(block):
                key = match.group('key')
                raw = match.group('value').strip().rstrip(',')
                parts = re.findall(r'"((?:[^"\\]|\\.)*)"', raw)
                if not parts:
                    continue
                value = ''.join(parts).replace('\\"', '"')
                if not value:
                    continue
                def has_cjk(text):
                    return any('\u4e00' <= ch <= '\u9fff' for ch in text)
                if key not in table:
                    table[key] = value
                elif has_cjk(value) and not has_cjk(table[key]):
                    table[key] = value
    return table


def main():
    OUT.mkdir(parents=True, exist_ok=True)
    cards = extract_cards()
    generals = extract_generals()
    skills = extract_skills()
    translations = extract_translations()

    # 用中文翻译补齐展示名（武将/技能）
    for gid, row in generals.items():
        row['name_zh'] = translations.get(gid)
    for sid, row in skills.items():
        row['name_zh'] = translations.get(sid)
    for cid, row in cards.items():
        row['name_zh'] = translations.get(cid)

    report = {
        'asset_version': ASSET_VERSION,
        'counts': {'cards': len(cards), 'generals': len(generals),
                   'skills': len(skills), 'translations': len(translations)},
        'warnings': [],
    }
    missing_skill_refs = set()
    for row in cards.values():
        skill = row.get('skill')
        if isinstance(skill, str) and skill and skill not in skills:
            missing_skill_refs.add(skill)
    for gid, row in generals.items():
        for skill in row['skills']:
            base = skill.rstrip('&')
            if base and base not in skills:
                missing_skill_refs.add(base)
    if missing_skill_refs:
        report['warnings'].append({
            'kind': 'skill_refs_not_found',
            'count': len(missing_skill_refs),
            'sample': sorted(missing_skill_refs)[:20],
        })
    for name, rows, key in (('cards', cards, 'id'), ('generals', generals, 'id'),
                            ('skills', skills, 'id')):
        unnamed = [row[key] for row in rows.values() if not row.get(key)]
        if unnamed:
            report['warnings'].append({'kind': f'{name}_missing_id',
                                       'count': len(unnamed)})

    def dump(filename, rows):
        with (OUT / filename).open('w', encoding='utf-8') as handle:
            json.dump({ASSET_VERSION: True, 'source': 'FreeKill (GPLv3) 规则事实重表达',
                       'items': rows}, handle, ensure_ascii=False, indent=1, sort_keys=True)

    dump('cards.json', cards)
    dump('generals.json', generals)
    dump('skills.json', skills)
    dump('translations.json', translations)
    (OUT / 'report.json').write_text(
        json.dumps(report, ensure_ascii=False, indent=1), encoding='utf-8')
    print(json.dumps(report['counts'], ensure_ascii=False))
    print('warnings:', json.dumps(report['warnings'], ensure_ascii=False)[:500])
    return 0


if __name__ == '__main__':
    sys.exit(main())
