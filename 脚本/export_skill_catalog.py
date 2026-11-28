"""导出 FreeKill 全量技能清单 + 提示模板覆盖评估（task-26）。

数据源（只读）：
* 研究资料/FreeKill/packages/*/i18n/zh_CN.lua（Fk:loadTranslationTable）
* 研究资料/FreeKillCore/*/i18n/zh_CN.lua
* 研究资料/FreeKill扩展/*/i18n/*.lua（多为 en_US，另解析技能文件内嵌 zh 表）
* 研究资料/FreeKill扩展/*/pkg/**/skills/*.lua（含内嵌 Fk:loadTranslationTable）

产出：
* 文档资料/技能清单.json —— [{id, name_zh, package, type, limited, awakening,
                               description, prompts, has_zh, source_file}]
* 控制台/`文档资料/技能清单_统计.json` —— 总数、去重、类型分布、i18n 覆盖、
  提示句式覆盖（按类型分桶）、未覆盖 Top30、建议模板。
"""
from __future__ import annotations

import json
import os
import re
import sys
from collections import Counter, defaultdict

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

BASES = [
    ('FreeKill', os.path.join(ROOT, '研究资料', 'FreeKill')),
    ('FreeKillCore', os.path.join(ROOT, '研究资料', 'FreeKillCore')),
    ('FreeKill扩展', os.path.join(ROOT, '研究资料', 'FreeKill扩展')),
]

TABLE_PAIR_RE = re.compile(
    r'\["((?:\\.|[^"\\])*)"\]\s*=\s*((?:"(?:\\.|[^"\\])*"(?:\s*\.\.\s*)?)+)')
STRING_RE = re.compile(r'"((?:\\.|[^"\\])*)"')
CREATE_SKILL_RE = re.compile(
    r'CreateSkill\s*\{\s*name\s*=\s*"([^"]+)"', re.S)
CREATE_SKILL_FALLBACK_RE = re.compile(
    r'CreateSkill\s*\{[^}]*?name\s*=\s*"([^"]+)"', re.S)
EFFECT_RE = re.compile(r'addEffect\(\s*"([A-Za-z_]+)"')
EVENT_RE = re.compile(r'addEffect\(\s*(fk\.[A-Za-z_]+)')
TYPE_EFFECTS = {
    'viewas': 'TRANSFORM',
    'active': 'ACTIVE',
}
MODIFIER_EFFECTS = {'targetmod', 'prohibit', 'maxcards', 'distance',
                    'atkrange', 'cardskill', 'filter', 'invalidity',
                    'visibility'}
TYPE_ZH = {'ACTIVE': '主动', 'TRIGGER': '触发', 'LOCKED': '锁定/被动',
           'TRANSFORM': '转化', 'UNKNOWN': '未知', 'LIMITED': '限定技',
           'AWAKENING': '觉醒技'}


def _unescape(text):
    """只处理 Lua 字符串转义；中文原样保留（不可用 unicode_escape，
    它会把 UTF-8 中文字节按 latin-1 拆坏）。"""
    if '\\' not in text:
        return text
    escapes = {'n': '\n', 't': '\t', 'r': '\r', '"': '"', "'": "'",
               '\\': '\\'}
    return re.sub(r'\\(.)', lambda match: escapes.get(match.group(1),
                                                        match.group(1)), text)


def parse_translation_table(text):
    """解析 Fk:loadTranslationTable{ ["k"] = "v" .. "v2", ... } 为 dict。"""
    start = text.find('loadTranslationTable')
    if start < 0:
        return {}
    chunk = text[start:]
    end = chunk.find('\n}')
    if end > 0:
        chunk = chunk[:end]
    result = {}
    for match in TABLE_PAIR_RE.finditer(chunk):
        key = _unescape(match.group(1))
        parts = STRING_RE.findall(match.group(2))
        value = ''.join(_unescape(part) for part in parts)
        result[key] = value
    return result


def package_of(root_name, path):
    """从路径推断所属包：FreeKill/packages/<pkg>/...、FreeKillCore/<pkg>/...、
    FreeKill扩展/<扩展>/...。"""
    norm = path.replace('\\', '/')
    if root_name == 'FreeKill' and '/packages/' in norm:
        return norm.split('/packages/', 1)[1].split('/')[0]
    if root_name == 'FreeKillCore':
        rest = norm.split('/FreeKillCore/', 1)[-1]
        return rest.split('/')[0]
    if root_name == 'FreeKill扩展':
        rest = norm.split('/FreeKill扩展/', 1)[-1]
        return rest.split('/')[0]
    return root_name


def skill_type(effects, description, name_zh):
    effects = set(effects)
    if 'viewas' in effects:
        return 'TRANSFORM'
    if 'active' in effects:
        return 'ACTIVE'
    if any(effect.startswith('fk.') for effect in effects):
        return 'TRIGGER'
    if effects & MODIFIER_EFFECTS:
        return 'LOCKED'
    text = (description or '') + (name_zh or '')
    if '限定技' in text:
        return 'LIMITED'
    if '觉醒技' in text:
        return 'AWAKENING'
    if '锁定技' in text:
        return 'LOCKED'
    if '视为' in text or '当作' in text:
        return 'TRANSFORM'
    if text.startswith('出牌阶段') or '出牌阶段限' in text:
        return 'ACTIVE'
    if '当你' in text or '每当' in text:
        return 'TRIGGER'
    return 'UNKNOWN'


def collect_translations():
    """遍历所有 i18n 目录里的 zh_CN.lua，返回 {id: {name, desc, prompts}}。"""
    table = {}
    parsed_files = []
    failed_files = []
    for root_name, base in BASES:
        if not os.path.isdir(base):
            failed_files.append('%s: 目录不存在' % base)
            continue
        for dirpath, dirnames, filenames in os.walk(base):
            for filename in filenames:
                if not filename.endswith('.lua'):
                    continue
                path = os.path.join(dirpath, filename)
                norm = path.replace('\\', '/')
                is_i18n = '/i18n/' in norm and filename.lower() in (
                    'zh_cn.lua', 'zh-cn.lua', 'zh.lua')
                is_skill = norm.endswith('.lua') and '/skills/' in norm
                if not (is_i18n or is_skill):
                    continue
                try:
                    text = open(path, encoding='utf-8', errors='replace').read()
                except Exception as error:
                    failed_files.append('%s: %s' % (path, error))
                    continue
                if 'loadTranslationTable' not in text:
                    if is_i18n:
                        failed_files.append('%s: 无 loadTranslationTable' % path)
                    continue
                translations = parse_translation_table(text)
                if not translations:
                    if is_i18n:
                        failed_files.append('%s: 解析为空' % path)
                    continue
                parsed_files.append(path)
                for key, value in translations.items():
                    if key.startswith(':') and len(key) > 1:
                        skill_id = key[1:]
                        entry = table.setdefault(skill_id, {
                            'name': None, 'desc': None, 'prompts': [], 'has_zh': True})
                        if not entry.get('desc'):
                            entry['desc'] = value
                    elif key.startswith('#') and '-' in key:
                        skill_id = key[1:].split('-')[0]
                        entry = table.setdefault(skill_id, {
                            'name': None, 'desc': None, 'prompts': [], 'has_zh': True})
                        if value not in entry['prompts']:
                            entry['prompts'].append(value)
                    elif key and not key.startswith(('$', '#', '~')) \
                            and ':' not in key and not key.startswith('illustrator'):
                        entry = table.setdefault(key, {
                            'name': None, 'desc': None, 'prompts': [], 'has_zh': False})
                        # 同一 key 既可能是武将名也可能是技能名：只有出现 :id 描述
                        # 或 #id-ask 提示时才算技能（在最后过滤）。
                        if not entry.get('name'):
                            entry['name'] = value
    # 合并：技能条目名称取 plain key 值
    skills = {}
    for skill_id, entry in table.items():
        if entry.get('desc') is None and not entry.get('prompts'):
            continue        # 只有名字、没有技能描述/提示 → 大概率是武将/牌名
        name = entry.get('name')
        skills[skill_id] = {
            'id': skill_id, 'name_zh': name,
            'description': entry.get('desc'),
            'prompts': list(dict.fromkeys(entry.get('prompts') or [])),
            'has_zh': bool(name or entry.get('desc')),
            'source': 'i18n'}
    return skills, parsed_files, failed_files


def collect_skill_files():
    """遍历 skills/*.lua：技能 id、效果类型、内嵌中文翻译。"""
    records = {}
    failed_files = []
    scanned = 0
    for root_name, base in BASES:
        if not os.path.isdir(base):
            continue
        for dirpath, dirnames, filenames in os.walk(base):
            if not dirpath.replace('\\', '/').endswith('/skills'):
                continue
            for filename in filenames:
                if not filename.endswith('.lua'):
                    continue
                path = os.path.join(dirpath, filename)
                scanned += 1
                try:
                    text = open(path, encoding='utf-8', errors='replace').read()
                except Exception as error:
                    failed_files.append('%s: %s' % (path, error))
                    continue
                ids = CREATE_SKILL_RE.findall(text) or \
                    CREATE_SKILL_FALLBACK_RE.findall(text)
                if not ids:
                    ids = [os.path.splitext(filename)[0]]
                effects = EFFECT_RE.findall(text) + EVENT_RE.findall(text)
                inline = parse_translation_table(text) if \
                    'loadTranslationTable' in text else {}
                package = package_of(root_name, path)
                for skill_id in dict.fromkeys(ids):
                    name = inline.get(skill_id) or inline.get('[' + skill_id + ']')
                    desc = inline.get(':' + skill_id)
                    prompts = [value for key, value in inline.items()
                               if key.startswith('#') and key[1:].split('-')[0] == skill_id]
                    key = (skill_id, package)
                    record = records.setdefault(key, {
                        'id': skill_id, 'name_zh': None, 'description': None,
                        'prompts': [], 'has_zh': False, 'source': 'skill_lua',
                        'package': package, 'source_file': path, 'effects': []})
                    record['effects'] = sorted(set(record.get('effects') or [])
                                               | set(effects))
                    if name and not record.get('name_zh'):
                        record['name_zh'] = name
                        record['has_zh'] = True
                    if desc and not record.get('description'):
                        record['description'] = desc
                    for prompt in prompts:
                        if prompt not in record['prompts']:
                            record['prompts'].append(prompt)
    return records, scanned, failed_files


def build_catalog():
    i18n_skills, parsed_files, failed = collect_translations()
    file_skills, scanned, failed2 = collect_skill_files()
    records = list(file_skills.values())
    file_ids = {record['id'] for record in records}
    for skill_id, entry in i18n_skills.items():
        if skill_id not in file_ids:
            records.append({'id': skill_id, 'package': 'i18n_only',
                            'name_zh': None, 'description': None, 'prompts': [],
                            'source_file': None, 'effects': []})
    catalog = []
    for record in records:
        skill_id = record.get('id')
        if not skill_id or skill_id.startswith(('#', ':', '$', '~')) \
                or skill_id.startswith('illustrator'):
            continue
        i18n = i18n_skills.get(skill_id) or {}
        name = i18n.get('name_zh') or i18n.get('name') or record.get('name_zh')
        description = i18n.get('description') or record.get('description')
        prompts = list(dict.fromkeys((i18n.get('prompts') or [])
                                     + (record.get('prompts') or [])))
        effects = record.get('effects') or []
        skill_type_value = skill_type(effects, description, name)
        limited = '限定技' in (description or '')
        awakening = '觉醒技' in (description or '')
        catalog.append({
            'id': skill_id,
            'name_zh': name,
            'package': record.get('package') or 'unknown',
            'type': skill_type_value,
            'limited': limited,
            'awakening': awakening,
            'description': description,
            'prompts': prompts,
            'has_zh': bool(name),
            'source_file': record.get('source_file'),
            'effects': effects,
        })
    return catalog, {
        'parsed_i18n_files': parsed_files,
        'failed_files': failed + failed2,
        'scanned_skill_files': scanned,
    }


def coverage(catalog):
    """用 skill_prompts 的新解析器测算名称/句式覆盖。"""
    from 屏幕桥接 import skill_prompts
    def is_character_skill(row):
        return bool(row['name_zh']) and skill_prompts.is_character_skill_name(
            row['name_zh']) and 'cardskill' not in (row.get('effects') or ())

    names = [row['name_zh'] for row in catalog if is_character_skill(row)]
    name_hit = 0
    name_miss = []
    for row in catalog:
        name = row['name_zh']
        if not is_character_skill(row):
            continue
        parsed = skill_prompts.parse_prompt(
            '是否发动%s' % name, buttons=('确定', '取消'),
            skill_names=[name])
        if parsed.get('skill') == name:
            name_hit += 1
        else:
            name_miss.append((row['id'], name))
    # 提示句覆盖：按 i18n 里 #id-ask 等提示文本（含中文技能名）测试
    by_type = defaultdict(lambda: {'ask_total': 0, 'ask_hit': 0,
                                   'ask_no_name': 0})
    uncovered = []
    for row in catalog:
        bucket = by_type[row['type']]
        for prompt in row['prompts']:
            text = prompt or ''
            if not row['name_zh'] or row['name_zh'] not in text:
                bucket['ask_no_name'] += 1
                continue
            bucket['ask_total'] += 1
            parsed = skill_prompts.parse_prompt(
                text, buttons=('确定', '取消'), skill_names=[row['name_zh']])
            if parsed.get('skill') == row['name_zh']:
                bucket['ask_hit'] += 1
            else:
                uncovered.append({'id': row['id'], 'name': row['name_zh'],
                                  'type': row['type'], 'prompt': text[:80],
                                  'parsed': parsed.get('kind')})
    # 泛化模板覆盖：对每个技能合成“主动/触发通用句式”，统计可识别比例
    generic = defaultdict(lambda: {'total': 0, 'hit': 0})
    templates = {
        'ACTIVE': ['是否发动{name}', '你可以发动{name}', '你可以{name}'],
        'TRIGGER': ['是否发动{name}', '你可以发动{name}'],
        'TRANSFORM': ['是否发动{name}', '你可以发动{name}，将一张方块牌当杀使用',
                      '你可以将一张方块牌当杀使用（{name}）'],
        'LOCKED': ['你可以发动{name}'],
        'UNKNOWN': ['是否发动{name}', '你可以发动{name}'],
    }
    for row in catalog:
        name = row['name_zh']
        if not is_character_skill(row):
            continue
        bucket = generic[row['type']]
        bucket['total'] += 1
        ok = False
        for template in templates.get(row['type'], templates['UNKNOWN']):
            parsed = skill_prompts.parse_prompt(
                template.format(name=name), buttons=('确定', '取消'),
                skill_names=[name])
            if parsed.get('skill') == name:
                ok = True
                break
        if ok:
            bucket['hit'] += 1
    type_counts = Counter(row['type'] for row in catalog)
    ask_hit_total = sum(bucket['ask_hit'] for bucket in by_type.values())
    ask_total_all = sum(bucket['ask_total'] for bucket in by_type.values())
    ask_no_name_total = sum(bucket['ask_no_name'] for bucket in by_type.values())
    generic_hit_total = sum(bucket['hit'] for bucket in generic.values())
    generic_total_all = sum(bucket['total'] for bucket in generic.values())
    stats = {
        'ask_hit_total': ask_hit_total,
        'ask_total': ask_total_all,
        'ask_hit_rate': round(ask_hit_total / max(1, ask_total_all), 4),
        'ask_without_name': ask_no_name_total,
        'generic_hit_total': generic_hit_total,
        'generic_total': generic_total_all,
        'generic_hit_rate': round(generic_hit_total / max(1, generic_total_all), 4),
        'total_skills': len(catalog),
        'derived_card_skills': sum(1 for row in catalog
                                   if 'cardskill' in (row.get('effects') or ())),
        'distinct_ids': len({row['id'] for row in catalog}),
        'with_zh_name': len(names),
        'name_hit': name_hit,
        'name_hit_rate': round(name_hit / max(1, len(names)), 4),
        'name_miss_samples': name_miss[:20],
        'type_counts': {TYPE_ZH.get(key, key): value
                        for key, value in type_counts.items()},
        'ask_by_type': {TYPE_ZH.get(key, key): value
                        for key, value in by_type.items()},
        'generic_by_type': {TYPE_ZH.get(key, key): value
                            for key, value in generic.items()},
        'uncovered_top': uncovered[:30],
        'uncovered_total': len(uncovered),
    }
    return stats


def main():
    catalog, meta = build_catalog()
    out_dir = os.path.join(ROOT, '文档资料')
    os.makedirs(out_dir, exist_ok=True)
    catalog_path = os.path.join(out_dir, '技能清单.json')
    with open(catalog_path, 'w', encoding='utf-8') as handle:
        json.dump({'generated_from': [base for _, base in BASES],
                   'skill_count': len(catalog),
                   'skills': catalog}, handle, ensure_ascii=False, indent=1)
    stats = coverage(catalog)
    stats.update({
        'i18n_files_parsed': len(meta['parsed_i18n_files']),
        'skill_files_scanned': meta['scanned_skill_files'],
        'failed_files': meta['failed_files'][:30],
        'failed_file_count': len(meta['failed_files']),
    })
    stats_path = os.path.join(out_dir, '技能清单_统计.json')
    with open(stats_path, 'w', encoding='utf-8') as handle:
        json.dump(stats, handle, ensure_ascii=False, indent=1)
    print(json.dumps(stats, ensure_ascii=False, indent=1)[:4000])


if __name__ == '__main__':
    main()
