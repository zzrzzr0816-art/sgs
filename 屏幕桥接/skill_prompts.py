"""技能/操作提示文本词典与模糊解析（OCR 容错）。

提示文字是“技能是否发动”的主证据：实机提示会出现缺字、错字、截断（例如
“手艹”=“手牌”、“转移给灬”=“转移给谁”）。这里把提示文本解析成结构化结果：

    {kind: SKILL|CARD_PROMPT|UNKNOWN, skill, timing, cost_type, target,
     conversion:{from,to}, options, prompt_match:{rule,score,...},
     status: CONFIRMED|CANDIDATE|PROMPT|UNKNOWN, reason}

规则：
* 技能名先做精确/容错匹配（技能名是词典键，也是武将技能表里的名字）；
* 再用模板相似度（缺字/截断容忍）+ 时机/费用/目标/转化关键词补全字段；
* 词典可扩充：在 ``SKILL_RULES`` 里加一条即可（canonical + 关键词 + 字段）。
* 完全不认识 → UNKNOWN + 原因码，不猜。
"""
from __future__ import annotations

import difflib
import re

# OCR 常见错字/符号替换（只做“同位置换字”，不替用户猜技能）。
OCR_FIXES = {
    '艹': '牌',      # 手艹 → 手牌
    '灬': '谁',      # 转移给灬 → 转移给谁
    '亍': '',
    '丨': '',
    '・': '',
    '·': '',
    '／': '',
    '\\': '',
    '（': '',
    '）': '',
    '(': '',
    ')': '',
    '【': '',
    '】': '',
    '[': '',
    ']': '',
    '，': '',
    '。': '',
    '、': '',
    '：': '',
    ':': '',
    '；': '',
    ';': '',
    '"': '',
    '“': '',
    '”': '',
    ' ': '',
    '　': '',
    '?': '',
    '？': '',
    '！': '',
    '!': '',
    '．': '',
    '.': '',
    '-': '',
    '…': '',
}

# 技能提示词典：当前会话已确认的 国色/流离 + 常见句式；扩充=在列表加一项。
SKILL_RULES = [
    {
        'skill': '国色',
        'canonical': '你可以发动国色将方块牌当乐不思蜀',
        'timing': 'ACTIVATE',
        'cost_type': None,
        'target': None,
        'conversion': {'from': '方块牌', 'to': '乐不思蜀'},
        'keywords': ('方块牌', '乐不思蜀', '当'),
    },
    {
        'skill': '流离',
        'canonical': '是否发动流离弃一张牌将此杀转移给目标角色',
        'timing': 'ASK',
        'cost_type': 'CARD',
        'target': 'TRANSFER',
        'keywords': ('弃一张牌', '转移', '杀'),
    },
    {
        'skill': '雷击',
        'canonical': '是否发动雷击选择武将判定他可能受到2点伤害',
        'timing': 'ASK',
        'cost_type': None,
        'target': 'TARGET',
        'keywords': ('雷击', '判定', '伤害'),
    },
    {
        'skill': '鬼道',
        'canonical': '你可以打出一张黑色牌替换判定牌',
        'timing': 'ACTIVATE',
        'cost_type': 'CARD',
        'target': None,
        'keywords': ('判定', '黑色牌', '替换'),
    },
    {
        'skill': '苦肉',
        'canonical': '你可以失去1点体力然后摸两张牌',
        'timing': 'ACTIVATE',
        'cost_type': 'HP',
        'target': None,
        'keywords': ('失去', '体力', '摸'),
    },
    {
        'skill': '天香',
        'canonical': '你可以弃置一张红桃牌将伤害转移给其他角色',
        'timing': 'ACTIVATE',
        'cost_type': 'CARD',
        'target': 'TRANSFER',
        'keywords': ('红桃牌', '伤害', '转移'),
    },
]

# 无技能名的“操作提示”句式（卡牌/流程请求）——同样解析成结构化请求。
PROMPT_RULES = [
    {'kind': 'CARD_TAKE', 'patterns': (r'获得目标角色牌区', r'获得其一张牌',
                                       r'获得目标角色'),
     'canonical': '请选目标获得目标角色牌区一张牌'},
    {'kind': 'SELECT_CARD', 'patterns': (r'请弃牌(\d+|一|两|2|三|3)?张',
                                         r'弃牌(\d+|一|两|2|三|3)?张',
                                         r'点击确定弃牌'),
     'cost_type': 'CARD', 'canonical': '请弃牌1张'},
    {'kind': 'SELECT_CARD', 'patterns': (r'请[选择示视]{0,2}(\d+|一)?张牌',),
     'cost_type': 'CARD', 'canonical': '请选择1张牌'},
    {'kind': 'SELECT_TARGET', 'patterns': (r'请选目标', r'选择.{0,6}目标',
                                           r'选择一名角色'),
     'canonical': '请选目标'},
    {'kind': 'RESPONSE_CARD', 'patterns': (r'请出(\d+|一|1)?张(\S{0,4})',
                                           r'打出(\d+|一|1)?张'),
     'canonical': '请出1张闪'},
    {'kind': 'RESPONSE_CARD', 'patterns': (r'请等待其?(杀|闪|桃|无懈可击|酒)',),
     'canonical': '请等待其桃'},
    {'kind': 'NULLIFICATION', 'patterns': (r'即将生效.*无懈', r'是否无懈可击',
                                           r'请等待的无懈可击'),
     'canonical': '即将生效是否无懈可击'},
    {'kind': 'MULLIGAN', 'patterns': (r'是否更换手牌',),
     'canonical': '是否更换手牌'},
    {'kind': 'PLAY_TURN', 'patterns': (r'当前应当你出牌了', r'出牌阶段'),
     'canonical': '当前应当你出牌了'},
]

TIMING_WORDS = (('ASK', ('是否发动', '否发动', '是否使用', '是否', '要不要')),
                ('ACTIVATE', ('你可以发动', '可以发动', '你可发动', '你可',
                              '你可以', '可以', '发动')),
                ('SELECT', ('请选择', '请选', '选择')),
                ('CONFIRM', ('点击确定', '点击', '确定')))
COST_PATTERNS = (
    ('HP', (r'失去(\d+|一|1)体力', r'失去体力', r'失去(\d+|一|1)点体力')),
    ('CARD', (r'弃置(\d+|一|1)?张?[^，。]{0,8}(手牌|牌)',
              r'弃(\d+|一|1)?张?[^，。]{0,6}手牌',
              r'弃(\d+|一|1)?张?牌', r'弃一张牌')),
    ('EQUIP', (r'弃置(一张)?(武器|装备)牌',)),
    ('JUDGE', (r'判定',)),
)
TARGET_PATTERNS = (
    ('TRANSFER', (r'转移给', r'转移', r'转给')),
    ('TAKE', (r'获得目标角色', r'获得其', r'获得一张牌')),
    ('TARGET', (r'选择目标', r'请选目标', r'选择.{0,6}目标', r'选择一名',
                r'目标角色')),
    ('GIVE', (r'交给', r'给其他角色')),
)
_CONVERSION_RE = re.compile(
    r'将(一张)?([\u3400-\u9fff]{0,4}牌|方块牌|红桃牌|黑桃牌|梅花牌)当([\u3400-\u9fff]{1,8})')
_OPTION_WORDS = ('确定', '取消', '不发动', '结束出牌')


def normalize(text):
    """规范化：去空白/标点、套用 OCR 常见错字替换。"""
    if not isinstance(text, str):
        return ''
    cleaned = []
    for char in text:
        if char in OCR_FIXES:
            cleaned.append(OCR_FIXES[char])
            continue
        if re.match(r'[\u3400-\u9fff0-9A-Za-z]', char):
            cleaned.append(char)
    return ''.join(cleaned)


def _skill_name_score(norm, skill, *, fuzzy=True):
    """技能名匹配分：精确=1.0；名字里缺 1 字/多 1 字（截断/OCR）按长度降分。

    fuzzy=False 时只做精确子串匹配：全量 i18n 注入的 4000+ 技能名不能做模糊
    匹配，否则两字技能名会和任意提示文本撞分（误报）。
    """
    if not norm or not skill:
        return 0.0
    if skill in norm:
        return 1.0
    if not fuzzy:
        return 0.0
    if skill[0] not in norm:
        return 0.0
    if len(skill) >= 2:
        # 截断/错字：允许一个字符差异的近似窗口
        for start in range(0, max(1, len(norm) - len(skill) + 1)):
            window = norm[start:start + len(skill) + 1]
            ratio = difflib.SequenceMatcher(None, skill, window).ratio()
            if ratio >= 0.66:
                return round(ratio * 0.85, 3)
    return 0.0


def _template_score(norm, canonical):
    norm_canonical = normalize(canonical)
    if not norm or not norm_canonical:
        return 0.0
    score = difflib.SequenceMatcher(None, norm, norm_canonical).ratio()
    # 截断容错：提示是模板前缀时按长度比计分。
    if norm_canonical.startswith(norm[:max(2, len(norm) // 2)]):
        score = max(score, 0.55 + 0.4 * len(norm) / max(1, len(norm_canonical)))
    return round(min(1.0, score), 3)


def _first_match(patterns, norm):
    for pattern in patterns:
        found = re.search(pattern, norm)
        if found:
            return found
    return None


def _detect_timing(norm):
    for timing, words in TIMING_WORDS:
        for word in words:
            if word in norm:
                return timing
    return None


def _detect_cost(norm):
    for cost, patterns in COST_PATTERNS:
        if _first_match(patterns, norm):
            return cost
    return None


def _detect_target(norm):
    for target, patterns in TARGET_PATTERNS:
        if _first_match(patterns, norm):
            return target
    return None


def _detect_conversion(norm):
    found = _CONVERSION_RE.search(norm)
    if not found:
        return None
    return {'from': found.group(2), 'to': found.group(3)}


def _options(buttons):
    labels = []
    for label in buttons or ():
        text = normalize(label)
        for word in _OPTION_WORDS:
            if word and word in text and word not in labels:
                labels.append(word)
    return labels


_CATALOG_CACHE = {'mtime': None, 'names': (), 'by_name': {}}
GENERIC_TEMPLATES = {
    # 主动/触发：提示几乎都在问“是否发动X / 你可以发动X”，X=技能中文名。
    'ACTIVE': ('是否发动{name}', '你可以发动{name}', '你可以{name}'),
    'TRIGGER': ('是否发动{name}', '你可以发动{name}', '是否发动“{name}”'),
    # 转化：提示里同时出现技能名与“将X当Y（使用/视为）”。
    'TRANSFORM': ('是否发动{name}', '你可以发动{name}，将一张方块牌当杀使用',
                  '你可以将一张方块牌当杀使用（{name}）'),
    'LOCKED': ('你可以发动{name}',),
}


_NAME_JUNK_WORDS = ('摸', '使用', '视为', '选择', '弃置', '令', '当', '获得',
                    '交给', '造成', '回复', '展示', '分配', '执行')


def _valid_catalog_name(name):
    """目录里偶尔把“描述片段”当成名字（如“摸一张牌”）：过滤掉，避免误判。"""
    if not name or not (2 <= len(name) <= 6):
        return False
    if any(char in name for char in '%（）()【】<>「」'):
        return False
    if any(word in name for word in _NAME_JUNK_WORDS):
        return False
    return True


_CARD_NAME_CACHE = {'names': None}


def _card_name_set():
    """世界模型牌名集合：这些名字出现在提示里是“牌”，不是“发动技能”。"""
    if _CARD_NAME_CACHE['names'] is not None:
        return _CARD_NAME_CACHE['names']
    names = set()
    try:
        from 世界模型.card_models import registry
        names = set(registry().keys())
    except Exception:
        names = set()
    _CARD_NAME_CACHE['names'] = names
    return names


def is_character_skill_name(name):
    """排除与卡牌同名的衍生技能名（杀/闪/桃/酒/无懈可击…）。"""
    if not _valid_catalog_name(name):
        return False
    return name not in _card_name_set()


def catalog_names():
    """加载 文档资料/技能清单.json 的中文技能名（i18n 全量注入）。

    文件缺失/损坏时返回空，解析器仍可使用内置 SKILL_RULES（向后兼容）。
    """
    import json
    import os
    root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    path = os.path.join(root, '文档资料', '技能清单.json')
    if not os.path.isfile(path):
        return ()
    mtime = os.path.getmtime(path)
    if _CATALOG_CACHE['mtime'] == mtime:
        return _CATALOG_CACHE['names']
    try:
        data = json.load(open(path, encoding='utf-8'))
    except Exception:
        return ()
    names = []
    by_name = {}
    for row in data.get('skills') or ():
        name = (row.get('name_zh') or '').strip()
        if not _valid_catalog_name(name):
            continue
        # 卡牌衍生技能（cardskill：杀/闪/桃/酒/装备特效…）是牌名，不是武将技能：
        # 提示里出现它们时应走卡牌提示分类，不能判成“发动技能”。
        if 'cardskill' in (row.get('effects') or ()):
            continue
        if not is_character_skill_name(name):
            continue
        if name not in by_name:
            names.append(name)
            by_name[name] = row
    _CATALOG_CACHE.update({'mtime': mtime, 'names': tuple(names),
                           'by_name': by_name})
    return _CATALOG_CACHE['names']


def catalog_skill(name):
    catalog_names()
    return _CATALOG_CACHE['by_name'].get(name)


_DEFAULT_CANDIDATES = []


def _default_candidates():
    """内置词典 + 全量 i18n 技能名（只构建一次）。"""
    if _DEFAULT_CANDIDATES:
        return _DEFAULT_CANDIDATES
    seen = set()
    for rule in SKILL_RULES:
        if rule['skill'] not in seen:
            seen.add(rule['skill'])
            _DEFAULT_CANDIDATES.append(rule['skill'])
    for name in catalog_names():
        if name not in seen:
            seen.add(name)
            _DEFAULT_CANDIDATES.append(name)
    return _DEFAULT_CANDIDATES


def _candidate_skills(skill_names):
    requested = list(dict.fromkeys(skill_names or ()))
    if not requested:
        return list(_default_candidates())
    seen = set(requested)
    merged = list(requested)
    for name in _default_candidates():
        if name not in seen:
            seen.add(name)
            merged.append(name)
    return merged


def parse_prompt(text, *, buttons=(), skill_names=None, badge_skill=None):
    """解析一条提示文本；返回结构化结果（不猜：无法匹配时 kind=UNKNOWN）。"""
    raw = text or ''
    norm = normalize(raw)
    base = {'prompt_text': raw, 'normalized': norm, 'options': _options(buttons),
            'timing': None, 'cost_type': None, 'target': None,
            'conversion': None, 'skill': None, 'skill_type': None,
            'kind': 'UNKNOWN', 'status': 'UNKNOWN',
            'prompt_match': {'rule': None, 'score': 0.0}, 'reason': None}
    if not norm:
        base['reason'] = 'NO_PROMPT_TEXT'
        return base

    # 1) 技能提示：技能名（词典 + 场上已知技能）→ 模板相似度补全
    best = None
    fuzzy_names = set(skill_names or ())
    fuzzy_names.update(rule['skill'] for rule in SKILL_RULES)
    candidates = _candidate_skills(skill_names)
    all_names = {name for name in candidates if name and len(name) >= 2}
    # 精确命中：在提示文本里按 2~8 字窗口查字典（O(len(norm)) 次字典查找），
    # 避免 3000+ 技能名逐个 in 检查。
    exact_hits = []
    for length in range(2, 9):
        if length > len(norm):
            break
        for start in range(len(norm) - length + 1):
            token = norm[start:start + length]
            if token in all_names and token not in exact_hits:
                exact_hits.append(token)
    scored = [(name, 1.0) for name in exact_hits]
    for name in dict.fromkeys(skill_names or ()):
        if name and len(name) == 1 and name in norm and name not in [item[0] for item in scored]:
            scored.append((name, 1.0))
    for skill in candidates:
        if not skill or len(skill) < 2 or skill in exact_hits:
            continue
        if skill not in fuzzy_names:
            continue
        fuzzy_score = _skill_name_score(norm, skill, fuzzy=True)
        if fuzzy_score:
            scored.append((skill, fuzzy_score))
    scored = list(dict.fromkeys(scored))
    for skill, name_score in scored:
        if not name_score:
            continue
        rule = next((item for item in SKILL_RULES
                     if item['skill'] == skill), None)
        canonical = rule['canonical'] if rule else skill
        template_score = _template_score(norm, canonical)
        score = round(0.65 * name_score + 0.35 * template_score, 3)
        position = norm.find(skill)
        if position <= 6:
            score = round(min(1.0, score + 0.15), 3)   # 技能名在提示前段
        elif position >= 12:
            score = round(max(0.0, score - 0.05), 3)   # 句中顺带提及（如牌名）
        if best is None or score > best[0]:
            best = (score, skill, rule, name_score, template_score)
    if best:
        score, skill, rule, name_score, template_score = best
        if score >= 0.5:
            base.update(kind='SKILL', skill=skill,
                        timing=(rule or {}).get('timing') or _detect_timing(norm),
                        cost_type=(rule or {}).get('cost_type') or _detect_cost(norm),
                        target=(rule or {}).get('target') or _detect_target(norm),
                        conversion=((rule or {}).get('conversion')
                                    or _detect_conversion(norm)))
            # 完整度：技能名精确 + 模板较高 → 完整；否则算残缺（CANDIDATE）。
            # 全量注入的技能没有专用词典条目时，用通用句式判完整度：
            # “是否发动X/你可以发动X” + 时机/费用/转化/目标任一即可判。
            if rule is None:
                complete = (name_score >= 0.999
                            and bool(base['timing'] or base['conversion']
                                     or base['cost_type'] or base['target']))
            else:
                complete = (name_score >= 0.999 and template_score >= 0.6
                            and (base['timing'] or base['conversion']
                                 or base['cost_type'] or base['target']))
            if not complete:
                complete = (name_score >= 0.999 and template_score >= 0.45
                            and badge_skill == skill
                            and bool(base['options']))
            base['prompt_match'] = {
                'rule': 'SKILL_DICTIONARY' if rule else 'SKILL_NAME_ONLY',
                'score': score, 'skill_score': name_score,
                'template_score': template_score,
                'complete': bool(complete)}
            entry = catalog_skill(skill)
            if entry is not None:
                base['prompt_match']['catalog_type'] = entry.get('type')
                base['prompt_match']['package'] = entry.get('package')
                if not base['skill_type']:
                    base['skill_type'] = entry.get('type')
                if entry.get('type') == 'TRANSFORM' and not base['conversion']:
                    base['conversion'] = _detect_conversion(norm)
            base['status'] = 'CONFIRMED' if complete else 'CANDIDATE'
            if not complete:
                base['reason'] = '提示残缺/截断（技能名可唯一匹配，需连续两帧确认）'
            if badge_skill and badge_skill != skill:
                base['status'] = 'CANDIDATE'
                base['prompt_match']['conflict'] = {'badge': badge_skill,
                                                   'prompt': skill}
                base['reason'] = '提示技能名与画面技能徽标不一致（不采信单方）'
            return base

    # 2) 无技能名的操作提示（弃牌/选目标/响应/无懈/换牌/出牌阶段）
    for rule in PROMPT_RULES:
        found = _first_match(rule['patterns'], norm)
        if found:
            base.update(kind='CARD_PROMPT', timing='SELECT',
                        cost_type=rule.get('cost_type'),
                        target=_detect_target(norm),
                        prompt_match={'rule': 'PROMPT_DICTIONARY',
                                      'score': round(0.9, 3),
                                      'pattern': found.group(0)})
            base['status'] = 'PROMPT'
            base['prompt_class'] = rule['kind']
            if rule['kind'] == 'RESPONSE_CARD' and found.groups():
                wanted = [group for group in found.groups()
                          if group and not group.isdigit() and group not in ('一',)]
                base['response_card'] = wanted[0] if wanted else None
            return base

    # 3) 技能式提示但没有技能名（描述/提示被截断）：给出时机与费用，不猜技能
    timing = _detect_timing(norm)
    cost = _detect_cost(norm)
    if timing in ('ACTIVATE', 'ASK', 'SELECT') and (cost or '将' in norm
                                                    or '转移' in norm):
        base.update(kind='CARD_PROMPT', timing=timing, cost_type=cost,
                    target=_detect_target(norm),
                    conversion=_detect_conversion(norm),
                    prompt_match={'rule': 'PROMPT_SKILL_LIKE',
                                  'score': 0.55})
        base['status'] = 'PROMPT'
        base['prompt_class'] = 'SKILL_LIKE'
        base['reason'] = '技能式提示但未出现可判定的技能名（不猜技能）'
        return base

    # 4) 装备/防具/坐骑说明（不是技能请求，单独分类，避免误判成技能）
    if any(word in norm for word in ('武器', '防具', '坐骑', '装备')):
        base.update(kind='CARD_PROMPT', timing=None, cost_type=None,
                    target=None, prompt_class='ITEM_DESCRIPTION',
                    prompt_match={'rule': 'ITEM_DESCRIPTION', 'score': 0.5})
        base['status'] = 'PROMPT'
        base['reason'] = '装备/防具说明文字（不是技能请求）'
        return base

    # 5) 无匹配：UNKNOWN + 原因（不猜技能）
    base['reason'] = 'NO_DICTIONARY_MATCH'
    base['prompt_match'] = {'rule': None, 'score': 0.0,
                            'closest': _closest_skill(norm, skill_names)}
    return base


def _closest_skill(norm, skill_names):
    """仅作为审计线索：给出最接近的技能名，但不据此判定技能。"""
    best = None
    for skill in _candidate_skills(skill_names):
        if not skill or len(skill) < 2:
            continue
        score = _skill_name_score(norm, skill)
        if score and (best is None or score > best[1]):
            best = (skill, round(score, 3))
    return best

# ---- 描述式技能提示（按关键词组合/描述相似度，不逐技能硬编码） --------
# 每条模板只描述“效果语义”（关键词组合），命中的技能靠“候选技能描述相似度”
# 决定；候选来自场上角色技能表（含横幅识别出的变体技能）。
DESCRIPTION_SIGNATURES = [
    {'name': 'LOSE_HP_DISTANCE_SLASH',
     'all': (('失去',), ('体力',)),
     'any': (('距离', '减少'), ('多使用', '多侠用', '多使用', '张杀', '杀')),
     'fields': {'cost_type': 'HP', 'duration': 'TURN',
                'distance': '-X', 'multi_slash': True}},
    {'name': 'VIEW_AS', 'all': (('将',), ('当',)),
     'fields': {'conversion': True}},
    {'name': 'TRANSFER', 'all': (('转移',),),
     'fields': {'target': 'TRANSFER'}},
    {'name': 'JUDGE_REPLACE', 'all': (('判定',), ('替换', '代替')),
     'fields': {'cost_type': 'CARD'}},
    {'name': 'LOSE_HP', 'all': (('失去',), ('体力',)),
     'fields': {'cost_type': 'HP'}},
]


def _bigrams(text):
    return {text[index:index + 2] for index in range(len(text) - 1)}


def description_signature(norm):
    """从提示文本抽“效果签名”（关键词组合），返回匹配的模板列表。"""
    matched = []
    for template in DESCRIPTION_SIGNATURES:
        if not all(any(word in norm for word in group)
                   for group in template['all']):
            continue
        if template.get('any') and not all(
                any(word in norm for word in group) for group in template['any']):
            continue
        matched.append(template)
    # 更具体的签名优先（LOSE_HP_DISTANCE_SLASH 先于 LOSE_HP）
    matched.sort(key=lambda item: len(item.get('any') or ()), reverse=True)
    return matched


def _character_index_rows():
    import json
    import os
    root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    path = os.path.join(root, '武将建模', '角色索引.json')
    if not os.path.isfile(path):
        return []
    if _CHAR_CACHE.get('rows') is not None:
        return _CHAR_CACHE['rows']
    try:
        data = json.load(open(path, encoding='utf-8'))
    except Exception:
        return []
    rows = data.get('characters') or []
    _CHAR_CACHE['rows'] = rows
    return rows


_CHAR_CACHE = {'rows': None, 'skills': {}}


def character_skill_data(template_id):
    """角色模板 → 技能 [{name, source_text, activation_type, skill_class}]。"""
    import json
    import os
    if not template_id:
        return []
    if template_id in _CHAR_CACHE['skills']:
        return _CHAR_CACHE['skills'][template_id]
    root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    base = os.path.join(root, '武将建模', template_id)
    skills = []
    for suffix in ('.source.json', '.json'):
        path = base + suffix
        if not os.path.isfile(path):
            continue
        try:
            data = json.load(open(path, encoding='utf-8'))
        except Exception:
            continue
        for item in data.get('skills') or ():
            name = item.get('name')
            if not name:
                continue
            skills.append({
                'name': name,
                'source_text': item.get('source_text') or item.get('description') or '',
                'activation_type': item.get('activation_type') or '',
                'skill_class': item.get('skill_class') or '',
            })
        if skills:
            break
    _CHAR_CACHE['skills'][template_id] = skills
    return skills


def _catalog_description(name):
    catalog_names()
    entry = _CATALOG_CACHE['by_name'].get(name)
    return (entry or {}).get('description') or ''


def is_passive_skill(name, activation_type='', skill_class=''):
    """被动/锁定/强制触发技：能看到名字，但不该产生“发动技能”事件。"""
    activation = (activation_type or '').upper()
    klass = (skill_class or '').upper()
    if activation in ('TRIGGERED_MANDATORY', 'PASSIVE_MODIFIER', 'LOCKED',
                      'TRIGGERED_AUTO'):
        return True
    if klass in ('LOCKED', 'PASSIVE', 'PASSIVE_MODIFIER'):
        return True
    entry = catalog_skill(name) or {}
    if entry.get('type') in ('LOCKED',):
        return True
    return False


def match_description_prompt(text, candidates):
    """把“描述式提示”匹配到候选技能（按描述 bigram 相似度 + 效果签名）。

    candidates: [{name, source_text, actor, activation_type, skill_class}]
    返回 {skill, actor, score, signature, fields, ...} 或 None；不猜：
    相似度不足返回 None。
    """
    norm = normalize(text)
    if len(norm) < 6 or not candidates:
        return None
    prompt_bigrams = _bigrams(norm)
    signatures = description_signature(norm)
    signature_names = {item['name'] for item in signatures}
    best = None
    for candidate in candidates:
        name = candidate.get('name')
        if not name:
            continue
        source = candidate.get('source_text') or _catalog_description(name)
        norm_source = normalize(source)
        if len(norm_source) < 6:
            continue
        source_bigrams = _bigrams(norm_source)
        jaccard = len(prompt_bigrams & source_bigrams) / max(
            1, len(prompt_bigrams | source_bigrams))
        source_signatures = {item['name'] for item in
                             description_signature(norm_source)}
        signature_hit = bool(signature_names & source_signatures)
        score = jaccard + (0.08 if signature_hit else 0.0)
        if jaccard < 0.12 and not signature_hit:
            continue
        fields = {}
        if signature_hit:
            for template in signatures:
                if template['name'] in source_signatures:
                    fields.update(template.get('fields') or {})
        shared = sorted(signature_names & source_signatures,
                        key=lambda sig: (
                            0 if any(item['name'] == sig and item.get('any')
                                     for item in DESCRIPTION_SIGNATURES) else 1,
                            -len(sig)))
        if best is None or score > best[0]:
            best = (score, candidate, jaccard, signature_hit, fields, shared)
    if best is None or best[0] < 0.15:
        return None
    score, candidate, jaccard, signature_hit, fields, shared = best
    return {
        'skill': candidate.get('name'),
        'actor': candidate.get('actor'),
        'score': round(score, 4),
        'jaccard': round(jaccard, 4),
        'signature': shared[0] if shared else None,
        'signature_hit': signature_hit,
        'fields': fields,
        'source_text': candidate.get('source_text') or '',
        'activation_type': candidate.get('activation_type') or '',
        'skill_class': candidate.get('skill_class') or '',
        'prompt_text': text,
    }


# ---- 技能名横幅（death_prompt / 技能名区域） --------------------------
_BANNER_NOISE = ('礼盒', '招募', '身份', '邀请', '游戏', '三国杀', '报名')


def parse_skill_banner(text, extra_names=(), fuzzy_names=None):
    """从横幅 OCR 文本中解析技能名（精确优先，容忍 1 字 OCR 错）。

    fuzzy 只对 fuzzy_names（默认 extra_names；再默认不做模糊）开放——全量
    3000+ 技能名做 1 字容错会撞出一堆两字技能，不能全量模糊。

    返回 {'raw_text', 'normalized', 'skills': [名字...], 'fuzzy': [..]}。
    """
    raw = text or ''
    norm = normalize(raw)
    if not norm:
        return {'raw_text': raw, 'normalized': '', 'skills': [], 'fuzzy': []}
    names = list(dict.fromkeys(list(extra_names) + list(catalog_names())))
    names = [name for name in names if name and len(name) >= 2]
    found = []
    for name in sorted(names, key=len, reverse=True):
        if name in norm and name not in found:
            found.append(name)
    fuzzy = []
    if fuzzy_names:
        allowed = [name for name in dict.fromkeys(fuzzy_names)
                   if name and len(name) >= 2]
        for name in allowed:
            if name in found:
                continue
            length = len(name)
            if length < 2 or length > 4 or len(norm) > 14:
                continue
            for start in range(0, len(norm) - length + 1):
                window = norm[start:start + length]
                same = sum(1 for left, right in zip(name, window) if left == right)
                if same >= length - 1:
                    if name not in fuzzy:
                        fuzzy.append(name)
                    break
    return {'raw_text': raw, 'normalized': norm, 'skills': found,
            'fuzzy': fuzzy}


# ---- 变体识别（横幅技能集合 → 同名武将的哪个版本） --------------------
def identify_variant(board_id, board_name, banner_skills):
    """横幅技能集合比当前武将多出技能 → 在同名武将里找匹配版本。

    例：当前 神话/风/魏延（只有狂骨），横幅出现 狂骨+奇谋 → 界限/风界/界魏延。
    """
    if not banner_skills or not board_id or not board_name:
        return None
    banner = set(banner_skills)
    base_skills = {item['name'] for item in character_skill_data(board_id)}
    rows = _character_index_rows()
    best = None
    for row in rows:
        template = row.get('template_id')
        name = row.get('name') or ''
        if not template or template == board_id:
            continue
        if not (name == board_name or name.endswith(board_name)
                or board_name.endswith(name)):
            continue
        skills = {item['name']: item for item in character_skill_data(template)}
        if not skills:
            continue
        covered = skills.keys() & banner
        if len(covered) != len(skills):
            continue
        score = len(covered) * 2 + len(skills)
        if len(skills) <= len(base_skills):
            continue
        if best is None or score > best[0]:
            best = (score, row, skills)
    if best is None:
        return None
    _score, row, skills = best
    return {'template_id': row['template_id'], 'name': row.get('name'),
            'variant': True,
            'skills': [dict(item, passive=is_passive_skill(
                item['name'], item.get('activation_type'),
                item.get('skill_class')))
                for item in character_skill_data(row['template_id'])]}

# ---- 转化技关系（task-33 补充：赵云龙胆“杀当闪/闪当杀”） --------------
_FONT_TAG_RE = re.compile(r'<[^>]+>')
_CONV_CLAUSE_SPLIT = re.compile(r'[、，,；;。\n]|或(?=将|【)')
_COPY_VERBS = ('使用', '打出', '当', '视为')


def _clean_conversion_text(text):
    text = _FONT_TAG_RE.sub('', text or '')
    text = text.replace('【', '').replace('】', '')
    # i18n 里的花色符号 → 中文牌类（方块牌/红桃牌/黑桃牌/梅花牌）
    for symbol, label in (('♦', '方块'), ('♥', '红桃'),
                          ('♠', '黑桃'), ('♣', '梅花')):
        text = text.replace(symbol, label)
    return text


def _is_card_like(name):
    """材料/视为牌必须是牌名、牌类词或“X牌”。"""
    if not name or len(name) > 6:
        return False
    if name in ('方块牌', '红色牌', '黑色牌', '红桃牌', '黑桃牌', '梅花牌',
                '基本牌', '锦囊牌', '装备牌', '手牌', '任意牌'):
        return True
    if name.endswith('牌'):
        return True
    try:
        from 世界模型.card_models import registry
        return name in registry()
    except Exception:
        return False


def _material_spec(raw):
    """把“一张红色牌/方块牌/杀”等材料描述规范化。"""
    raw = (raw or '').strip(' 的')
    for prefix in ('将', '一张', '任意张', '任意'):
        if raw.startswith(prefix):
            raw = raw[len(prefix):]
    raw = raw.strip(' 的')
    return raw or None


def parse_conversion_relations(text):
    """从技能描述解析“材料 → 视为/当作 牌”关系（可多组）。

    例：你可以将一张【杀】当【闪】、【闪】当【杀】使用或打出。
      → [{'materials':['杀'],'as':'闪'}, {'materials':['闪'],'as':'杀'}]
    """
    cleaned = _clean_conversion_text(text)
    if not cleaned or ('当' not in cleaned and '视为' not in cleaned):
        return []
    relations = []
    for clause in _CONV_CLAUSE_SPLIT.split(cleaned):
        clause = clause.strip()
        if not clause:
            continue
        found = re.search(r'(?:当作|视为|当)', clause)
        if not found:
            continue
        left = clause[:found.start()]
        right = clause[found.end():]
        # 去掉“你可以将/将一张”等前缀，只留材料描述
        if '将' in left:
            left = left.split('将')[-1]
        left = _material_spec(left)
        right = re.split(r'使用|打出|，|。|$', right)[0].strip()
        right = right.replace('普通', '').strip()
        material = _material_spec(left)
        virtual = _material_spec(right)
        if not material or not virtual:
            continue
        if not (_is_card_like(material) and _is_card_like(virtual)):
            continue
        relation = {'materials': [material], 'as': virtual}
        if relation not in relations:
            relations.append(relation)
    return relations


def conversion_map_for_template(template_id):
    """角色模板 → {技能名: [{'materials':[...], 'as':...}]}（仅转化技）。"""
    result = {}
    for item in character_skill_data(template_id):
        name = item.get('name')
        if not name:
            continue
        relations = parse_conversion_relations(item.get('source_text') or '')
        if not relations:
            entry = catalog_skill(name) or {}
            relations = parse_conversion_relations(entry.get('description') or '')
        if relations:
            result[name] = relations
    return result


def conversion_map_for_skills(skill_names):
    """技能名列表（来自技能名横幅等）→ 转化关系表。"""
    result = {}
    for name in dict.fromkeys(skill_names or ()):
        if not name:
            continue
        entry = catalog_skill(name) or {}
        relations = parse_conversion_relations(entry.get('description') or '')
        if not relations:
            continue
        result[name] = relations
    return result


def acceptable_cards(needed, conversion_map):
    """响应要求的牌 + 可用转化（如 need=闪 + 龙胆 → 杀 as 闪）。"""
    acceptable = []
    if needed:
        acceptable.append({'name': needed})
    seen = set()
    for skill, relations in (conversion_map or {}).items():
        for relation in relations or ():
            if relation.get('as') != needed:
                continue
            for material in relation.get('materials') or ():
                if not material:
                    continue
                item = ({'name': material} if material not in (
                    '方块牌', '红色牌', '黑色牌', '红桃牌', '黑桃牌',
                    '梅花牌', '基本牌', '锦囊牌', '装备牌', '手牌')
                        else {'spec': material})
                item['via'] = skill
                key = (item.get('name'), item.get('spec'), skill)
                if key in seen:
                    continue
                seen.add(key)
                acceptable.append(item)
    return acceptable

