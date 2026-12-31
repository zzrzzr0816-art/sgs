# -*- coding: utf-8 -*-
"""逐技能简化评分：每个技能单独计数，再按发动权重/难度汇总到武将。

Excel 里改“参数”页系数，技能分和武将总分自动重算。
"""
from __future__ import annotations

import csv
import json
import sys
from pathlib import Path

from openpyxl import Workbook
from openpyxl.styles import Font, PatternFill
from openpyxl.utils import get_column_letter

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from 决策引擎.技能IR import load_ir  # noqa: E402

OUT_XLSX = ROOT / '输出报告' / '简化评分_逐技能.xlsx'
OUT_SKILL_CSV = ROOT / '输出报告' / '简化评分_技能明细.csv'
OUT_GENERAL_CSV = ROOT / '输出报告' / '简化评分_武将汇总.csv'

EFFECT_PARAMS = [
    ('弃牌', -1.0, '自己弃置一张牌的代价'),
    ('摸牌', 1.0, '摸一张牌'),
    ('回血', 2.0, '回复一点体力'),
    ('顺牌', 1.5, '获得敌方一张牌'),
    ('拆牌', 1.0, '弃置敌方一张牌'),
    ('伤害', 2.0, '造成一点伤害'),
    ('体力流失', 2.0, '令目标失去一点体力'),
    ('自损体力', -2.0, '自己失去一点体力'),
    ('控制', 2.0, '一次有效控制/封锁'),
    ('额外出牌阶段', 5.0, '一个额外出牌阶段'),
    ('标记', 0.5, '一个有效标记'),
    ('牌转化', 0.7, '一次有效牌型转化'),
    ('额外目标', 0.7, '一个额外目标'),
]

FREQ_PARAMS = [
    ('被动', 1.0), ('每回合', 0.9), ('每阶段', 0.9), ('每轮', 0.6),
    ('主动', 0.7), ('限定', 0.2), ('使命', 0.3), ('觉醒', 0.3), ('每次受伤', 0.5),
]

FREQ_KEY = {
    'passive': '被动', 'once_turn': '每回合', 'once_phase': '每阶段',
    'once_round': '每轮', 'active': '主动', 'limited': '限定',
    'mission': '使命', 'awakening': '觉醒', 'per_damage': '每次受伤',
}

SKILL_COLUMNS = ['武将', '技能', '频率', '发动权重', '难度'] + [name for name, _, _ in EFFECT_PARAMS] + ['技能分']


def count_skill(skill):
    counts = {name: 0.0 for name, _, _ in EFFECT_PARAMS}
    counts['难度'] = 0.0
    text = skill.get('description') or ''
    freq = skill.get('frequency') or 'active'
    if freq in ('limited', 'mission', 'awakening'):
        counts['难度'] += 1.0
    triggers = skill.get('trigger') or []
    if any(t in ('damaged', 'targeted', 'use_card', 'judge_result', 'dying') for t in triggers):
        counts['难度'] += 0.5
    counts['难度'] += min(1.0, text.count('若') * 0.25)
    for cost in skill.get('cost') or []:
        kind = cost.get('type')
        amount = cost.get('amount', 1)
        if kind == 'discard':
            counts['弃牌'] += amount
        elif kind == 'hp':
            counts['自损体力'] += amount
    for effect in skill.get('effects') or []:
        kind = effect.get('type')
        amount = effect.get('amount', 1)
        if amount <= 0:
            continue
        if kind == 'draw':
            counts['摸牌'] += amount
        elif kind == 'heal':
            counts['回血'] += amount
        elif kind in ('steal', 'gain_card'):
            counts['顺牌'] += amount
        elif kind == 'discard':
            counts['拆牌'] += amount
        elif kind == 'damage':
            counts['伤害'] += amount
        elif kind == 'hp_loss':
            counts['体力流失'] += amount
        elif kind == 'control':
            counts['控制'] += amount
        elif kind == 'phase':
            counts['额外出牌阶段'] += amount
        elif kind == 'mark':
            counts['标记'] += amount
        elif kind == 'conversion':
            counts['牌转化'] += amount
        elif kind == 'multi_target':
            counts['额外目标'] += amount
    return counts, freq


def build():
    skills = []
    generals = []
    for gid, general in load_ir().items():
        total = 0.0
        for skill in general.get('skills') or []:
            counts, freq = count_skill(skill)
            weight = dict(FREQ_PARAMS).get(FREQ_KEY.get(freq, '主动'), 0.7)
            value = 0.0
            for name, coefficient, _ in EFFECT_PARAMS:
                value += counts[name] * coefficient
            value *= weight
            value += counts['难度'] * -1.0
            total += value
            skills.append({'武将': general.get('name'), '技能': skill.get('name'),
                           '频率': freq, '发动权重': weight, **counts, '技能分': value})
        generals.append({'武将': general.get('name'), '技能数': len(general.get('skills') or []),
                         '总分': total})
    return skills, generals


def write_csv(skills, generals):
    with OUT_SKILL_CSV.open('w', newline='', encoding='utf-8-sig') as handle:
        writer = csv.DictWriter(handle, fieldnames=SKILL_COLUMNS)
        writer.writeheader()
        writer.writerows(skills)
    with OUT_GENERAL_CSV.open('w', newline='', encoding='utf-8-sig') as handle:
        writer = csv.DictWriter(handle, fieldnames=['武将', '技能数', '总分'])
        writer.writeheader()
        writer.writerows(sorted(generals, key=lambda item: -item['总分']))


def write_excel(skills, generals):
    wb = Workbook()
    fill = PatternFill('solid', fgColor='DDEBF7')
    bold = Font(bold=True)

    ws = wb.active
    ws.title = '参数'
    ws.append(['效果参数', '系数', '说明'])
    for cell in ws[1]:
        cell.fill, cell.font = fill, bold
    for name, value, note in EFFECT_PARAMS:
        ws.append([name, value, note])
    ws.append([])
    ws.append(['频率参数', '权重'])
    for cell in ws[ws.max_row]:
        cell.fill, cell.font = fill, bold
    freq_start = ws.max_row + 1
    for name, value in FREQ_PARAMS:
        ws.append([name, value])
    ws.append([])
    ws.append(['难度系数', -1.0, '每点难度扣分'])
    difficulty_row = ws.max_row
    ws.column_dimensions['A'].width = 18
    ws.column_dimensions['B'].width = 12
    ws.column_dimensions['C'].width = 40

    skill_ws = wb.create_sheet('技能计算')
    skill_ws.append(SKILL_COLUMNS)
    for cell in skill_ws[1]:
        cell.fill, cell.font = fill, bold
    for row_index, row in enumerate(skills, start=2):
        skill_ws.cell(row=row_index, column=1, value=row['武将'])
        skill_ws.cell(row=row_index, column=2, value=row['技能'])
        skill_ws.cell(row=row_index, column=3, value=row['频率'])
        skill_ws.cell(row=row_index, column=4,
                      value=f'=IFERROR(VLOOKUP(C{row_index},参数!$A${freq_start}:$B${freq_start + len(FREQ_PARAMS) - 1},2,FALSE),0.7)')
        skill_ws.cell(row=row_index, column=5, value=row['难度'])
        for offset, (name, _, _) in enumerate(EFFECT_PARAMS, start=6):
            skill_ws.cell(row=row_index, column=offset, value=row[name])
        # 效果参数从参数页 B2 开始；难度在 difficulty_row 的 B 列
        terms = []
        for offset, (_, _, _) in enumerate(EFFECT_PARAMS, start=6):
            col = get_column_letter(offset)
            param_row = offset - 4  # F 列 -> B3
            terms.append(f'{col}{row_index}*参数!$B${param_row}')
        formula = f'=D{row_index}*(' + '+'.join(terms) + f')+E{row_index}*参数!$B${difficulty_row}'
        skill_ws.cell(row=row_index, column=len(SKILL_COLUMNS), value=formula)
    skill_ws.freeze_panes = 'C2'
    for index in range(1, len(SKILL_COLUMNS) + 1):
        skill_ws.column_dimensions[get_column_letter(index)].width = 12
    skill_ws.column_dimensions['A'].width = 16
    skill_ws.column_dimensions['B'].width = 16

    summary_ws = wb.create_sheet('武将汇总')
    summary_ws.append(['武将', '技能数', '总分'])
    for cell in summary_ws[1]:
        cell.fill, cell.font = fill, bold
    for row_index, row in enumerate(sorted(generals, key=lambda item: -item['总分']), start=2):
        summary_ws.cell(row=row_index, column=1, value=row['武将'])
        summary_ws.cell(row=row_index, column=2, value=row['技能数'])
        summary_ws.cell(row=row_index, column=3,
                        value=f'=SUMIFS(技能计算!${get_column_letter(len(SKILL_COLUMNS))}:${get_column_letter(len(SKILL_COLUMNS))},技能计算!$A:$A,A{row_index})')
    summary_ws.freeze_panes = 'A2'
    summary_ws.column_dimensions['A'].width = 16

    note = wb.create_sheet('说明')
    note.append(['项目', '说明'])
    for cell in note[1]:
        cell.fill, cell.font = fill, bold
    note.append(['发动权重', '按频率取值：被动1.0、每回合0.9、每阶段0.9、每轮0.6、主动0.7、限定0.2、使命/觉醒0.3、每次受伤0.5。'])
    note.append(['技能分', '发动权重 × (效果计数 × 效果系数) + 难度 × 难度系数。'])
    note.append(['武将总分', '该武将所有技能分之和，SUMIFS 自动汇总。'])
    note.append(['怎么改', '只改“参数”页 B 列系数；技能计数可在“技能计算”页直接改。'])
    note.column_dimensions['A'].width = 16
    note.column_dimensions['B'].width = 80

    wb.save(OUT_XLSX)


def main():
    skills, generals = build()
    write_csv(skills, generals)
    write_excel(skills, generals)
    print(OUT_XLSX)
    print(OUT_SKILL_CSV)
    print(OUT_GENERAL_CSV)
    print('skills', len(skills), 'generals', len(generals))


if __name__ == '__main__':
    main()
