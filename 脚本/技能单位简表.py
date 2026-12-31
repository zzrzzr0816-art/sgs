# -*- coding: utf-8 -*-
"""把长表压成“每个技能一行”的简表，方便读。"""
import csv
from collections import OrderedDict
from pathlib import Path

from openpyxl import Workbook
from openpyxl.styles import Font, PatternFill

ROOT = Path(__file__).resolve().parents[1]
SRC = ROOT / '输出报告' / '技能单位拆解.csv'
OUT_XLSX = ROOT / '输出报告' / '技能单位_简表.xlsx'
OUT_CSV = ROOT / '输出报告' / '技能单位_简表.csv'


def main():
    rows = list(csv.DictReader(SRC.open(encoding='utf-8-sig')))
    groups = OrderedDict()
    for row in rows:
        key = (row['武将'], row['技能'])
        item = groups.setdefault(key, {'武将': row['武将'], '技能': row['技能'],
                                       '频率': row['频率'], '发动权重': row['发动权重'],
                                       '组成': [], '技能分': 0.0, '基础': False})
        unit = row['单位']
        quantity = float(row['数量'])
        if unit == '基础血量':
            item['基础'] = True
            item['组成'].append(f'血量{quantity:g}')
        elif unit == '其他':
            item['组成'].append('未归类')
        else:
            item['组成'].append(f'{unit}{quantity:g}')
        item['技能分'] += float(row['小计'])

    simple = []
    for item in groups.values():
        if item['基础']:
            continue
        simple.append({'武将': item['武将'], '技能': item['技能'], '频率': item['频率'],
                       '发动权重': item['发动权重'], '组成': ' + '.join(item['组成']),
                       '技能分': round(item['技能分'], 2)})
    simple.sort(key=lambda row: (row['武将'], -row['技能分']))

    with OUT_CSV.open('w', newline='', encoding='utf-8-sig') as handle:
        writer = csv.DictWriter(handle, fieldnames=['武将', '技能', '频率', '发动权重', '组成', '技能分'])
        writer.writeheader()
        writer.writerows(simple)

    wb = Workbook()
    fill = PatternFill('solid', fgColor='DDEBF7')
    bold = Font(bold=True)
    ws = wb.active
    ws.title = '技能简表'
    ws.append(['武将', '技能', '频率', '发动权重', '组成', '技能分'])
    for cell in ws[1]:
        cell.fill, cell.font = fill, bold
    for row in simple:
        ws.append([row['武将'], row['技能'], row['频率'], row['发动权重'], row['组成'], row['技能分']])
    ws.freeze_panes = 'C2'
    ws.column_dimensions['A'].width = 16
    ws.column_dimensions['B'].width = 16
    ws.column_dimensions['E'].width = 70
    ws.column_dimensions['F'].width = 10

    summary = wb.create_sheet('武将汇总')
    summary.append(['武将', '技能数', '总分'])
    for cell in summary[1]:
        cell.fill, cell.font = fill, bold
    totals = {}
    for row in rows:
        totals[row['武将']] = totals.get(row['武将'], 0.0) + float(row['小计'])
    skill_counts = {}
    for row in simple:
        skill_counts[row['武将']] = skill_counts.get(row['武将'], 0) + 1
    for name, total in sorted(totals.items(), key=lambda item: -item[1]):
        summary.append([name, skill_counts.get(name, 0), round(total, 2)])
    summary.freeze_panes = 'A2'
    summary.column_dimensions['A'].width = 16

    wb.save(OUT_XLSX)
    print(OUT_XLSX)
    print(OUT_CSV)
    print('skills', len(simple), 'generals', len(totals))


if __name__ == '__main__':
    main()
