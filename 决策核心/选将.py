# -*- coding: utf-8 -*-
"""选将：框内相对评估（计算分 + 连招 + 角色覆盖 + 座位适配）。

不依赖账号持有、不依赖梯队先验：输入任意 2–10 个武将名，输出框内最优两将。
"""
from __future__ import annotations

import difflib
import re
from itertools import combinations

from .评分 import (POSITION_COEFF, SYNERGY_MARGIN, combo_bonus_pair,
                   general_names, general_profile, prior_score, tier_of,
                   total_score)

VERSION = '1.0.0'

# 常见输入别名（按实际 IR 名修正；只做明确、不改变武将的映射）
ALIASES = {
    '苏菲': '苏飞',
    '极貂婵': '极貂蝉',
    '貂婵': '貂蝉',
    '界貂婵': '界貂蝉',
}

_SEPARATORS = re.compile(r'[,，、;；\s]+')
_CLEAN = re.compile(r'[\[\]【】()（）<>《》"\'“”\s]+')
_ANNOTATION = re.compile(r'^(?:T\d+|\d+号位)[:：]?|(?:T\d+|\d+号位)$', re.I)


def _clean(raw):
    cleaned = _CLEAN.sub('', str(raw or ''))
    return _ANNOTATION.sub('', cleaned)


def _split_names(names):
    if isinstance(names, str):
        return [part for part in _SEPARATORS.split(names) if part.strip()]
    return [str(part) for part in names or () if str(part).strip()]


def _resolve(name, available):
    cleaned = _clean(name)
    if cleaned in available:
        return cleaned
    alias = ALIASES.get(cleaned)
    if alias in available:
        return alias
    return None


def _suggest(name, available):
    cleaned = _clean(name)
    if not cleaned:
        return []
    return difflib.get_close_matches(cleaned, list(available), n=3, cutoff=0.45)


def _seat_fit(profile, seat):
    """座位适配（小数，不改变规则）：1 号先手压制，4 号抗压/辅助，2/3 均衡。"""
    comp = profile['components']
    skills = profile['skills']
    own = sum(1 for skill in skills if skill.get('scope') == 'own_turn')
    out = sum(1 for skill in skills if skill.get('scope') in ('out_of_turn', 'both'))
    if seat == 1:
        return round(0.15 * comp['offense'] + 0.08 * comp['tempo'] + 0.03 * own, 3)
    if seat == 4:
        return round(0.15 * comp['support'] + 0.15 * comp['survive'] + 0.03 * out, 3)
    return round(0.08 * comp['control'] + 0.08 * comp['support'], 3)


def _specific_cards(profile):
    return [card['card'] for card in profile.get('key_cards') or ()
            if card['card'] not in ('杀', '闪', '桃', '酒')]


def _synergy(left, right):
    """只用于分差 ≤ margin 的 tie-break：可解释的互补项，封顶 0.3。"""
    a, b = left['components'], right['components']
    bonus = 0.0
    reasons = []
    if a['offense'] >= 1.0 and b['support'] >= 0.8:
        bonus += 0.15
        reasons.append(f"{left['general']}输出×{right['general']}辅助")
    if b['offense'] >= 1.0 and a['support'] >= 0.8:
        bonus += 0.15
        reasons.append(f"{right['general']}输出×{left['general']}辅助")
    if a['control'] >= 0.8 and b['offense'] >= 1.0:
        bonus += 0.10
        reasons.append(f"{left['general']}控制×{right['general']}输出")
    if b['control'] >= 0.8 and a['offense'] >= 1.0:
        bonus += 0.10
        reasons.append(f"{right['general']}控制×{left['general']}输出")
    return round(min(0.30, bonus), 3), reasons


def _coverage_bonus(left, right):
    """组合角色覆盖：至少一个有输出，至少一个有辅助/干扰。"""
    a = left['components']
    b = right['components']
    damage = max(a.get('offense', 0.0), b.get('offense', 0.0)) >= 0.8
    utility = max(a.get('support', 0.0) + a.get('control', 0.0),
                  b.get('support', 0.0) + b.get('control', 0.0)) >= 0.8
    if damage and utility:
        return 0.5, '有输出 + 有辅助/干扰'
    if not damage:
        return -0.5, '两人都缺输出'
    return -0.2, '两人都偏纯输出'


def _pair_strength(left, right):
    """双强 + 连招 + 角色覆盖 + 座位适配；不用梯队先验。"""
    combo, reasons = combo_bonus_pair(left['general'], right['general'])
    coverage, coverage_reason = _coverage_bonus(left, right)
    dependency = 0.08 * min(3, len(_specific_cards(left)) + len(_specific_cards(right)))
    options = []
    for seats in ((1, 4), (4, 1), (2, 3), (3, 2)):
        fit = _seat_fit(left, seats[0]) + _seat_fit(right, seats[1])
        score = (total_score(left['components'], seats[0]) +
                 total_score(right['components'], seats[1]) +
                 combo + coverage + fit - dependency)
        options.append((round(score, 3), seats, round(fit, 3)))
    (strength, seats, fit) = max(options, key=lambda item: item[0])
    return {
        'strength': strength, 'seats': list(seats), 'seat_fit': fit,
        'combo_bonus': combo, 'combo_reasons': reasons,
        'coverage_bonus': coverage, 'coverage_reason': coverage_reason,
        'dependency_penalty': round(dependency, 3),
    }


def evaluate_box(names):
    """评估一个 10 框（或任意 2–10 个名字）。

    支持：
    - 列表或一个用空格/逗号/顿号/分号分隔的字符串；
    - 重复名字自动去重；
    - 缺 IR / 错别字返回 missing + 候选建议，不崩溃。
    """
    available = set(general_names())
    requested = _split_names(names)
    missing = []
    missing_detail = []
    duplicates = []
    profiles = []
    seen = set()
    for raw in requested:
        cleaned = _clean(raw)
        if not cleaned:
            continue
        canonical = _resolve(cleaned, available)
        if canonical is None:
            missing.append(str(raw).strip())
            missing_detail.append({'input': str(raw).strip(),
                                   'suggestions': _suggest(cleaned, available)})
            continue
        if canonical in seen:
            duplicates.append(canonical)
            continue
        seen.add(canonical)
        profiles.append(general_profile(canonical))

    rows = []
    for profile in profiles:
        per_seat = {seat: total_score(profile['components'], seat)
                    for seat in POSITION_COEFF}
        fit_seat = max(POSITION_COEFF, key=lambda seat: _seat_fit(profile, seat))
        rows.append({
            'general': profile['general'],
            'tier': tier_of(profile['general']),
            'score': per_seat[fit_seat],
            'prior_score': prior_score(profile['components'], profile['general'], fit_seat),
            'best_seat': fit_seat,
            'seat_fit': _seat_fit(profile, fit_seat),
            'per_seat': per_seat,
            'components': profile['components'],
            'key_cards': profile['key_cards'],
            'text_fallback_skills': profile['text_fallback_skills'],
        })

    if len(profiles) < 2:
        return {
            'generals': rows, 'best': None, 'alternatives': [],
            'missing': missing, 'missing_detail': missing_detail,
            'duplicates': duplicates,
            'error': '至少需要 2 个可评分武将（当前 %d 个）' % len(profiles),
            'synergy_margin': SYNERGY_MARGIN, 'pool_size': len(available),
        }

    pairs = []
    for left, right in combinations(profiles, 2):
        info = _pair_strength(left, right)
        synergy, reasons = _synergy(left, right)
        pairs.append({
            'a': left['general'], 'b': right['general'],
            'score_a': total_score(left['components']),
            'score_b': total_score(right['components']),
            **info,
            'synergy': synergy, 'synergy_reasons': reasons,
        })
    pairs.sort(key=lambda row: (-row['strength'], row['a'], row['b']))

    best = pairs[0]
    # 双强优先：直接取强度最高；连招/覆盖已经计入强度，联动只作解释。
    chosen = dict(best, decided_by='strength')

    alternatives = [row for row in pairs
                    if (row['a'], row['b']) != (chosen['a'], chosen['b'])][:9]
    return {
        'generals': rows,
        'best': chosen,
        'alternatives': alternatives,
        'missing': missing,
        'missing_detail': missing_detail,
        'duplicates': duplicates,
        'synergy_margin': SYNERGY_MARGIN,
        'pool_size': len(available),
        'version': VERSION,
    }


def recommend(names, top=5):
    """稳定 API：带版本、top 列表和告警，供 CLI/网页/实机调用。"""
    result = evaluate_box(names)
    best = result.get('best')
    alternatives = result.get('alternatives') or []
    result['top'] = ([best] if best else []) + alternatives[:max(0, top - 1)]
    result['version'] = VERSION
    return result


def health_check():
    """正式使用前的自检：数据、分数、已知用例、性能。"""
    import time

    names = general_names()
    profiles = [general_profile(name) for name in names]
    zero = [profile['general'] for profile in profiles
            if total_score(profile['components']) <= 0.0]
    combo = recommend('极貂蝉 志徐氏 极孙尚香 志孙权 谋诸葛亮 神吕布 '
                      '极刘备 华佗 界黄盖 界张角')
    weak = recommend('刘禅 苏飞 凌统 刘焉 刘琦 刘表 华佗 界黄盖 界张角 界张辽')
    alias = recommend('苏菲 极貂婵 刘禅 刘焉')
    missing = recommend('极貂蝉 谋小乔')
    started = time.perf_counter()
    for _ in range(20):
        recommend('极貂蝉 志徐氏 极孙尚香 志孙权 谋诸葛亮 神吕布 '
                  '极刘备 华佗 界黄盖 界张角')
    elapsed_ms = (time.perf_counter() - started) * 1000 / 20
    return {
        'version': VERSION,
        'generals': len(names),
        'profiles': len(profiles),
        'zero_scores': zero,
        'known_combo': [combo['best']['a'], combo['best']['b'],
                        combo['best']['strength'],
                        combo['best']['combo_bonus']],
        'known_weak': [weak['best']['a'], weak['best']['b'],
                       weak['best']['strength'],
                       weak['best']['combo_bonus']],
        'alias_ok': {row['general'] for row in alias['generals']} == {'极貂蝉', '刘禅', '苏飞', '刘焉'},
        'missing_ok': missing['missing'] == ['谋小乔'] and missing['best'] is None,
        'elapsed_ms': round(elapsed_ms, 1),
        'ok': (len(names) == 351 and not zero
               and combo['best'] is not None
               and {combo['best']['a'], combo['best']['b']} == {'极貂蝉', '志徐氏'}
               and {weak['best']['a'], weak['best']['b']} == {'刘禅', '刘焉'}
               and missing['missing'] == ['谋小乔']
               and {row['general'] for row in alias['generals']} ==
               {'极貂蝉', '刘禅', '苏飞', '刘焉'}
               and elapsed_ms < 100),
    }
