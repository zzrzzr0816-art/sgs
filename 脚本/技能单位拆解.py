# -*- coding: utf-8 -*-
"""把所有武将技能拆成基础单位（长表），每个技能一行一个单位。

每个单位可改数量，每个单位系数可改；Excel 自动重算。
"""
from __future__ import annotations

import csv
import sys
from pathlib import Path

from openpyxl import Workbook
from openpyxl.styles import Font, PatternFill

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / '脚本'))

from 决策引擎.技能IR import load_ir  # noqa: E402
from 计分项评分 import ITEMS, FREQ, count_skill  # noqa: E402

CATEGORY = {
    '杀伤害': '输出', '直伤': '输出', '加伤': '输出',
    '多刀/额外目标': '输出', '强命': '输出', 'AOE': '输出',
    '拆牌': '控制', '顺牌': '控制', '锁技能/无效': '控制', '乐兵翻面': '控制',
    '摸牌': '资源', '回血': '资源', '给牌/保核': '资源', '装备/标记': '资源',
    '免伤/护甲': '防御', '闪桃转化': '防御', '濒死/复活': '防御',
    '额外出牌阶段': '节奏', '距离/范围': '节奏',
    '弃牌费用': '成本', '自损体力': '成本', '发动难度': '成本',
}
UNITS = [(name, CATEGORY.get(name, '其他'), value, note) for name, value, note in ITEMS]
UNITS.append(('基础血量', '基础', 2.0, '每点体力上限'))
UNITS.append(('其他', '其他', 0.0, '自动解析未产生有效单位，可手动补'))

OUT_XLSX = ROOT / '输出报告' / '技能单位拆解.xlsx'
OUT_CSV = ROOT / '输出报告' / '技能单位拆解.csv'
OUT_SUMMARY = ROOT / '输出报告' / '技能单位_武将汇总.csv'


def build_rows():
    rows = []
    summaries = []
    for gid, general in load_ir().items():
        name = general.get('name')
        hp = float(general.get('hp') or 4)
        rows.append({'武将': name, '技能': '基础', '频率': '基础',
                     '发动权重': 1.0, '单位': '基础血量', '数量': hp,
                     '小计': hp * 2.0})
        skill_total = 0.0
        for skill in general.get('skills') or []:
            counts, freq = count_skill(skill)
            weight = FREQ.get(freq, 0.7)
            added = 0
            for unit, quantity in counts.items():
                if quantity <= 0:
                    continue
                coefficient = dict((u[0], u[2]) for u in UNITS).get(unit, 0.0)
                value = quantity * coefficient * weight
                skill_total += value
                added += 1
                rows.append({'武将': name, '技能': skill.get('name'), '频率': freq,
                             '发动权重': weight, '单位': unit, '数量': quantity,
                             '小计': value})
            if not added:
                rows.append({'武将': name, '技能': skill.get('name'), '频率': freq,
                             '发动权重': weight, '单位': '其他', '数量': 1.0, '小计': 0.0})
        hp_score = hp * 2.0
        summaries.append({'武将': name, '技能数': len(general.get('skills') or []),
                          '体力上限': hp, '血量分': hp_score,
                          '技能分': skill_total, '总分': skill_total + hp_score})
    return rows, summaries


def write_csv(rows, summaries):
    with OUT_CSV.open('w', newline='', encoding='utf-8-sig') as handle:
        writer = csv.DictWriter(handle, fieldnames=['武将', '技能', '频率', '发动权重', '单位', '数量', '小计'])
        writer.writeheader()
        writer.writerows(rows)
    with OUT_SUMMARY.open('w', newline='', encoding='utf-8-sig') as handle:
        writer = csv.DictWriter(handle, fieldnames=['武将', '技能数', '体力上限', '血量分', '技能分', '总分'])
        writer.writeheader()
        writer.writerows(sorted(summaries, key=lambda item: -item['总分']))


def write_excel(rows, summaries):
    wb = Workbook()
    fill = PatternFill('solid', fgColor='DDEBF7')
    bold = Font(bold=True)

    params = wb.active
    params.title = '参数'
    params.append(['单位', '类别', '系数', '说明'])
    for cell in params[1]:
        cell.fill, cell.font = fill, bold
    for name, category, value, note in UNITS:
        params.append([name, category, value, note])
    params.column_dimensions['A'].width = 18
    params.column_dimensions['B'].width = 10
    params.column_dimensions['C'].width = 10
    params.column_dimensions['D'].width = 48

    detail = wb.create_sheet('技能拆解')
    headers = ['武将', '技能', '频率', '发动权重', '单位', '数量', '小计']
    detail.append(headers)
    for cell in detail[1]:
        cell.fill, cell.font = fill, bold
    for row_index, row in enumerate(rows, start=2):
        detail.cell(row=row_index, column=1, value=row['武将'])
        detail.cell(row=row_index, column=2, value=row['技能'])
        detail.cell(row=row_index, column=3, value=row['频率'])
        detail.cell(row=row_index, column=4, value=row['发动权重'])
        detail.cell(row=row_index, column=5, value=row['单位'])
        detail.cell(row=row_index, column=6, value=row['数量'])
        detail.cell(row=row_index, column=7,
                    value=f'=F{row_index}*VLOOKUP(E{row_index},参数!$A:$C,3,FALSE)*D{row_index}')
    detail.freeze_panes = 'C2'
    detail.column_dimensions['A'].width = 16
    detail.column_dimensions['B'].width = 16
    detail.column_dimensions['C'].width = 10
    detail.column_dimensions['E'].width = 16

    summary = wb.create_sheet('武将汇总')
    summary.append(['武将', '技能数', '体力上限', '血量分', '技能分', '总分'])
    for cell in summary[1]:
        cell.fill, cell.font = fill, bold
    for row_index, row in enumerate(sorted(summaries, key=lambda item: -item['总分']), start=2):
        summary.cell(row=row_index, column=1, value=row['武将'])
        summary.cell(row=row_index, column=2, value=row['技能数'])
        summary.cell(row=row_index, column=3, value=row['体力上限'])
        summary.cell(row=row_index, column=4,
                     value=f'=SUMIFS(技能拆解!$G:$G,技能拆解!$A:$A,A{row_index},技能拆解!$E:$E,"基础血量")')
        summary.cell(row=row_index, column=5,
                     value=f'=SUMIFS(技能拆解!$G:$G,技能拆解!$A:$A,A{row_index},技能拆解!$E:$E,"<>基础血量")')
        summary.cell(row=row_index, column=6, value=f'=D{row_index}+E{row_index}')
    summary.freeze_panes = 'A2'
    summary.column_dimensions['A'].width = 16

    note = wb.create_sheet('说明')
    note.append(['项目', '说明'])
    for cell in note[1]:
        cell.fill, cell.font = fill, bold
    note.append(['技能拆解', '每个技能按基础单位拆成多行；一行 = 一个单位 × 数量 × 系数 × 发动权重。'])
    note.append(['基础血量', '每个武将有一行“基础/基础血量”，数量为体力上限。'])
    note.append(['小计', '数量 × 参数页对应系数 × 本行发动权重。'])
    note.append(['武将总分', '该武将所有行小计之和。'])
    note.append(['怎么改', '改参数页 C 列系数，或改技能拆解页 F 列数量；小计和总分自动重算。'])
    note.column_dimensions['A'].width = 14
    note.column_dimensions['B'].width = 90

    wb.save(OUT_XLSX)


def main():
    rows, summaries = build_rows()
    write_csv(rows, summaries)
    write_excel(rows, summaries)
    print(OUT_XLSX)
    print(OUT_CSV)
    print(OUT_SUMMARY)
    print('rows', len(rows), 'generals', len(summaries), 'units', len(UNITS))


if __name__ == '__main__':
    main()
