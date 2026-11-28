"""Import user skill text without substituting rules from other products."""
from pathlib import Path
import hashlib
import json
import re
import sys

ROOT = Path(__file__).resolve().parents[1]
IDS = dict(zip('曹操 刘备 孙权 大乔 黄月英 孙尚香 小乔 甄姬 华佗 华雄 吕布 袁术 甘宁 黄盖 夏侯惇 许褚 关羽 黄忠 马超 张飞 赵云 郭嘉 陆逊 吕蒙 司马懿 周瑜'.split(),
               'cao_cao liu_bei sun_quan da_qiao huang_yueying sun_shangxiang xiao_qiao zhen_ji hua_tuo hua_xiong lv_bu yuan_shu gan_ning huang_gai xiahou_dun xu_chu guan_yu huang_zhong ma_chao zhang_fei zhao_yun guo_jia lu_xun lv_meng sima_yi zhou_yu'.split()))
# Draft interpretations, never executable rules. Each item remains linked to exact text.
TIMINGS = {
 '奸雄':['damage_after'], '仁德':['play_phase'], '制衡':['play_phase'], '国色':['use_declared'],
 '流离':['target_confirming'], '集智':['card_using'], '奇才':['distance_check'],
 '枭姬':['card_lost'], '结姻':['play_phase'], '天香':['damage_before'], '红颜':['card_property_check'],
 '洛神':['prepare_phase'], '倾国':['use_declared','play_declared'], '急救':['use_declared'],
 '青囊':['play_phase'], '耀武':['target_confirmed'], '无双':['effect_before'],
 '同疾':['target_confirming'], '妄尊':['prepare_phase'], '奇袭':['use_declared'], '苦肉':['play_phase'],
 '刚烈':['damage_after'], '裸衣':['damage_before'], '武圣':['use_declared','play_declared'],
 '青龙':['equipment_check','effect_after'], '烈弓':['distance_check','target_specified'],
 '马术':['distance_check'], '铁骑':['target_specified'], '咆哮':['quota_check'], '蛇矛':['play_phase'],
 '龙胆':['use_declared','play_declared'], '青釭':['equipment_check','target_specified'],
 '天妒':['judge_effect_after'], '遗计':['damage_after'], '谦逊':['target_selecting'],
 '连营':['card_lost'], '克己':['card_using'], '反馈':['damage_after'], '鬼才':['judge_effect_before'],
 '反间':['play_phase'], '英姿':['draw_phase']}
QUESTIONS = {
 '奸雄':['相同牌名限一次的刷新范围未明确','多实体/虚拟牌造成伤害后的获得对象与可获得区域待确认'],
 '仁德':['未明确发动阶段和阶段给牌累计口径','第二张时机是累计达到2还是每两张，以及回复能否重复待确认'],
 '国色':['可用实体牌区域未明确'], '奇袭':['可用实体牌区域未明确'], '急救':['可用实体牌区域未明确'],
 '武圣':['可用实体牌区域未明确'], '结姻':['弃置牌区域未明确','武将性别资料缺失'],
 '天香':['转移后摸牌是否在濒死/死亡流程后执行待确认'],
 '红颜':['你的牌所覆盖区域与判定牌归属待确认'],
 '无双':['决斗中作为使用者/目标时的具体响应实例须分别验证'],
 '妄尊':['手牌上限-1的作用对象与持续期限待确认'],
 '裸衣':['弃置牌区域、每伤害实例发动次数待确认'],
 '青龙':['视为装备与真实装备槽及失效机制的关系待确认','追加杀使用许可/计数待确认'],
 '青釭':['视为装备与真实装备槽及失效机制的关系待确认'],
 '铁骑':['不可闪避的精确响应禁止语义待确认'],
 '咆哮':['无次数限制适用时机待确认，不能解释为任意窗口可用杀'],
 '遗计':['每点伤害触发粒度和分配流程待确认'],
 '连营':['失去最后手牌的时/后节点待确认'],
 '克己':['摸牌触发的具体时/后节点待确认'],
 '反馈':['可获得伤害来源的区域未明确'],
 '反间':['获得手牌由谁选择及随机规则未明确'],
}

def parse_file(path):
    raw = path.read_bytes()
    text = raw.decode('utf-8-sig')
    lines = text.splitlines()
    name = next((line.strip() for line in lines if line.strip()), '')
    if name != path.stem:
        raise ValueError(f'未知武将或文件名与首行不符: {path}')
    series=path.relative_to(ROOT/'武将文本').parts[0]
    if series=='标' and name in IDS:general_id=f'standard.{IDS[name]}'
    elif series in ('极','志') and name.startswith(series):
        general_id=('ji' if series=='极' else 'zhi')+'.'+name[1:]
    elif series in ('界限','神话','万象','限定','一将'):
        general_id={'界限':'boundary','神话':'myth','万象':'myriad','限定':'limited','一将':'annual'}[series]+'.'+name
    else:raise ValueError(f'未知系列或武将命名: {path}')
    matches = list(re.finditer(r'^【([^】]+)】[ \t]*(.+)$', text, re.MULTILINE))
    if not matches:
        raise ValueError(f'无技能文本: {path}')
    skills = []
    source_notes=[]
    for index, match in enumerate(matches):
        rule = text[match.start(2):matches[index+1].start() if index+1 < len(matches) else len(text)].strip()
        note_start=re.search(r'^（(?:注：|技能标签：|机制：|机制说明[·：])',rule,re.MULTILINE)
        if note_start:
            source_notes.extend(rule[note_start.start():].splitlines())
            rule=rule[:note_start.start()].strip()
        label = match.group(1)
        skills.append({
            'skill_id': f'{general_id}.skill_{index+1}', 'display_name': label, 'rule_text': rule,
            'verification_status': 'pending', 'execution_status': 'not_implemented',
            'timing_id': None, 'trigger_unit': None, 'optional': None,
            'conditions': [], 'costs': [], 'effects': [], 'counters': None,
            'interpretation_draft': {'candidate_timing_ids': TIMINGS.get(label, []),
                'locked_label_in_text': '锁定技' in rule,
                'phase_once_explicit': bool(re.search(r'出牌阶段限(?:一|1)次', rule)),
                'requires_manual_review': True},
            'open_questions': (QUESTIONS.get(label, []) if series=='标' else []) + ['须在目标平台回放核验时机、成本及效果，再编写执行器与回归'],
            'evidence': [{'source_type':'user_supplied_text', 'source_ref':path.relative_to(ROOT).as_posix(),
                          'source_sha256':hashlib.sha256(raw).hexdigest(),
                          'line_start':text[:match.start()].count('\n')+1}]})
    entry={'product_id':'wechat_miniprogram_target', 'ruleset_version':'user_text_20261005',
            'mode_id':'2v2', 'general_id':general_id, 'display_name':name,
            'skill_revision':'user_text_20261005', 'verification_status':'pending',
            'execution_status':'not_implemented',
            'source_collection':path.parent.parent.name, 'source_category':path.parent.name,
            'client_version':None, 'max_hp':None, 'gender':None, 'faction':None,
            'source':{'path':path.relative_to(ROOT).as_posix(), 'sha256':hashlib.sha256(raw).hexdigest(),
                      'raw_text':text, 'evidence_status':'user_supplied'},
            'skills':skills, 'strategy':{'tags':[], 'notes':[]}}
    if series!='标':
        entry['source_notes']=source_notes
        entry['source_issues']=[note for note in source_notes if any(w in note for w in ('截断','未附','未单独','未在','未显示'))]
        if entry['source_issues']:
            for skill in skills:skill['open_questions'].extend(entry['source_issues'])
    return entry

def main():
    paths = sorted((ROOT/'武将文本').rglob('*.txt'))
    entries = [parse_file(path) for path in paths]
    if len({e['general_id'] for e in entries}) != len(entries):
        raise ValueError('武将ID重复；版本差异需要独立修订ID')
    out = ROOT/'generals'; out.mkdir(exist_ok=True)
    for entry in entries:
        destination = out/(entry['general_id']+'.json')
        if destination.exists():
            old = json.loads(destination.read_text(encoding='utf-8-sig'))
            if old.get('execution_status') != 'not_implemented' or old.get('verification_status') != 'pending':
                raise ValueError(f'禁止覆盖已人工核验规则: {destination}')
    for entry in entries:
        destination = out/(entry['general_id']+'.json')
        destination.write_text(json.dumps(entry,ensure_ascii=False,indent=2)+'\n',encoding='utf-8')
    manifest={'catalog_version':'general-catalog/0.1', 'general_count':len(entries),
              'skill_count':sum(len(e['skills']) for e in entries),
              'entries':[{'general_id':e['general_id'],'display_name':e['display_name'],
                          'file':'generals/'+e['general_id']+'.json','source':e['source']['path'],
                          'source_sha256':e['source']['sha256']} for e in entries]}
    (ROOT/'docs/general-catalog.json').write_text(json.dumps(manifest,ensure_ascii=False,indent=2)+'\n',encoding='utf-8')
    report=['# 测试武将资料库','',f"已收录{manifest['general_count']}名武将、{manifest['skill_count']}个技能。原文作为用户提供资料登记；客户端版本未提供，目录条目全部pending。离线执行器另外支持标孙权、标张飞、标黄盖、标黄忠、谋刘赪、谋貂蝉、陈宫、谋马超、曹冲、界甄姬、界张角；其余技能尚未接入执行。",'',
            '标、极、界限、神话、万象、限定、一将、志为来源系列；下级目录作为来源分类保留，不推断势力、性别或体力上限。标版既有ID保持不变，极/志版使用ji/zhi独立ID。','',
            '|武将|技能|来源分类|待澄清项目数|','|---|---|---|---|']
    for e in entries:
        report.append('|'+e['display_name']+'|'+'、'.join(s['display_name'] for s in e['skills'])+'|'+e['source_collection']+'/'+e['source_category']+'|'+str(sum(len(s['open_questions'])-1 for s in e['skills']))+'|')
    report+=['','每个武将独立JSON，技能原文逐字保留；可追溯源文件SHA256和行号。',
             'interpretation_draft是待审核时机候选，不是生效规则。执行字段保持未核验，不自动猜条件或成本。',
             '重建：`python scripts/import_generals.py`。已核验/已实现条目禁止覆盖。',
             '扩库不会让引擎把未知武将当无技能；技能执行仍返回unsupported_rules。']
    (ROOT/'docs/武将资料库.md').write_text('\n'.join(report)+'\n',encoding='utf-8')
    print(f"Imported {manifest['general_count']} generals, {manifest['skill_count']} skills")

if __name__ == '__main__':
    main()
