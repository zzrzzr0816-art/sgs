# -*- coding: utf-8 -*-
"""命令行入口：

    python -m 决策核心 profile 志张角
    python -m 决策核心 audit
    python -m 决策核心 all --out 输出报告/武将技能画像_重建_v1
    python -m 决策核心 draft 界黄盖 华佗 ... --json
"""
from __future__ import annotations

import argparse
import csv
import json
from pathlib import Path

from .评分 import (CONTROL_CAP, CONTROL_K, CONTROL_MODE, POSITION_COEFF,
                   MECHANICS, all_profiles, general_names, general_profile,
                   prior_score, tier_of, total_score)

DIM_NAMES = {'offense': '输出', 'control': '干扰', 'support': '辅助',
             'resource': '资源', 'survive': '生存', 'tempo': '节奏',
             'cost': '费用'}
DIM_SHORT = {'offense': '进', 'control': '干', 'support': '辅',
             'resource': '资', 'survive': '生', 'tempo': '节', 'cost': '费'}
SCOPE_LABEL = {'own_turn': '回合内', 'out_of_turn': '回合外',
               'both': '回合外', 'any': ''}


def _scope_prefix(skill):
    label = SCOPE_LABEL.get(skill.get('scope'), '')
    return (label + '/') if label else ''


def _effects_text(rows):
    parts = []
    for row in rows or ():
        dims = ''.join(f'{DIM_SHORT[key]}{value:+.2f}'
                       for key, value in row['contribution'].items()
                       if abs(value) >= 0.005)
        parts.append(f"{MECHANICS.get(row['type'], row['type'])}×{row['resolved']}{dims}")
    return '；'.join(parts) or '-'


KIND_LABEL = {'active': '主动', 'triggered': '触发', 'locked': '锁定',
              'passive': '被动', 'awakening': '觉醒', 'limited': '限定'}


def _analysis_lines(profile, raw=False):
    comp = profile['components']
    lines = [f"### {profile['general']}（T{profile['tier']} / 计算分 {total_score(comp)}）", '']
    lines.append(f"- 定位：{_role(comp)}；机制：{'、'.join(profile['mechanics']) or '-'}")
    lines.append(f"- 解析置信度：{_confidence(profile)}")
    lines.append(f"- 胜利方式：{_win_condition(profile)}")
    lines.append(f"- 核心循环：{_core_loop(profile)}")
    lines.append(f"- 搭档需求：{_partner_text(profile)}")
    lines.append(f"- 风险/短板：{_risk_text(profile)}")
    if profile['combos']:
        lines.append(f"- 打法/组合：{'；'.join(profile['combos'])}")
    cards = '、'.join(card['card'] for card in profile['key_cards']) \
        or '、'.join(profile['card_types']) or '-'
    lines.append(f"- 关键牌：{cards}")
    axis_names = {'offense': '输出', 'control': '干扰', 'support': '辅助',
                  'resource': '资源', 'survive': '生存', 'tempo': '节奏'}
    ordered = sorted(axis_names, key=lambda key: -comp.get(key, 0.0))
    strong = [axis_names[key] for key in ordered[:2] if comp.get(key, 0.0) > 0.05]
    weak = [axis_names[key] for key in ordered[2:]
            if comp.get(key, 0.0) <= 0.05]
    lines.append(f"- 强项：{'、'.join(strong) or '-'}；弱项：{'、'.join(weak) or '无'}")
    bonus = profile.get('combo_bonus') or {}
    if bonus:
        lines.append(f"- 组合加成：{_effects_text([{'type': '组合', 'resolved': 1.0, 'contribution': bonus}])}")
    lines.append('- 技能：')
    for index, skill in enumerate(profile['skills'], 1):
        scope = SCOPE_LABEL.get(skill['scope'], '—') or '—'
        kind = KIND_LABEL.get(skill['kind'], skill['kind'])
        limit = skill['limit'] or '—'
        lines.append(f"  {index}) {skill['name']}（{kind}，{scope}；{limit}；{skill['source']}）")
        lines.append(f"     机制：{'、'.join(skill['mechanics']) or '-'}")
        lines.append(f"     效果：{_effects_text(skill['effect_values'])}")
        if skill.get('modes'):
            modes = '、'.join(f"{mode['id']}({mode['value']})"
                              for mode in skill['modes'])
            lines.append(f"     模式：{modes}；采用 {skill.get('chosen_mode')}")
        for option in skill['options']:
            lines.append(f"     - 选项{option['id']}：{option['raw'][:60]}"
                         f" → {_effects_text(option['effects'])}")
        if raw:
            lines.append(f"     原文：{skill['raw']}")
    if profile['text_fallback_skills']:
        lines.append(f"- 文本兜底：{'、'.join(profile['text_fallback_skills'])}")
    if profile['unknown_effects']:
        lines.append(f"- 未识别效果：{'、'.join(profile['unknown_effects'])}")
    lines.append('')
    return lines


def _role(components):
    dims = sorted(('offense', 'control', 'support', 'resource', 'survive', 'tempo'),
                  key=lambda key: -components.get(key, 0.0))
    picked = [DIM_NAMES[key] for key in dims if components.get(key, 0.0) > 0.01][:2]
    return '/'.join(picked) or '-'


def _win_condition(profile):
    tags = set(profile.get('tags') or ())
    mech = set(profile.get('mechanics') or ())
    comp = profile['components']
    if '酒' in tags and '多结算' in tags:
        return '酒杀多结算：靠酒+额外结算，一回合多次高伤'
    if '酒' in tags and ('多刀' in tags or '强中' in tags):
        return '酒杀+强中/多刀：上酒后连续酒杀，强中确保命中'
    if '强中' in tags and ('多刀' in tags or '多结算' in tags):
        return '强中+多刀/多结算：先让防御牌无效，再连续命中'
    if '抢牌' in tags and '加伤' in tags:
        return '抢牌+加伤：先抢闪/关键牌，再提高后续伤害'
    if '额外回合' in tags and ('杀' in tags or '多刀' in tags):
        return '额外回合+输出：多一轮行动打爆发'
    if '卖血' in tags and '回复' in tags:
        return '卖血+回复：自损触发收益，再回复维持'
    if mech & {'弃牌干扰', '抢牌', '翻面', '跳阶段', '限制'} and comp['offense'] >= 0.5:
        return '控场后输出：先拆牌/限制，再打伤害'
    if comp['support'] >= 0.8 and '回复' in mech:
        return '团队续航/保核：回复、给牌、保护队友'
    if comp['resource'] >= 1.0:
        return '资源循环：靠摸牌/获得牌滚雪球'
    if comp['control'] >= 0.8:
        return '干扰控制：拆牌、限制、改判拖垮对手'
    return '按当前解析以' + _role(comp) + '为主'


def _core_loop(profile):
    skills = sorted(profile['skills'],
                    key=lambda skill: (0 if skill['scope'] == 'own_turn' else 1,
                                       0 if skill['kind'] in ('active', 'triggered') else 1,
                                       skill['name']))
    parts = []
    for skill in skills[:4]:
        mech = '/'.join(skill['mechanics'][:3]) or '—'
        parts.append(f"{skill['name']}（{mech}）")
    return ' → '.join(parts) or '—'


def _partner_text(profile):
    tags = set(profile.get('tags') or ())
    needs = []
    if '酒' in tags:
        needs.append('多结算/杀队友（酒杀）')
    if '多结算' in tags:
        needs.append('酒/强中/多刀队友（放大结算）')
    if '强中' in tags:
        needs.append('多刀/多结算队友（强中连杀）')
    if '抢牌' in tags:
        needs.append('加伤队友（抢牌后加伤）')
    if '加伤' in tags:
        needs.append('抢牌/多刀队友（先拆再打）')
    if '额外回合' in tags:
        needs.append('输出/多刀队友（额外回合爆发）')
    if '给牌' in tags:
        needs.append('输出/杀队友（喂牌）')
    if '回复' in tags:
        needs.append('卖血/输出队友（保核）')
    if '保护' in tags:
        needs.append('核心输出队友（转移/保护）')
    return '；'.join(needs) or '无明显连招依赖'


def _risk_text(profile):
    risks = []
    if profile.get('text_fallback_skills'):
        risks.append('纯文本兜底，解析置信度低')
    if profile.get('unknown_effects'):
        risks.append('有未识别效果')
    if not profile.get('key_cards') and not profile.get('card_types'):
        risks.append('无具体关键牌')
    limited = [skill['name'] for skill in profile['skills']
               if skill.get('limit') == 'LIMIT.ONCE_PER_GAME']
    if limited:
        risks.append('限定技（' + '、'.join(limited) + '）不能按每回合算')
    comp = profile['components']
    if comp['offense'] < 0.3 and comp['control'] < 0.5:
        risks.append('缺乏主动进攻/干扰')
    if comp['offense'] < 0.3 and comp['support'] >= 0.8:
        risks.append('自身输出低，依赖队友')
    if comp['survive'] < 0.2 and comp['support'] < 0.5:
        risks.append('防御/保护偏低')
    return '；'.join(risks) or '无明显短板（按当前解析）'


def _confidence(profile):
    if profile.get('text_fallback_skills') or profile.get('unknown_effects'):
        return '低'
    if any(skill.get('text_added') for skill in profile['skills']):
        return '中'
    if not profile.get('key_cards') and not profile.get('card_types'):
        return '中'
    return '高'
from .选将 import evaluate_box


def _print_profile(profile, full=False):
    comp = profile['components']
    score = total_score(comp)
    print(f"== {profile['general']} ==  总分 {score}  "
          f"（进 {comp['offense']} / 干 {comp['control']} / 辅 {comp['support']} / "
          f"资 {comp['resource']} / 生 {comp['survive']} / 节 {comp['tempo']} / 费 {comp['cost']}）")
    if CONTROL_MODE == 'literal':
        print(f"  干扰 = 字面 控制{comp['control']}；位置系数 {POSITION_COEFF}")
    else:
        print(f"  干扰系数 1+{CONTROL_K}×{comp['control']}；位置系数 {POSITION_COEFF}")
    print(f"  机制：{'、'.join(profile['mechanics']) or '-'}  定位：{_role(comp)}")
    if profile['combos']:
        print(f"  组合：{'；'.join(profile['combos'])}")
    for skill in profile['skills']:
        c = skill['components']
        cards = '/'.join(skill['cards']) or '/'.join(skill['card_types']) or '-'
        mech = '/'.join(skill['mechanics']) or '-'
        mech = _scope_prefix(skill) + mech
        print(f"  · {skill['name']:<8} 进{c['offense']:5.2f} 干{c['control']:5.2f} "
              f"辅{c['support']:5.2f} 资{c['resource']:5.2f}  "
              f"[{skill['source']}] 机制:{mech} 关键牌:{cards}")
        print(f"      效果：{_effects_text(skill['effect_values'])}")
        for option in skill['options']:
            print(f"      选项{option['id']}：{option['raw'][:60]}"
                  f" → {_effects_text(option['effects'])}")
        if full and skill['raw']:
            print(f"      {skill['raw']}")
    if profile['text_fallback_skills']:
        print(f"  文本兜底技能：{'、'.join(profile['text_fallback_skills'])}")
    if profile['unknown_effects']:
        print(f"  未识别效果：{'、'.join(profile['unknown_effects'])}")


def _print_draft(result):
    print('== 框内武将 ==')
    for row in sorted(result['generals'], key=lambda r: -r['score']):
        c = row['components']
        print(f"  T{row['tier']} {row['general']:<8} 总分 {row['score']:7.2f}  "
              f"进{c['offense']:.2f} 干{c['control']:.2f} 辅{c['support']:.2f}  "
              f"座位适配 {row.get('seat_fit', 0):.2f}  "
              f"关键牌 {'/'.join(k['card'] for k in row['key_cards']) or '-'}")
    if result.get('duplicates'):
        print('重复已去重：' + '、'.join(result['duplicates']))
    details = result.get('missing_detail') or []
    if details:
        print('\n缺 IR / 未识别（未评分）：')
        for item in details:
            hint = ('；候选：' + '、'.join(item['suggestions'])) if item.get('suggestions') else ''
            print(f"  - {item['input']}{hint}")
    best = result['best']
    if not best:
        print('\n' + (result.get('error') or '没有可比较的组合'))
        return
    c = best
    print(f"\n== 最优组合（计算分 + 连招 + 覆盖 + 座位；不用梯队） ==")
    print(f"  {c['a']}（{c['seats'][0]}号位，{c['score_a']}） + "
          f"{c['b']}（{c['seats'][1]}号位，{c['score_b']}）")
    print(f"  强度 {c['strength']} = 个人分和 + 连招{c['combo_bonus']:+.2f} "
          f"+ 覆盖{c['coverage_bonus']:+.2f} + 座位{c['seat_fit']:+.2f} "
          f"- 依赖{c['dependency_penalty']:.2f}")
    if c.get('combo_reasons'):
        print(f"  连招：{'；'.join(c['combo_reasons'])}")
    print(f"  覆盖：{c.get('coverage_reason', '-')}")
    if c['synergy_reasons']:
        print('  联动证据：' + '；'.join(c['synergy_reasons']))
    print('\n  备选：')
    for row in result['alternatives']:
        combo = f"  连招+{row['combo_bonus']:.1f}" if row.get('combo_bonus') else ''
        print(f"    {row['a']} + {row['b']}  {row['strength']}{combo}")


def main(argv=None):
    parser = argparse.ArgumentParser(prog='决策核心')
    sub = parser.add_subparsers(dest='cmd', required=True)

    p_profile = sub.add_parser('profile', help='查看单个武将的逐技能分析')
    p_profile.add_argument('general')
    p_profile.add_argument('--full', action='store_true')

    sub.add_parser('audit', help='覆盖率/文本兜底统计')

    p_all = sub.add_parser('all', help='生成全部武将逐技能画像')
    p_all.add_argument('--out', default='输出报告/武将技能画像_重建_v1')

    p_draft = sub.add_parser('draft', help='10 框选将')
    p_draft.add_argument('names', nargs='+')
    p_draft.add_argument('--json', action='store_true')

    p_rank = sub.add_parser('rank', help='全武将排名（CSV + Markdown）')
    p_rank.add_argument('--out', default='输出报告/选将排名_重建_v2')
    p_rank.add_argument('--top', type=int, default=100)

    p_analyse = sub.add_parser('analyze', help='单个/全部武将的具体分析')
    p_analyse.add_argument('general', nargs='?')
    p_analyse.add_argument('--all', action='store_true')
    p_analyse.add_argument('--raw', action='store_true', help='附带技能原文')
    p_analyse.add_argument('--out', default='输出报告/武将具体分析_梯队_v4')

    args = parser.parse_args(argv)

    if args.cmd == 'profile':
        profile = general_profile(args.general)
        if profile is None:
            print('没有这个武将的 IR：' + args.general)
            return 2
        _print_profile(profile, full=args.full)
        return 0

    if args.cmd == 'audit':
        names = general_names()
        profiles = all_profiles()
        text_skills = [(p['general'], s) for p in profiles for s in p['text_fallback_skills']]
        text_added = [(p['general'], s['name'], s['text_added'])
                      for p in profiles for s in p['skills'] if s['text_added']]
        unknown = sorted({u for p in profiles for u in p['unknown_effects']})
        print(f'武将 {len(names)}；技能 {sum(len(p["skills"]) for p in profiles)}；'
              f'文本兜底技能 {len(text_skills)}；IR缺项文本补全 {len(text_added)}')
        if text_skills:
            print('文本兜底：' + '、'.join(f'{g}·{s}' for g, s in text_skills))
        if text_added:
            print('文本补全示例：' + '、'.join(f'{g}·{s}({"/".join(t)})'
                                              for g, s, t in text_added[:8]))
        print('未识别效果类型：' + ('、'.join(unknown) if unknown else '无'))
        return 0

    if args.cmd == 'all':
        out = Path(args.out)
        out.parent.mkdir(parents=True, exist_ok=True)
        profiles = all_profiles()
        payload = {
            'schema_version': 'general-skill-profile/1.0',
            'control_formula': f'1+{CONTROL_K}*control',
            'position_coeff': POSITION_COEFF,
            'generals': profiles,
        }
        (out.with_suffix('.json')).write_text(
            json.dumps(payload, ensure_ascii=False, indent=1), encoding='utf-8')
        lines = ['# 武将逐技能研究（重建 v2）', '',
                 f'- 控制系数：1+{CONTROL_K}×干扰控制',
                 f'- 位置系数：{POSITION_COEFF}',
                 f'- 武将数：{len(profiles)}', '']
        for profile in profiles:
            comp = profile['components']
            lines.append(f"## {profile['general']}（T{profile['tier']} / 总分 {total_score(comp)}）")
            lines.append('')
            lines.append(f"- 定位：{_role(comp)}")
            lines.append(f"- 机制：{'、'.join(profile['mechanics']) or '-'}")
            if profile['combos']:
                lines.append(f"- 组合：{'；'.join(profile['combos'])}")
            cards = '、'.join(card['card'] for card in profile['key_cards']) \
                or '、'.join(profile['card_types']) or '-'
            lines.append(f"- 关键牌：{cards}")
            lines.append('')
            lines.append('| 技能 | 机制 | 进攻 | 干扰 | 辅助 | 资源 | 生存 | 来源 | 关键牌 |')
            lines.append('|---|---|---:|---:|---:|---:|---:|---|---|')
            for skill in profile['skills']:
                c = skill['components']
                mech = '/'.join(skill['mechanics']) or '-'
                mech = _scope_prefix(skill) + mech
                skill_cards = '/'.join(skill['cards']) or '/'.join(skill['card_types']) or '-'
                lines.append(f"| {skill['name']} | {mech} | {c['offense']} | {c['control']} | "
                             f"{c['support']} | {c['resource']} | {c['survive']} | "
                             f"{skill['source']} | {skill_cards} |")
                for option in skill['options']:
                    raw = option['raw'].replace('|', '/')
                    lines.append(f"| ↳ {option['id']} | {raw[:80]} | | | | | | | |")
            lines.append('')
            lines.append('**效果明细（数值×权重 → 维度贡献）**')
            for skill in profile['skills']:
                lines.append(f"- {skill['name']}：{_effects_text(skill['effect_values'])}")
                for option in skill['options']:
                    lines.append(f"  - 选项{option['id']}：{_effects_text(option['effects'])}")
            lines.append('')
        out.with_suffix('.md').write_text('\n'.join(lines) + '\n', encoding='utf-8')
        print(f'已生成 {out.with_suffix(".json")} 与 {out.with_suffix(".md")}')
        return 0

    if args.cmd == 'analyze':
        if args.all:
            profiles = all_profiles()
            lines = ['# 武将具体分析（梯队 + 技能/关键牌/数值）', '',
                     '> 由 `决策核心` 按技能 IR 自动生成；每个武将列出定位、机制、组合、'
                     '关键牌、逐技能效果数值。', '']
            for profile in profiles:
                lines.extend(_analysis_lines(profile, raw=args.raw))
            out = Path(args.out)
            out.parent.mkdir(parents=True, exist_ok=True)
            out.with_suffix('.md').write_text('\n'.join(lines) + '\n', encoding='utf-8')
            print(f'已生成 {out.with_suffix(".md")}')
            return 0
        if not args.general:
            print('用法：python -m 决策核心 analyze 志张角 [--raw] 或 analyze --all')
            return 2
        profile = general_profile(args.general)
        if profile is None:
            print('没有这个武将的 IR：' + args.general)
            return 2
        print('\n'.join(_analysis_lines(profile, raw=args.raw)))
        return 0

    if args.cmd == 'rank':
        profiles = all_profiles()
        rows = sorted(((prior_score(profile['components'], profile['general']), profile)
                       for profile in profiles),
                      key=lambda item: (-item[0], item[1]['general']))
        ranked = []
        previous = None
        rank = 0
        for index, (score, profile) in enumerate(rows, 1):
            if score != previous:
                rank = index
                previous = score
            ranked.append((rank, score, profile))

        out = Path(args.out)
        out.parent.mkdir(parents=True, exist_ok=True)
        csv_path = out.with_suffix('.csv')
        with csv_path.open('w', encoding='utf-8-sig', newline='') as handle:
            writer = csv.writer(handle)
            writer.writerow(['排名', '武将', '梯队', '总分', '进攻', '干扰', '辅助',
                             '资源', '生存', '节奏', '费用', '机制', '关键牌'])
            for rank_no, score, profile in ranked:
                comp = profile['components']
                cards = '/'.join([card['card'] for card in profile['key_cards']]) \
                    or '/'.join(profile['card_types']) or ''
                writer.writerow([rank_no, profile['general'], profile['tier'], score,
                                 comp['offense'], comp['control'], comp['support'],
                                 comp['resource'], comp['survive'], comp['tempo'],
                                 comp['cost'], '、'.join(profile['mechanics']), cards])

        top = args.top
        missing = []
        known = {profile['general'] for profile in profiles}
        try:
            pool = json.loads((Path(__file__).resolve().parents[1] / '规则资产' /
                               '小程序武将池.json').read_text(encoding='utf-8-sig'))
            missing = {row.get('name') for row in pool.get('generals') or ()
                       if row.get('name') and row.get('name') not in known}
        except Exception:
            missing = set()
        try:
            score_path = (Path(__file__).resolve().parents[1] / '输出报告' /
                          '计分项_武将汇总.csv')
            if score_path.exists():
                with score_path.open(encoding='utf-8-sig') as handle:
                    missing.update(row['武将'] for row in csv.DictReader(handle)
                                   if row.get('武将') and row['武将'] not in known)
        except Exception:
            pass
        try:
            tier_path = (Path(__file__).resolve().parents[1] / '规则资产' /
                         '选将_梯队_用户.json')
            if tier_path.exists():
                tier_data = json.loads(tier_path.read_text(encoding='utf-8'))
                for names_in_tier in (tier_data.get('tiers') or {}).values():
                    missing.update(name for name in names_in_tier if name not in known)
        except Exception:
            pass
        missing = sorted(missing)
        lines = ['# 选将排名（梯队先验 + v3 计算分）', '',
                 '> 梯队来自用户 2026-12-12 口述：T1 +100、T2 +60、T3 +30、T4 +10，'
                 '未列入 = 第五梯队 +0；同梯队内按 v3 计算分排序。', '',
                 f'- 武将数：{len(profiles)}',
                 f'- 满分/榜首：{ranked[0][1] if ranked else 0}',
                 f'- 完整 CSV：`{csv_path.name}`']
        if missing:
            lines.append('- 未评分（无技能 IR，保留梯队但不计分）：' + '、'.join(missing))
        lines += ['', '## 前 %d' % min(top, len(ranked)), '',
                 '| 排名 | 梯队 | 武将 | 总分 | 进 | 干 | 辅 | 资 | 机制 |',
                 '|---:|---:|---|---:|---:|---:|---:|---:|---|']
        for rank_no, score, profile in ranked[:top]:
            comp = profile['components']
            lines.append(f"| {rank_no} | T{profile['tier']} | {profile['general']} | {score} | "
                         f"{comp['offense']} | {comp['control']} | {comp['support']} | "
                         f"{comp['resource']} | {'、'.join(profile['mechanics'])} |")
        lines += ['', '## 末 20', '',
                  '| 排名 | 梯队 | 武将 | 总分 | 进 | 干 | 辅 | 资 | 机制 |',
                  '|---:|---:|---|---:|---:|---:|---:|---:|---|']
        for rank_no, score, profile in ranked[-20:]:
            comp = profile['components']
            lines.append(f"| {rank_no} | T{profile['tier']} | {profile['general']} | {score} | "
                         f"{comp['offense']} | {comp['control']} | {comp['support']} | "
                         f"{comp['resource']} | {'、'.join(profile['mechanics'])} |")
        out.with_suffix('.md').write_text('\n'.join(lines) + '\n', encoding='utf-8')
        print(f'已生成 {csv_path} 与 {out.with_suffix(".md")}')
        for rank_no, score, profile in ranked[:20]:
            print(f'{rank_no:>3}  {profile["general"]:<8} {score:7.2f}  '
                  f'{"/".join(profile["mechanics"])}')
        return 0

    if args.cmd == 'draft':
        try:
            result = evaluate_box(args.names)
        except ValueError as error:
            print(str(error))
            return 2
        if args.json:
            print(json.dumps(result, ensure_ascii=False, indent=1))
        else:
            _print_draft(result)
        return 0
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
