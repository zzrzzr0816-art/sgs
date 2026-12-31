# -*- coding: utf-8 -*-
"""简化武将评分：可编辑参数表 + 353 将计数 + Excel 公式。

用户只需要改 Excel 的“参数”页系数，评分页会自动重算。
"""
from __future__ import annotations

import csv
import json
import sys
from pathlib import Path

from openpyxl import Workbook
from openpyxl.styles import Alignment, Font, PatternFill
from openpyxl.utils import get_column_letter

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from 决策引擎.技能IR import load_ir, load_pool  # noqa: E402

OUT_XLSX = ROOT / '输出报告' / '简化评分_可编辑.xlsx'
OUT_CSV = ROOT / '输出报告' / '简化评分_353.csv'
OUT_JSON = ROOT / '输出报告' / '简化评分参数.json'

FREQ_WEIGHT = {
    'passive': 1.0, 'once_turn': 0.9, 'once_phase': 0.9,
    'once_round': 0.6, 'active': 0.7, 'limited': 0.2,
    'mission': 0.3, 'awakening': 0.3, 'per_damage': 0.5,
}

PARAMS = [
    ('发动一次', 1.0, '每次有效发动的基础分；可按频率自行调整'),
    ('弃牌', -1.0, '自己弃置一张牌的代价，负数'),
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
    ('难度', -1.0, '每点发动难度扣分，负数'),
]


def count_general(gid):
    row = load_ir()[gid]
    counts = {
        '发动次数': 0.0, '弃牌': 0.0, '摸牌': 0.0, '回血': 0.0,
        '顺牌': 0.0, '拆牌': 0.0, '伤害': 0.0, '体力流失': 0.0,
        '自损体力': 0.0, '控制': 0.0, '额外出牌阶段': 0.0,
        '标记': 0.0, '牌转化': 0.0, '额外目标': 0.0, '难度': 0.0,
    }
    for skill in row.get('skills') or []:
        freq = skill.get('frequency') or 'active'
        counts['发动次数'] += FREQ_WEIGHT.get(freq, 0.7)
        text = skill.get('description') or ''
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
    return counts


COUNT_KEY = {'发动一次': '发动次数'}


def score(counts, params):
    return sum(counts[COUNT_KEY.get(name, name)] * params[name] for name, _, _ in PARAMS)


def build_rows():
    rows = []
    for gid, general in load_ir().items():
        counts = count_general(gid)
        rows.append({'id': gid, 'name': general.get('name'), **counts})
    return rows


def write_csv(rows, params):
    fields = ['name'] + list(rows[0].keys())[1:] + ['总分']
    with OUT_CSV.open('w', newline='', encoding='utf-8-sig') as handle:
        writer = csv.DictWriter(handle, fieldnames=fields)
        writer.writeheader()
        for row in rows:
            item = {key: row.get(key, 0) for key in fields if key != '总分'}
            item['总分'] = round(score(row, params), 3)
            writer.writerow(item)


def write_excel(rows, params):
    wb = Workbook()
    header_fill = PatternFill('solid', fgColor='DDEBF7')
    header_font = Font(bold=True)

    ws = wb.active
    ws.title = '参数'
    ws.append(['参数', '系数', '说明'])
    for cell in ws[1]:
        cell.fill = header_fill
        cell.font = header_font
    for name, value, note in PARAMS:
        ws.append([name, value, note])
    ws.column_dimensions['A'].width = 18
    ws.column_dimensions['B'].width = 12
    ws.column_dimensions['C'].width = 52
    ws.freeze_panes = 'A2'

    info = wb.create_sheet('说明')
    info.append(['项目', '说明'])
    for cell in info[1]:
        cell.fill = header_fill
        cell.font = header_font
    info_rows = [
        ('发动次数', 'Σ 技能频率权重：被动1.0、每回合0.9、每阶段0.9、每轮0.6、主动0.7、限定0.2、使命/觉醒0.3、每次受伤0.5。'),
        ('弃牌', '自己弃置牌的费用，系数默认 -1。'),
        ('拆牌', '弃置敌方牌，系数默认 +1。'),
        ('顺牌', '获得敌方牌/获得牌，系数默认 +1.5。'),
        ('难度', '限定/使命/觉醒 +1；受伤/成为目标/使用牌/判定/濒死触发 +0.5；每个“若” +0.25。'),
        ('改参数', '只改“参数”页 B 列系数，支持小数；“评分表”总分公式会自动重算。'),
        ('改计数', '计数来自“技能明细”，如需改计数，可在“评分表”里直接改数字。'),
    ]
    for row in info_rows:
        info.append(row)
    info.column_dimensions['A'].width = 14
    info.column_dimensions['B'].width = 90
    info.freeze_panes = 'A2'

    score_ws = wb.create_sheet('评分表')
    headers = ['武将'] + [name for name, _, _ in PARAMS] + ['总分']
    score_ws.append(headers)
    for cell in score_ws[1]:
        cell.fill = header_fill
        cell.font = header_font
    for row_index, row in enumerate(rows, start=2):
        score_ws.cell(row=row_index, column=1, value=row['name'])
        for col_index, (name, _, _) in enumerate(PARAMS, start=2):
            score_ws.cell(row=row_index, column=col_index, value=row.get(name, 0))
        # 总分公式：每列计数 × 参数页对应系数
        terms = []
        for param_index in range(len(PARAMS)):
            count_col = get_column_letter(param_index + 2)
            param_row = param_index + 2
            terms.append(f'{count_col}{row_index}*参数!$B${param_row}')
        score_ws.cell(row=row_index, column=len(PARAMS) + 2, value='=' + '+'.join(terms))
    score_ws.freeze_panes = 'B2'
    score_ws.column_dimensions['A'].width = 16
    for index in range(2, len(PARAMS) + 3):
        score_ws.column_dimensions[get_column_letter(index)].width = 10

    detail = wb.create_sheet('技能明细')
    detail.append(['武将', '技能', '频率', '触发', '效果', '费用'])
    for cell in detail[1]:
        cell.fill = header_fill
        cell.font = header_font
    for gid, general in load_ir().items():
        name = general.get('name')
        for skill in general.get('skills') or []:
            detail.append([
                name,
                skill.get('name'),
                skill.get('frequency'),
                ','.join(skill.get('trigger') or []),
                json.dumps(skill.get('effects') or [], ensure_ascii=False),
                json.dumps(skill.get('cost') or [], ensure_ascii=False),
            ])
    detail.freeze_panes = 'A2'
    for column in ('A', 'B', 'C', 'D', 'E', 'F'):
        detail.column_dimensions[column].width = 24 if column in ('E', 'F') else 14

    wb.save(OUT_XLSX)


def main():
    rows = build_rows()
    params = {name: value for name, value, _ in PARAMS}
    write_csv(rows, params)
    write_excel(rows, params)
    OUT_JSON.write_text(json.dumps({
        'params': [{'name': name, 'value': value, 'note': note}
                   for name, value, note in PARAMS]
    }, ensure_ascii=False, indent=1), encoding='utf-8')
    print(OUT_XLSX)
    print(OUT_CSV)
    print(OUT_JSON)
    print('generals', len(rows))


if __name__ == '__main__':
    main()
