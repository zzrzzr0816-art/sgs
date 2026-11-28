"""技能与转化识别：把“屏幕上发生了什么技能操作”变成结构化事件。

设计边界（与规则层分工）：
* 这里只引用画面已确认的事实：已确认武将的已知技能名、提示文字、确定/取消
  按钮、手牌选中项、已选目标、随后由 situation 确认的结果行。
* 技能名只从“已确认武将的已建模技能名”里精确匹配；匹配不到或同时命中多个
  就 UNKNOWN/PENDING，不猜技能。
* 转化（视为/当作）只认提示文字里明确的“材料→虚拟牌”写法；材料或虚拟牌
  不唯一时保持 PENDING，不猜测。
* 技能效果语义（伤害加成、弃牌费用、转化合法性）由规则层负责；本模块只输出
  SKILL_USE / SKILL_COST / SKILL_TARGET / SKILL_RESULT / CONVERSION 事件与证据。
"""
from __future__ import annotations
from sgs_core.paths import PROJECT_ROOT  # noqa: E402

from functools import lru_cache

from sgs_core.vision.skill_prompts import (normalize as prompt_normalize, parse_prompt,
                            parse_skill_banner, match_description_prompt,
                            character_skill_data, is_passive_skill,
                            identify_variant)
import json
from pathlib import Path
import re
import time

ROOT = PROJECT_ROOT
CHARACTER_ROOT = ROOT / '武将建模'
CHARACTER_INDEX = CHARACTER_ROOT / '角色索引.json'
PROGRAM_BINDINGS = ROOT / '世界模型' / 'program_bindings.json'

ROLES = ('TOP', 'LEFT', 'RIGHT', 'SELF')
SKILL_USE = 'SKILL_USE'
SKILL_COST = 'SKILL_COST'
SKILL_TARGET = 'SKILL_TARGET'
SKILL_RESULT = 'SKILL_RESULT'
# 目标/伤害转移（流离把杀转给别的座位、天香把伤害转给别的座位、铁索连环
# 把属性伤害传导给横置角色）：需要同时给出原目标与转移后目标。
SKILL_REDIRECT = 'SKILL_REDIRECT'
# 技能名横幅证据：该角色“已装备技能表”（被动/锁定技只登记，不产生发动事件）。
SKILL_KNOWN = 'SKILL_KNOWN'
CONVERSION = 'CONVERSION'

PHASE_ZH = {'SELECT_TARGET': '选择目标', 'SELECT_CARD': '选择牌',
            'SKILL_CONFIRM': '技能确认', 'PROMPT': '操作提示'}
PANEL_BUTTONS = ('确定', '取消')
PANEL_WORDS = ('请选目标', '选择目标', '选择一名', '选目标', '选择角色',
               '请选择一张', '选一张', '选择一张', '弃一张', '弃1张',
               '是否发动', '发动', '视为', '当作', '转化为')
RESULT_KINDS = ('DAMAGE', 'STEAL', 'LOST', 'GAIN', 'HEAL', 'DEATH')


# ---- 已知武将技能索引 ---------------------------------------------------
@lru_cache(maxsize=1)
def _character_index():
    try:
        data = json.loads(CHARACTER_INDEX.read_text(encoding='utf-8'))
    except (OSError, ValueError):
        return {}
    index = {}
    for row in data.get('characters') or ():
        template = row.get('template_id')
        path = row.get('path')
        if not template or not path:
            continue
        index[template] = {'name': row.get('name'), 'path': path}
    return index


@lru_cache(maxsize=256)
def _character_skills(template_id):
    """已建模武将的技能名。

    只读“运行角色 JSON”（运行时角色模型）；文件缺失时退回 source.json 里的
    skills[].name。技能名来自建模，不来自自由文本推断。
    """
    entry = _character_index().get(template_id)
    if not entry:
        return ()
    runtime = CHARACTER_ROOT / entry['path'].replace('.source.json', '.json')
    source = CHARACTER_ROOT / entry['path']
    for path in (runtime, source):
        try:
            data = json.loads(path.read_text(encoding='utf-8'))
        except (OSError, ValueError):
            continue
        skills = data.get('skills') or ()
        rows = []
        for skill in skills:
            name = skill.get('name')
            if not name:
                continue
            rows.append({'name': name, 'skill_id': skill.get('skill_id'),
                         'activation': skill.get('activation_type'),
                         'status': skill.get('status')})
        if rows:
            return tuple(rows)
    return ()


@lru_cache(maxsize=1)
def _skill_name_index():
    """技能名 → 拥有它的模板（建模优先，program_bindings 兜底）。"""
    owned = {}
    for template_id in _character_index():
        for skill in _character_skills(template_id):
            owned.setdefault(skill['name'], set()).add(template_id)
    try:
        bindings = json.loads(PROGRAM_BINDINGS.read_text(encoding='utf-8'))
    except (OSError, ValueError):
        bindings = {}
    for row in bindings.get('bindings') or ():
        name, template = row.get('name'), row.get('template_id')
        if name and template:
            owned.setdefault(name, set()).add(template)
    return owned


@lru_cache(maxsize=128)
def known_skills(template_id):
    """某个已确认武将的已知技能名列表；未建模返回空（不猜技能）。"""
    if not template_id:
        return ()
    return tuple(skill['name'] for skill in _character_skills(template_id))


def skill_owners(name):
    return sorted(_skill_name_index().get(name, ()))


def skills_by_role(board):
    """座位 → 已知技能名（按画面已确认的 general_id）。"""
    result = {}
    for role, player in (board or {}).items():
        template = (player or {}).get('general_id')
        names = known_skills(template)
        if names:
            result[role] = names
    return result


# ---- 卡牌名（用于转化解析） ---------------------------------------------
@lru_cache(maxsize=1)
def _card_names():
    try:
        from 世界模型.card_models import registry
        names = [name for name in registry() if name]
    except Exception:
        return ()
    # 长名优先，避免“杀”抢先匹配“雷杀/火杀/借刀杀人”等。
    return tuple(sorted(set(names), key=len, reverse=True))


# ---- 提示面板与技能名 ---------------------------------------------------
def _frame_texts(frame):
    texts = []
    for key in ('prompt', 'play_prompt', 'center_prompt', 'center_title',
                'general_hint2', 'left_button', 'right_button'):
        value = frame.get(key)
        if isinstance(value, str) and value.strip():
            texts.append((key, value))
    for key, value in (frame.get('ocr') or {}).items():
        if isinstance(value, str) and value.strip():
            texts.append(('ocr.' + key, value))
    for key, value in (frame.get('ocr_extra') or {}).items():
        if isinstance(value, str) and value.strip():
            texts.append(('ocr_extra.' + key, value))
    return texts


def _prompt_text(frame):
    for key in ('play_prompt', 'prompt', 'center_prompt'):
        value = frame.get(key)
        if isinstance(value, str) and value.strip():
            return value.strip()
    extra = frame.get('ocr_extra') or {}
    for key in ('play_prompt', 'prompt', 'center_prompt'):
        value = extra.get(key)
        if isinstance(value, str) and value.strip():
            return value.strip()
    return ''


def _buttons(frame):
    labels = [str(row.get('label_zh') or '') for row in (frame.get('controls') or ())]
    extra = frame.get('ocr_extra') or {}
    for key in ('left_button', 'right_button', 'play_left_button',
                'play_right_button'):
        value = extra.get(key)
        if isinstance(value, str) and value.strip() in PANEL_BUTTONS:
            labels.append(value.strip())
    unique = []
    for label in labels:
        if label in PANEL_BUTTONS and label not in unique:
            unique.append(label)
    return unique


# 卡牌使用/长按说明类提示不是技能窗口：提示里点名了牌，或带有卡面说明用词。
CARD_PROMPT_WORDS = ('大概率', '长按', '详情', '回合出牌', '造成', '失去',
                     '武器牌', '摸2张牌', '出牌阶段')


def _mentions_card_name(text):
    for name in _card_names():
        if name and name in text:
            return True
    return False


def _panel_phase(text):
    if any(word in text for word in ('视为', '当作', '转化为', '当成', 'SKILL')):
        return 'SKILL_CONFIRM'
    if any(word in text for word in ('请选择一张', '选一张', '选择一张', '弃一张', '弃1张')):
        return 'SELECT_CARD'
    if any(word in text for word in ('请选目标', '选择目标', '选择一名', '选目标', '选择角色')):
        return 'SELECT_TARGET'
    return 'PROMPT'


def _visible_skill(frame, board):
    """画面里明确可见、且属于已确认武将已知技能的名字。

    返回 (候选列表)；空列表表示没有可核实证据。技能名必须是某个 OCR 文本片段
    去掉标点后“整段等于”技能名，避免描述文字里的“（强袭）可以…”被当成技能名。
    """
    skills = skills_by_role(board)
    if not skills:
        return []
    tokens = []
    for key, value in _frame_texts(frame):
        token = re.sub(r'[^\u3400-\u9fff]', '', value)
        if token:
            tokens.append((key, token))
    found = []
    for role, names in skills.items():
        for name in names:
            if not name or len(name) < 2:
                continue
            for key, token in tokens:
                if token == name:
                    found.append({'role': role, 'name': name, 'source': key,
                                  'token': token})
    # 同名技能可能属于多个已确认武将（如两个玩家同一武将），此时不判归属。
    names = {row['name'] for row in found}
    if len(names) > 1:
        return []
    if found:
        owners = {row['role'] for row in found}
        if len(owners) > 1:
            return []
    return found[:1]


def _actor_for_skill(board, name):
    """技能拥有者：已确认武将里唯一拥有该技能的角色，否则 None（不猜归属）。"""
    matches = [role for role, names in skills_by_role(board).items()
               if name in names]
    return matches[0] if len(matches) == 1 else None


def _prompt_candidates(frame):
    """按优先级收集可解析的提示文本：显式 prompt 字段优先，其次其它 OCR 行。"""
    rows = []
    seen = set()
    for key in ('prompt', 'play_prompt', 'center_prompt', 'center_title'):
        value = frame.get(key)
        if isinstance(value, str) and value.strip() and value not in seen:
            seen.add(value)
            rows.append((key, value.strip(), 0.02))
    extra = frame.get('ocr_extra') or {}
    for key, value in extra.items():
        if isinstance(value, str) and value.strip() and value not in seen:
            seen.add(value)
            rows.append(('ocr_extra.' + key, value.strip(), 0.0))
    for key, value in _frame_texts(frame):
        if value and value not in seen:
            seen.add(value)
            rows.append((key, value, 0.0))
    return rows


BANNER_KEYS = ('death_prompt', 'skill_banner', 'skill_names')


def read_skill_banner(frame, board):
    """读技能名横幅（death_prompt/技能名区域）→ 角色已装备技能表+变体。

    两遍解析：① 全量词典精确匹配（安全）；② 角色归属/变体识别后，只对
    “该角色/该变体已装备技能名”做 1 字 OCR 容错（狂目→狂骨），避免全量
    3000+ 技能名模糊匹配的误报。
    """
    texts = []
    for key in BANNER_KEYS:
        value = frame.get(key)
        if isinstance(value, str) and value.strip():
            texts.append((key, value.strip()))
    extra = frame.get('ocr_extra') or {}
    for key in BANNER_KEYS:
        value = extra.get(key)
        if isinstance(value, str) and value.strip():
            texts.append(('ocr_extra.' + key, value.strip()))
    if not texts:
        return None
    known_by_role = skills_by_role(board)
    allowed = set()
    for names in known_by_role.values():
        allowed.update(names)
    key = text = None
    parsed = None
    for candidate_key, candidate_text in texts:
        row = parse_skill_banner(candidate_text, extra_names=allowed)
        if row['skills']:
            key, text, parsed = candidate_key, candidate_text, row
            break
    if parsed is None:
        # 只有噪声、没有精确名：不做模糊（不猜）。
        return None
    skills = list(parsed['skills'])
    role, best = None, 0
    for candidate_role, names in known_by_role.items():
        overlap = len(set(skills) & set(names))
        if overlap > best:
            role, best = candidate_role, overlap
    if role is None:
        role = 'SELF'
    general = board.get(role) or {}
    variant = identify_variant(general.get('general_id'),
                               general.get('general_name'), skills)
    fuzzy_names = set(allowed)
    if variant:
        fuzzy_names.update(item['name'] for item in variant.get('skills') or ())
    fuzzy_row = parse_skill_banner(text, extra_names=allowed,
                                   fuzzy_names=sorted(fuzzy_names))
    skills = list(dict.fromkeys(skills + fuzzy_row['fuzzy']))
    if variant:
        variant = identify_variant(general.get('general_id'),
                                   general.get('general_name'), skills) or variant
    return {'raw_text': parsed['raw_text'], 'normalized': parsed['normalized'],
            'skills': skills, 'role': role, 'ocr_key': key,
            'variant': variant}


def _role_skill_candidates(board, tables):
    """描述式提示的候选技能：场上各座位技能 + 横幅识别出的技能表。"""
    candidates = []
    seen = set()
    for role in ROLES:
        general_id = (board.get(role) or {}).get('general_id')
        for item in character_skill_data(general_id):
            name = item['name']
            if not name or (role, name) in seen:
                continue
            seen.add((role, name))
            candidates.append(dict(item, actor=role))
    for role, table in (tables or {}).items():
        for item in table.get('skills') or ():
            name = item['name']
            if (role, name) in seen:
                continue
            seen.add((role, name))
            candidates.append({'name': name,
                               'source_text': item.get('source_text') or '',
                               'activation_type': item.get('activation_type') or '',
                               'skill_class': item.get('skill_class') or '',
                               'actor': role})
    return candidates


def read_description_prompt(frame, board, tables):
    """描述式技能提示（如奇谋的“失去任意点体力…距离-X…多使用X张杀”）。

    只对“可主动发动/可选触发”的技能生成候选；被动/锁定技（如狂骨）只算
    known_skill，不产生发动事件。
    """
    buttons = _buttons(frame)
    candidates = [item for item in _role_skill_candidates(board, tables)
                  if not is_passive_skill(item.get('name'),
                                          item.get('activation_type'),
                                          item.get('skill_class'))]
    if not candidates:
        return None
    best = None
    for key, value, bonus in _prompt_candidates(frame):
        norm = prompt_normalize(value)
        if len(norm) < 6:
            continue
        matched = match_description_prompt(value, candidates)
        if matched is None:
            continue
        score = matched['score'] + bonus
        if (best is not None and abs(score - best[0]) <= 0.02
                and matched.get('actor') != 'SELF'
                and best[1].get('actor') == 'SELF'):
            continue
        if best is None or score > best[0]:
            best = (score, matched, key)
    if best is None:
        return None
    _score, matched, key = best
    name = matched['skill']
    fields = matched.get('fields') or {}
    text = matched.get('prompt_text') or ''
    phase = _panel_phase(text)
    return {
        'name': name, 'text': text, 'full_text': text,
        'phase': phase, 'phase_zh': PHASE_ZH.get(phase, '操作提示'),
        'general': (board.get(matched.get('actor')) or {}).get('general_name'),
        'actor': matched.get('actor'),
        'status': 'CANDIDATE',
        'source': 'DESCRIPTION_TEMPLATE',
        'description': True,
        'reason': ('描述式技能提示匹配（%s，相似度 %.3f），需连续两帧确认'
                   % (matched.get('signature') or 'DESCRIPTION',
                      matched.get('jaccard') or 0.0)),
        'buttons': buttons,
        'prompt_text': text,
        'prompt_match': {'rule': 'DESCRIPTION_TEMPLATE',
                         'score': round(_score, 4),
                         'jaccard': matched.get('jaccard'),
                         'signature': matched.get('signature'),
                         'complete': True},
        'timing': 'ACTIVATE',
        'cost_type': fields.get('cost_type'),
        'target_requirement': fields.get('target'),
        'conversion': ({'from': '牌', 'to': '牌'} if fields.get('conversion')
                       else None),
        'options': list(buttons),
        'evidence': {'frame': frame.get('number'),
                     'sha256': frame.get('source_sha256'),
                     'ocr_key': key, 'prompt': text},
    }


def _best_skill_prompt(frame, buttons, badge):
    """在帧内所有 OCR 文本里找“最像技能提示”的一条（词典解析）。"""
    allowed = set()
    for names in skills_by_role(frame.get('board') or {}).values():
        allowed.update(names)
    best = None
    for key, value, bonus in _prompt_candidates(frame):
        norm = prompt_normalize(value)
        # 纯技能名/徽标 token 不是“提示文字”：必须出现提示句式才参与解析
        # （否则会把徽标 OCR 的“强袭”当成完整技能提示）。
        if len(norm) < 4 or norm in allowed:
            continue
        if not any(word in norm for word in
                   ('发动', '是否', '可以', '请', '弃', '转移', '当', '选择',
                    '交给', '失去', '判定', '获得', '打出')):
            continue
        parsed = parse_prompt(value, buttons=buttons, skill_names=allowed,
                              badge_skill=badge)
        if parsed.get('kind') != 'SKILL':
            continue
        match = parsed.get('prompt_match') or {}
        # 只有技能名、没有字典模板/时机词的“名字片段”不足以作为提示证据。
        if match.get('rule') == 'SKILL_NAME_ONLY' and not (
                parsed.get('timing') and parsed.get('prompt_text')
                and len(prompt_normalize(parsed.get('prompt_text') or '')) >= 6):
            continue
        score = match.get('score', 0.0) + bonus
        if best is None or score > best[0]:
            best = (score, key, parsed)
    return best


def read_skill_prompt(frame, board):
    """识别“技能操作窗口”：提示文字（主证据）+ 技能徽标 + 确定/取消 控件。

    * 提示文字解析出技能名且完整（或与徽标一致）→ 本帧 CONFIRMED；
    * 只有提示残缺（可唯一匹配技能）或只有技能徽标 → CANDIDATE（需连续两帧）；
    * 提示与徽标技能名冲突 → CANDIDATE，写明冲突（不采信单方）；
    * 没有提示也没有徽标 → None。
    """
    text = _prompt_text(frame)
    buttons = _buttons(frame)
    panel = any(word in text for word in PANEL_WORDS)
    both_buttons = all(label in buttons for label in PANEL_BUTTONS)
    if not panel and not both_buttons:
        return None
    visible = _visible_skill(frame, board)
    badge = visible[0]['name'] if visible else None
    best = _best_skill_prompt(frame, buttons, badge)
    if best is not None:
        _score, key, parsed = best
        name = parsed['skill']
        actor = _actor_for_skill(board, name)
        if actor is None and visible and visible[0]['name'] == name:
            actor = visible[0]['role']
        badge_agree = bool(badge and badge == name)
        conflict = bool((parsed.get('prompt_match') or {}).get('conflict'))
        if badge_agree:
            status = 'CONFIRMED'
            source = 'PROMPT+BADGE'
            reason = '提示文字点名技能，且与画面技能徽标一致'
        elif conflict:
            status = 'CANDIDATE'
            source = 'PROMPT_CONFLICT'
            reason = '提示技能名与画面技能徽标不一致（不采信单方）'
        else:
            status = 'CANDIDATE'
            source = 'PROMPT_TEXT'
            reason = parsed.get('reason') or '提示文字可解析技能，待连续两帧确认'
        return {
            'name': name,
            'text': parsed.get('prompt_text') or text,
            'full_text': text,
            'phase': _panel_phase(parsed.get('prompt_text') or text),
            'phase_zh': PHASE_ZH.get(_panel_phase(parsed.get('prompt_text') or text),
                                     '操作提示'),
            'general': ((board.get(actor) or {}).get('general_name')
                        if actor in ROLES else None),
            'actor': actor,
            'status': status,
            'source': source,
            'reason': reason,
            'buttons': buttons,
            'prompt_text': parsed.get('prompt_text') or text,
            'prompt_match': parsed.get('prompt_match'),
            'timing': parsed.get('timing'),
            'cost_type': parsed.get('cost_type'),
            'target_requirement': parsed.get('target'),
            'conversion': parsed.get('conversion'),
            'options': parsed.get('options') or list(buttons),
            'evidence': {'frame': frame.get('number'),
                         'sha256': frame.get('source_sha256'),
                         'ocr_key': key,
                         'prompt': parsed.get('prompt_text') or text},
        }
    if not visible:
        return None
    row = visible[0]
    phase = _panel_phase(text)
    return {'name': row['name'], 'text': text, 'full_text': text,
            'phase': phase, 'phase_zh': PHASE_ZH.get(phase, '操作提示'),
            'general': (board.get(row['role']) or {}).get('general_name'),
            'actor': row['role'], 'status': 'CANDIDATE',
            'source': 'SKILL_BADGE_OCR',
            'reason': '技能名来自画面技能徽标；提示文字未点名技能，需规则层确认',
            'buttons': buttons, 'prompt_text': text,
            'prompt_match': {'rule': 'BADGE_ONLY', 'score': 0.0},
            'timing': None, 'cost_type': None, 'target_requirement': None,
            'conversion': None, 'options': list(buttons),
            'evidence': {'frame': frame.get('number'),
                         'sha256': frame.get('source_sha256'),
                         'ocr_key': row['source'],
                         'prompt': text}}


# ---- 转化 / 视为 --------------------------------------------------------
@lru_cache(maxsize=1)
def _conversion_patterns():
    """用“已建模卡牌名”构造转化正则：材料/虚拟牌必须是真实牌名。

    直接抓中文字符会把“杀当闪使用”里的“闪使用”当成牌名；这里用卡牌名
    做 alternation，并且长名优先（雷杀/火杀 先于 杀）。
    """
    names = '|'.join(re.escape(name) for name in _card_names())
    if not names:
        return None, None
    view_as = re.compile(
        r'将(?:一张)?【?(' + names + r')】?(?:当作|视为|转化为|当成|当)'
        r'(?:使用)?【?(' + names + r')】?')
    color = re.compile(
        r'((?:红|黑|红桃|黑桃|方块|梅花|红色|黑色)[\u3400-\u9fff]{0,4}牌?)'
        r'(?:当作|视为|转化?为|当成|当)(?:使用)?【?(' + names + r')】?')
    return view_as, color


def _known_card(name):
    return name in _card_names()


def conversion_observation(frame):
    """提示文字给出“材料 → 视为牌”时返回转化观察；唯一才 CONFIRMED。"""
    view_as, color = _conversion_patterns()
    if view_as is None:
        return None
    texts = [value for _key, value in _frame_texts(frame)]
    joined = ' '.join(texts)
    candidates = []
    for material, virtual in view_as.findall(joined):
        if _known_card(material) and _known_card(virtual):
            candidates.append({'materials': [{'name': material}],
                               'virtual': {'name': virtual},
                               'rule': 'PROMPT_VIEW_AS'})
    for material, virtual in color.findall(joined):
        if _known_card(virtual):
            candidates.append({'materials': [{'spec': material}],
                               'virtual': {'name': virtual},
                               'rule': 'PROMPT_COLOR_VIEW_AS'})
    unique = {(row['rule'], str(row['materials']), row['virtual']['name']): row
              for row in candidates}
    if not unique:
        return None
    values = list(unique.values())
    evidence = {'frame': frame.get('number'), 'sha256': frame.get('source_sha256'),
                'text': joined[:120]}
    if len(values) > 1:
        return {'status': 'PENDING', 'candidates': values, 'evidence': evidence,
                'reason': '提示里出现多个可能的转化，无法唯一确定'}
    row = dict(values[0])
    row.update(status='CONFIRMED', evidence=evidence)
    return row


# ---- 事件跟踪 -----------------------------------------------------------
def _prompt_observation(frame):
    """非技能操作提示（弃牌/选目标/响应/无懈…）的结构化解析，无技能名不猜技能。"""
    buttons = _buttons(frame)
    allowed = set()
    for names in skills_by_role(frame.get('board') or {}).values():
        allowed.update(names)
    for key, value, _bonus in _prompt_candidates(frame):
        parsed = parse_prompt(value, buttons=buttons, skill_names=allowed)
        if parsed.get('kind') == 'CARD_PROMPT':
            return {'prompt_text': parsed.get('prompt_text'),
                    'prompt_class': parsed.get('prompt_class'),
                    'timing': parsed.get('timing'),
                    'cost_type': parsed.get('cost_type'),
                    'target': parsed.get('target'),
                    'options': parsed.get('options'),
                    'status': parsed.get('status'),
                    'prompt_match': parsed.get('prompt_match'),
                    'reason': parsed.get('reason'),
                    'ocr_key': key,
                    'evidence_frame': frame.get('number')}
    return None


class SkillEventTracker:
    """按帧推进的技能窗口状态机；只产出有画面证据的事件。"""

    WINDOW_MISSING = 2     # 连续两帧看不到提示面板才认为窗口结束
    TARGET_PENDING_AFTER = 8
    RESULT_WINDOW = 10     # 窗口结束后多少帧内仍可关联结果
    MAX_EVENTS = 400

    def __init__(self):
        self.reset()

    def reset(self):
        self.window = None
        self.closed = None
        self.events = []
        self._reported = set()
        self._result_cursor = 0
        self.last_prompt_observation = None
        self.skill_tables = {}       # role -> {skills:[...], variant:...}
        self.last_skill_banner = None

    # -- helpers ---------------------------------------------------------
    def _emit(self, event):
        evidence = event.get('evidence') or {}
        key = (event['event'], event.get('skill'), event.get('actor'),
               event.get('status'), str(event.get('payload')),
               evidence.get('frame'))
        if key in self._reported:
            return None
        self._reported.add(key)
        event['sequence'] = len(self.events) + 1
        self.events.append(event)
        del self.events[:-self.MAX_EVENTS]
        return event

    @staticmethod
    def _evidence(frame, frames=None):
        return {'frame': frame.get('number'),
                'frames': list(frames or [frame.get('number')]),
                'sha256': frame.get('source_sha256')}

    def _selected_cards(self, frame):
        cards = []
        unknown = 0
        for card in frame.get('hand') or ():
            if not card.get('selected'):
                continue
            if card.get('name') and card.get('suit') and card.get('rank') is not None:
                cards.append({'name': card.get('name'), 'suit': card.get('suit'),
                              'rank': card.get('rank')})
            else:
                unknown += 1
        return cards, unknown

    # -- main ------------------------------------------------------------
    def observe(self, frame, board, seconds=''):
        """喂一帧，返回 {'prompt', 'events', 'conversion', 'window'}。"""
        new_events = []
        self._last_frame_number = frame.get('number')
        banner = read_skill_banner(frame, board)
        if banner is not None:
            self._note_skill_banner(banner, board, new_events)
        prompt = read_skill_prompt(frame, board)
        if prompt is None:
            prompt = read_description_prompt(frame, board, self.skill_tables)
        conversion = conversion_observation(frame)
        number = frame.get('number')
        now = time.monotonic()

        self._last_frame_number = frame.get('number')
        if conversion:
            event = self._emit({
                'event': CONVERSION, 'status': conversion.get('status'),
                'skill': None, 'actor': None, 'general': None,
                'payload': conversion,
                'evidence': conversion.get('evidence') or self._evidence(frame),
            })
            if event:
                new_events.append(event)

        if prompt:
            if (self.window is None or self.window['skill'] != prompt['name']
                    or self.window['actor'] != prompt['actor']):
                if self.window is not None:
                    self._close_window()
                self.window = {
                    'skill': prompt['name'], 'actor': prompt['actor'],
                    'general': prompt['general'], 'status': prompt['status'],
                    'phase': prompt['phase'], 'text': prompt['text'],
                    'frames': [number], 'missing': 0, 'started': now,
                    'target_reported': False, 'pending_reported': False,
                    'cost_reported': set(),
                    # 提示文本身份：仅提示来源时，连续两帧必须是同一句提示。
                    'prompt_only': prompt.get('source') == 'PROMPT_TEXT',
                    'description': bool(prompt.get('description')),
                    'prompt_norm': prompt_normalize(prompt.get('prompt_text')
                                                    or prompt.get('text') or ''),
                    'prompt_conflict': bool((prompt.get('prompt_match') or {})
                                            .get('conflict')),
                }
                event = self._emit({
                    'event': SKILL_USE, 'status': prompt['status'],
                    'skill': prompt['name'], 'actor': prompt['actor'],
                    'general': prompt['general'],
                    'source': prompt.get('source'),
                    'prompt_text': prompt.get('prompt_text'),
                    'prompt_match': prompt.get('prompt_match'),
                    'evidence_frame': (prompt.get('evidence') or {}).get('frame'),
                    'payload': {'phase': prompt['phase'], 'text': prompt['text'],
                                'buttons': prompt['buttons'],
                                'prompt_text': prompt.get('prompt_text'),
                                'prompt_match': prompt.get('prompt_match'),
                                'timing': prompt.get('timing'),
                                'cost_type': prompt.get('cost_type'),
                                'target_requirement': prompt.get('target_requirement'),
                                'conversion': prompt.get('conversion'),
                                'options': prompt.get('options'),
                                'source': prompt.get('source'),
                                'description': bool(prompt.get('description')),
                                'reason': prompt.get('reason')},
                    'evidence': prompt['evidence'],
                })
                self.window['use_event'] = event
                if event:
                    new_events.append(event)
            else:
                window = self.window
                window['missing'] = 0
                if number not in window['frames'] and len(window['frames']) < 24:
                    window['frames'].append(number)
                # 连续两帧“技能徽标+提示面板+确定/取消”一致，即可作为画面确认；
                # 这比单帧 OCR 稳，也仍然只引用屏幕事实（不猜技能效果）。
                same_prompt = (window.get('description')
                               or not window.get('prompt_only')
                               or prompt_normalize(prompt.get('prompt_text')
                                                   or prompt.get('text') or '')
                               == window.get('prompt_norm'))
                if window.get('prompt_conflict'):
                    same_prompt = False
                if (prompt['status'] == 'CONFIRMED'
                        or (len(window['frames']) >= 2 and same_prompt)):
                    if window['status'] != 'CONFIRMED':
                        window['status'] = 'CONFIRMED'
                        use_event = window.get('use_event')
                        if isinstance(use_event, dict):
                            use_event['status'] = 'CONFIRMED'
                            payload = use_event.setdefault('payload', {})
                            payload['confirmed_by'] = ('PROMPT_TEXT'
                                                       if prompt['status'] == 'CONFIRMED'
                                                       else 'TWO_CONSECUTIVE_FRAMES')
                        confirm = self._emit({
                            'event': SKILL_USE, 'status': 'CONFIRMED',
                            'skill': window['skill'], 'actor': window['actor'],
                            'general': window['general'],
                            'source': prompt.get('source'),
                            'prompt_text': prompt.get('prompt_text'),
                            'prompt_match': prompt.get('prompt_match'),
                            'evidence_frame': (prompt.get('evidence') or {}).get('frame'),
                            'payload': {'phase': window['phase'],
                                        'text': window['text'],
                                        'buttons': prompt['buttons'],
                                        'prompt_text': prompt.get('prompt_text'),
                                        'prompt_match': prompt.get('prompt_match'),
                                        'timing': prompt.get('timing'),
                                        'cost_type': prompt.get('cost_type'),
                                        'target_requirement': prompt.get('target_requirement'),
                                        'conversion': prompt.get('conversion'),
                                        'options': prompt.get('options'),
                                        'source': prompt.get('source'),
                                        'reason': '连续两帧提示/技能徽标一致，画面确认'},
                            'evidence': prompt['evidence'],
                        })
                        if confirm:
                            new_events.append(confirm)
                if prompt['phase'] in ('SELECT_TARGET', 'SELECT_CARD'):
                    window['phase'] = prompt['phase']

            window = self.window
            cards, unknown = self._selected_cards(frame)
            cost_key = tuple(sorted((card['name'], card['suit'], card['rank'])
                                    for card in cards)) + (unknown,)
            if cards or unknown:
                if cost_key not in window['cost_reported']:
                    window['cost_reported'].add(cost_key)
                    event = self._emit({
                        'event': SKILL_COST, 'status': 'CONFIRMED',
                        'skill': window['skill'], 'actor': window['actor'],
                        'general': window['general'],
                        'payload': {'cards': cards, 'unidentified': unknown,
                                    'note': '选择中的牌；费用/材料语义由规则层判定'},
                        'evidence': self._evidence(frame, window['frames'][-4:]),
                    })
                    if event:
                        new_events.append(event)
            targets = [role for role in (frame.get('selected_targets') or ())
                       if isinstance(role, str)]
            if targets and not window['target_reported']:
                window['target_reported'] = True
                event = self._emit({
                    'event': SKILL_TARGET, 'status': 'CONFIRMED',
                    'skill': window['skill'], 'actor': window['actor'],
                    'general': window['general'],
                    'payload': {'targets': targets},
                    'evidence': self._evidence(frame, window['frames'][-4:]),
                })
                if event:
                    new_events.append(event)
            elif (window['phase'] == 'SELECT_TARGET' and not targets
                  and not window['pending_reported']
                  and len(window['frames']) >= self.TARGET_PENDING_AFTER):
                window['pending_reported'] = True
                event = self._emit({
                    'event': SKILL_TARGET, 'status': 'PENDING',
                    'skill': window['skill'], 'actor': window['actor'],
                    'general': window['general'],
                    'payload': {'targets': [], 'reason': '提示要求选择目标，画面未显示已选目标'},
                    'evidence': self._evidence(frame),
                })
                if event:
                    new_events.append(event)
        elif self.window is not None:
            self.window['missing'] += 1
            if self.window['missing'] >= self.WINDOW_MISSING:
                self._close_window(frame)

        observation = _prompt_observation(frame)
        self.last_prompt_observation = observation
        return {'prompt': prompt, 'events': new_events, 'conversion': conversion,
                'window': self._window_view(),
                'prompt_observation': observation,
                'skill_banner': self.last_skill_banner}

    def redirect(self, *, skill, actor=None, general=None, payload=None,
                 evidence=None):
        """记录一次“目标/伤害转移”事件（供 situation 写规范转移行）。

        只用上层已确认的画面证据调用：技能提示（技能名/拥有者）、选择中的
        弃置材料、转移后目标（伤害承受者/响应者/落点）。字段缺失时调用方
        必须把对应值写成 null 并在 payload['reason'] 说明，不能猜。
        """
        event = self._emit({
            'event': SKILL_REDIRECT,
            'status': (payload or {}).get('status', 'CONFIRMED'),
            'skill': skill, 'actor': actor, 'general': general,
            'payload': payload or {},
            'evidence': evidence or {},
        })
        return event

    def _close_window(self, frame=None):
        if self.window is not None:
            self.closed = dict(self.window, closed_at_frame=(frame or {}).get('number'),
                               closed_at=time.monotonic())
        self.window = None

    def _note_skill_banner(self, banner, board, new_events):
        """技能名横幅 → 该角色已装备技能表 + 变体；变化时发一次 SKILL_KNOWN。"""
        role = banner.get('role')
        if role not in ROLES:
            return
        general = board.get(role) or {}
        table_skills = []
        variant = banner.get('variant')
        if variant:
            for item in variant.get('skills') or ():
                table_skills.append(dict(item))
        else:
            for item in character_skill_data(general.get('general_id')):
                table_skills.append(dict(item, passive=is_passive_skill(
                    item['name'], item.get('activation_type'),
                    item.get('skill_class'))))
        # 横幅里点到名的技能补全（例如变体技能在角色数据里没有 source_text）
        for name in banner.get('skills') or ():
            if not any(item.get('name') == name for item in table_skills):
                table_skills.append({'name': name,
                                     'source_text': '',
                                     'activation_type': '',
                                     'skill_class': '',
                                     'passive': is_passive_skill(name)})
        # OCR 单帧只读到部分技能名（狂骨/狂骨奇谋 来回跳）：与历史表合并，
        # 变体一旦识别成功不因单帧丢失而回退。
        previous = self.skill_tables.get(role)
        if previous:
            merged = {item['name']: item for item in table_skills}
            for item in previous.get('skills') or ():
                merged.setdefault(item['name'], item)
            table_skills = list(merged.values())
            if previous.get('variant'):
                variant = previous['variant']
        for item in table_skills:
            if item.get('passive') is None:
                item['passive'] = is_passive_skill(
                    item['name'], item.get('activation_type'),
                    item.get('skill_class'))
        signature = (role, tuple(sorted(item['name'] for item in table_skills)),
                     (variant or {}).get('template_id'))
        self.skill_tables[role] = {'skills': table_skills, 'variant': variant,
                                   'known': [item['name'] for item in table_skills
                                             if item.get('passive')],
                                   'signature': signature,
                                   'raw_text': banner.get('raw_text')}
        self.last_skill_banner = {
            'role': role, 'raw_text': banner.get('raw_text'),
            'skills': table_skills,
            'known': [item['name'] for item in table_skills if item.get('passive')],
            'variant': variant,
            'general_id': general.get('general_id'),
            'general_name': general.get('general_name'),
            'evidence_frame': self._last_frame_number,
        }
        if previous is None or previous.get('signature') != signature:
            event = self._emit({
                'event': SKILL_KNOWN, 'status': 'CONFIRMED',
                'skill': None,
                'actor': role, 'general': general.get('general_name'),
                'source': 'SKILL_BANNER',
                'payload': {'raw_text': banner.get('raw_text'),
                            'skills': [{'name': item['name'],
                                        'passive': bool(item.get('passive')),
                                        'activation_type': item.get('activation_type')}
                                       for item in table_skills],
                            'known': [item['name'] for item in table_skills
                                      if item.get('passive')],
                            'variant': variant},
                'evidence': {'frame': self._last_frame_number,
                             'source': 'SKILL_BANNER'},
            })
            if event:
                new_events.append(event)

    def _window_view(self):
        window = self.window or self.closed
        if not window:
            return None
        return {'skill': window.get('skill'), 'actor': window.get('actor'),
                'status': window.get('status'), 'phase': window.get('phase'),
                'text': window.get('text'), 'frames': list(window.get('frames') or [])}

    def attach_results(self, new_rows, frame):
        """把窗口内/刚结束后由 situation 确认的结果行挂到技能事件上。"""
        window = self.window or self.closed
        if not window or not new_rows:
            return []
        number = frame.get('number')
        end_frame = (window.get('closed_at_frame')
                     or (window.get('frames') or [None])[-1])
        if isinstance(number, int) and isinstance(end_frame, int):
            if number - end_frame > self.RESULT_WINDOW:
                # 窗口早已结束：不能再把后来的伤害/弃牌算成这次技能的结果。
                if self.closed is not None:
                    self.closed = None
                return []
        events = []
        for row in new_rows:
            if row.get('kind') not in RESULT_KINDS:
                continue
            text = row.get('text') or ''
            # “使用【某牌】”是牌本身的结算行，不能算作技能结果；只挂
            # 体力/手牌/装备/阵亡这类可观察后果。
            if '使用【' in text or '打出【' in text:
                continue
            payload = {'row_sequence': row.get('sequence'), 'row_kind': row.get('kind'),
                       'row_text': text,
                       'relation': 'SKILL_WINDOW_RESULT'}
            event = self._emit({
                'event': SKILL_RESULT, 'status': 'CONFIRMED',
                'skill': window.get('skill'), 'actor': window.get('actor'),
                'general': window.get('general'), 'payload': payload,
                'evidence': self._evidence(frame),
            })
            if event:
                events.append(event)
        return events
