"""Collect the complete Ji rule models without promoting authoring IR to runtime.

This command writes only its dedicated delivery directory. It does not rebuild
the legacy series, install characters, or change the simulator's world rules.
"""
import hashlib
import json
from collections import Counter
from pathlib import Path
import sys

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))
from world_model.runtime_compiler import compile_character,digest,load_character,load_rule_character
from world_model.structured_ir import compile_rule_character


def read(path):return json.loads(path.read_text(encoding='utf8'))


def operations(value):
    found=set()
    def walk(node):
        if isinstance(node,dict):
            if 'op' in node:found.add(node['op'])
            for child in node.values():walk(child)
        elif isinstance(node,list):
            for child in node:walk(child)
    walk(value)
    return sorted(found)


def collect(root=ROOT):
    models=root/'模型'
    catalog=read(models/'角色索引.json')
    ir_index=read(models/'规则IR/索引.json')
    authored={r['template_id']:r for r in ir_index['characters']}
    skipped={r['template_id']:r for r in ir_index['skipped']}
    rows=[];packets=[]
    for entry in catalog['characters']:
        tid=entry['template_id']
        if not tid.startswith('极/'):continue
        source=read(models/entry['path'])
        raw=(root/source['source']['path']).read_bytes()
        if hashlib.sha256(raw).hexdigest()!=source['source']['sha256']:
            raise ValueError('Character source changed: '+tid)
        if any(s['source_text'] not in raw.decode('utf8') for s in source['skills']):
            raise ValueError('Skill text missing from supplied source: '+tid)
        ir_row=authored.get(tid)
        packet={'template_id':tid,'general_id':source['general_id'],
                'base_state':source['base_state'],'source_path':source['source']['path'],'skills':[]}
        gaps=[]
        if ir_row:
            ir_source=read(models/ir_row['source_path'])
            if ir_source['source']!=source['source'] or ir_source['base_state']!=source['base_state']:
                raise ValueError('IR differs from supplied character: '+tid)
            if [(s['skill_id'],s['source_text']) for s in ir_source['skills']]!=[
                    (s['skill_id'],s['source_text']) for s in source['skills']]:
                raise ValueError('IR source skills are incomplete: '+tid)
            model=compile_rule_character(ir_source)
            installed_ir=load_rule_character(models,tid)
            if model!=installed_ir:raise ValueError('Compiled authoring model is stale: '+tid)
            packet['mechanism_contracts']=model['mechanism_contracts']
            packet['skills']=model['skills']
            gaps=sorted({d for s in model['skills'] for d in s['rule_ir']['rule_dependencies']})
        else:
            if tid!='极/权/极司马懿':raise ValueError('Unknown unmodeled character: '+tid)
            from scripts.ji_sima_yi_partial import author
            partial=compile_rule_character(author(source))
            packet['skills']=partial['skills']
            packet['modeling_status']='PARTIAL_SOURCE'
            gaps=sorted({d for s in packet['skills'] for d in s['rule_ir']['rule_dependencies']})
        executable=entry['execution_status']=='EXECUTABLE'
        if executable:
            runtime=load_character(models,tid)
            if compile_character(source)!=runtime:
                raise ValueError('Installed program differs from compiled source: '+tid)
            packet['runtime_model']=runtime
        packet.update(execution_status='EXECUTABLE' if executable else 'NOT_INSTALLED',
                      rule_dependencies=gaps)
        packets.append(packet)
        skills=[]
        for s in packet['skills']:
            ir=s['rule_ir']
            skills.append({'skill_id':s['skill_id'],'name':s['name'],
                'branch_count':len(ir['branches']) if ir else 0,
                'timings':sorted({t['event'] for b in ir['branches'] for t in b['timing']}) if ir else [],
                'operations':operations(ir) if ir else [],
                'state':ir['state'] if ir else {},
                'rule_dependencies':ir['rule_dependencies'] if ir else gaps,
                'execution_status':packet['execution_status']})
        rows.append({'template_id':tid,'name':entry['name'],'source_path':source['source']['path'],
            'authoring_path':ir_row['source_path'] if ir_row else None,
            'original_source_path':entry['path'],
            'modeling_status':('STRUCTURED_WITH_RULE_GAPS' if gaps else 'STRUCTURED') if ir_row else 'PARTIAL_SOURCE',
            'execution_status':packet['execution_status'],
            'rule_dependencies':gaps,'skills':skills})
    counts=Counter(r['execution_status'] for r in rows)
    stats={'characters':len(rows),'skills':sum(len(r['skills']) for r in rows),
        'structured_characters':sum(r['authoring_path'] is not None for r in rows),
        'structured_skills':sum(len(r['skills']) for r in rows if r['authoring_path']),
        'partial_characters':sum(r['modeling_status']=='PARTIAL_SOURCE' for r in rows),
        'partial_skills':sum(len(r['skills']) for r in rows if r['modeling_status']=='PARTIAL_SOURCE'),
        'source_gap_characters':sum(bool(r['rule_dependencies']) for r in rows),
        'runtime_characters':counts['EXECUTABLE'],
        'runtime_skills':sum(len(r['skills']) for r in rows if r['execution_status']=='EXECUTABLE')}
    return {'schema_version':'ji-model-catalog/1.0','scope':{'series':['极'],
        'standard_characters':'ARCHIVED_FROM_ACTIVE_STRATEGY_TESTS',
        'runtime_gate':'ALL_SKILLS_EXECUTABLE_NO_BLANK_SKILLS',
        'maturity_gate':'SKILL_REGRESSION_AND_REAL_MATCH_REVIEW_REQUIRED'},'stats':stats,
        'characters':rows}, {'schema_version':'ji-structured-models/1.0','stats':stats,'characters':packets}


def build(root=ROOT):
    catalog,packet=collect(root)
    output=root/'模型/极系列建模';output.mkdir(parents=True,exist_ok=True)
    for row in catalog['characters']:
        if row['modeling_status']=='PARTIAL_SOURCE':
            from scripts.ji_sima_yi_partial import author
            path=output/'来源'/Path(row['template_id']+'.partial.json')
            path.parent.mkdir(parents=True,exist_ok=True)
            path.write_text(json.dumps(author(read(root/'模型'/row['original_source_path'])),ensure_ascii=False,indent=2)+'\n',encoding='utf8')
    for name,value in [('进度.json',catalog),('全量技能模型.json',packet)]:
        (output/name).write_text(json.dumps(value,ensure_ascii=False,indent=2)+'\n',encoding='utf8')
    stats=catalog['stats']
    lines=['# 极系列全量建模与运行状态','',
        f"范围：{stats['characters']}名 / {stats['skills']}技能。已有结构化模型：{stats['structured_characters']}名 / {stats['structured_skills']}技能；新增来源不完整的父技能模型：{stats['partial_characters']}名 / {stats['partial_skills']}技能。已安装运行时：{stats['runtime_characters']}名 / {stats['runtime_skills']}技能。",'',
        '本轮优先全极系列建模。标将源码与历史回放保留封存，不作为后续策略对抗阵容。结构化模型与可执行运行时单独计数；缺技能的角色不能以空白技能上场。', '',
        '“全量技能模型.json”包含所有已有IR的完整分支、时机、费用、目标、状态、次数、持续时间和派生card_needs。极司马懿新增父技能IR，但授予技能只有未绑定来源的引用；这些依赖没有执行器，不填造技能。AI输入为结构化数据；原文仍在来源档案。', '',
        '|角色|技能|结构化建模|模拟器执行|待解决的规则细节|',
        '|---|---|---|---|---|']
    labels={'STRUCTURED':'已有','STRUCTURED_WITH_RULE_GAPS':'已有，细节待补证','PARTIAL_SOURCE':'父技能已建模，子技能原文缺口阻塞'}
    for r in catalog['characters']:
        lines.append('|'+ '|'.join([r['name'],'、'.join(s['name'] for s in r['skills']),
            labels[r['modeling_status']], '已安装；不等于策略成熟' if r['execution_status']=='EXECUTABLE' else '尚未接入',
            '、'.join(r['rule_dependencies']) or '无单列来源缺口'])+'|')
    lines.extend(['','## 本轮接入与下一步','',
        '- 极孙尚香：枭捷、骄豪已可执行，有历史混合阵容对局证据；不等于全极阵容验证。',
        '- 极吕布：无双、虓虎新增运行时；重点验证双闪/双杀、多目标合法性和结算、一次阶段费用。',
        '- 极张飞：酣兴首个对己用牌与下次伤害、虎魄公开手牌后两种独立阶段次数已接入。',
        '- 极周瑜：英锐摸牌阶段结束与真实伤害击杀归属、持久谋略值、焚离选牌弃牌和可选顺序火伤已接入。',
        '- 极陆逊：谦谋实际弃牌与谋略值等手牌时摸牌；帷幄两种独立阶段次数、各自选弃、伤害后再加资源已接入。',
        '- 极小乔：同心平仄转移、转移后手牌比较、三类用牌转韵重置；韶颜回合限次已接入。',
        '- 极郭嘉：算略按当前回合上一张用牌转化、使用而非打出、资源费用和回合限次；定策开局及每回合末类型计数已接入。',
        '- 极蔡文姬：悲笳大小点数和韵律限定转化、同点数转韵重置；思赋本回合已用/未用点数两种独立阶段次数与隐藏牌堆随机获得已接入。',
        '- 极关羽：翊汉单牌展示与目标交牌/受杀选择；武威递增费用、真实弃牌点数比较、雷伤与奋武额度已接入。',
        '- 极马超：弃袍目标选择弃全部装备或本回合非锁定技失效并禁此次响应；追袭无坐骑距离视为1、全员范围检查与结束阶段杀已接入。',
        '- 极吕布“获得一张杀”目前按牌堆顺序取第一张同名牌，不开放牌堆选择；不是随机获得，也不让算法观看牌堆。原文未指定选牌方式，此约定单独保留供核对。',
        '- 后续优先补齐不同的可执行极将，按共用机制接入：韵律、谋略、逐鹿、奋武及挂起恢复；缺证的细节不靠猜测落地。',
        '- 极司马懿缺本模式奸雄、行殇、明鉴的具体技能原文；已有原文没有这些描述，不能套用标将同名技能。',
        '- 逐个验收：完整Skill IR → Runtime Compiler/card_needs → 真实结算与挂起恢复测试 → 全极阵容两局检查 → 有具体反例再改算法。',
        f"- 当前已具备{stats['runtime_characters']}名不同可执行极将；真实对局结果另见模拟日志，不用安装数量代替对局验收。",''])
    (output/'进度.md').write_text('\n'.join(lines),encoding='utf8')
    return catalog


if __name__=='__main__':print(json.dumps(build()['stats'],ensure_ascii=False))
