# -*- coding: utf-8 -*-
"""全池榜单体检：把“排名是否可信”拆成几类可核对的异常，逐类列出。
不修改任何分数，只读 CSV/IR，输出 输出报告/榜单体检.md。
"""
import csv
import json
import os
import re
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SUMMARY = os.path.join(ROOT, '输出报告', '计分项_武将汇总.csv')
DETAIL = os.path.join(ROOT, '输出报告', '计分项_技能明细.csv')
IR = os.path.join(ROOT, '输出报告', '技能IR_353.json')
OUT = os.path.join(ROOT, '输出报告', '榜单体检.md')

ITEM_COLS = ['杀伤害', '直伤', '加伤', '多刀/额外目标', '强命', 'AOE', '拆牌', '顺牌',
             '锁技能/无效', '乐兵翻面', '摸牌', '回血', '给牌/保核', '装备/标记',
             '免伤/护甲', '闪桃转化', '濒死/复活', '额外出牌阶段', '距离/范围',
             '弃牌费用', '自损体力', '发动难度']


def load_ir_texts():
    """取每个技能的实际计分文本（IR 描述 + 池内描述合并，规则简化版）。"""
    import importlib.util
    spec = importlib.util.spec_from_file_location('jf', os.path.join(ROOT, '脚本', '计分项评分.py'))
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    texts = {}
    ir = json.load(open(IR, encoding='utf-8'))
    for general in ir:
        name = general.get('name')
        for skill in general.get('skills') or []:
            try:
                text = mod._skill_text(general, skill)
            except Exception:
                text = skill.get('description') or ''
            if name not in texts:
                texts[name] = {}
            texts[name][skill.get('name')] = (text or '').strip()
    return texts


def main():
    rows = list(csv.DictReader(open(SUMMARY, encoding='utf-8-sig')))
    for i, row in enumerate(rows, 1):
        row['_rank'] = i
    detail = list(csv.DictReader(open(DETAIL, encoding='utf-8-sig')))
    texts = load_ir_texts()

    by_general = {}
    for item in detail:
        by_general.setdefault(item['武将'], []).append(item)

    empty_text = []
    dead_skill = []
    fail_parse = []
    blood_heavy = []
    high_total = []
    big_skill = []
    lone_skill = []

    for row in rows:
        name = row['武将']
        total = float(row['总分'] or 0)
        skill_total = float(row['技能总分'] or 0)
        blood = float(row['血量分'] or 0)
        hp_max = float(row['体力上限'] or 0)
        n_skill = int(row['技能数'] or 0)
        skills = by_general.get(name, [])

        blank = [s for s, t in (texts.get(name) or {}).items() if len(t) < 6]
        if blank:
            empty_text.append((name, row['_rank'], total, blank, skill_total))

        dead = [d['技能'] for d in skills if abs(float(d['技能分'] or 0)) < 0.05]
        if dead:
            dead_skill.append((name, row['_rank'], total, dead))

        if n_skill >= 2 and skill_total < 1.5:
            fail_parse.append((name, row['_rank'], total, skill_total, hp_max))

        if total > 0 and blood / total >= 0.55:
            blood_heavy.append((name, row['_rank'], total, blood, blood / total))

        if total >= 18.0:
            high_total.append((name, row['_rank'], total, skill_total, blood))

        for d in skills:
            score = float(d['技能分'] or 0)
            if score >= 6.0:
                big_skill.append((name, d['技能'], row['_rank'], score, total))

        if n_skill == 1 and row['_rank'] <= 50:
            lone_skill.append((name, row['_rank'], total, skill_total))

    lines = ['# 全池榜单体检（%d 将）' % len(rows), '']
    lines.append('检查项：空文本 / 全零技能 / 技能分过低 / 血量主导 / 总分过高 / 单技能离群 / 单技能高排位')
    lines.append('')

    def block(title, items, fmt, note=''):
        lines.append('## %s（%d）' % (title, len(items)))
        if note:
            lines.append(note)
        if not items:
            lines.append('- 无')
        for item in items[:30]:
            lines.append('- ' + fmt(item))
        if len(items) > 30:
            lines.append('- （其余 %d 条略）' % (len(items) - 30))
        lines.append('')

    block('技能文本为空（分数不来自原文，不可核对）', empty_text,
          lambda x: '%s  第%d 总分%.2f 技能分%.2f 空技能=%s' % (x[0], x[1], x[2], x[4], '、'.join(x[3])))
    block('存在全零技能（一个计分项都没命中）', dead_skill,
          lambda x: '%s  第%d 总分%.2f 零项=%s' % (x[0], x[1], x[2], '、'.join(x[3])))
    block('技能分过低（≥2 技能但技能分<1.5，疑似解析失败）', fail_parse,
          lambda x: '%s  第%d 总分%.2f 技能分%.2f 上限%.0f' % (x[0], x[1], x[2], x[3], x[4]))
    block('血量分主导（血量≥总分 55%）', blood_heavy,
          lambda x: '%s  第%d 总分%.2f 血量%.2f 占比%.0f%%' % (x[0], x[1], x[2], x[3], x[4] * 100))
    block('总分≥18（前段离群）', high_total,
          lambda x: '%s  第%d 总分%.2f 技能%.2f 血量%.2f' % (x[0], x[1], x[2], x[3], x[4]))
    block('单技能技能分≥6（离群，需人工抽查）', big_skill,
          lambda x: '%s·%s  第%d 技能分%.2f 武将总分%.2f' % (x[0], x[1], x[2], x[3], x[4]))
    block('只有 1 个技能却进前 50', lone_skill,
          lambda x: '%s  第%d 总分%.2f 技能分%.2f' % (x[0], x[1], x[2], x[3]))

    with open(OUT, 'w', encoding='utf-8') as handle:
        handle.write('\n'.join(lines))

    print('rows', len(rows))
    print('空文本', len(empty_text), '全零', len(dead_skill), '技能分过低', len(fail_parse),
          '血量主导', len(blood_heavy), '总分≥18', len(high_total),
          '单技能≥6', len(big_skill), '单技能进前50', len(lone_skill))


if __name__ == '__main__':
    main()