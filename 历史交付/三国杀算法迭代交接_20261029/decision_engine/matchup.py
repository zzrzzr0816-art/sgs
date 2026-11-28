"""Skill dossiers and matchup facts derived only from the observation."""
from .skills import IMPLEMENTED_GENERALS,SOURCE_HASHES,REVISION
from .strategy_handbook import strategy_hints

def skill_dossiers(visible,library):
    dossiers=[]
    for pid,p in visible['players'].items():
        if not p.get('alive'):continue
        gid=p.get('general_id')
        entry=library.get_general(gid,product_id='wechat_miniprogram_target',ruleset_version=REVISION,
                                 mode_id='2v2',skill_revision=p.get('skill_revision')) if gid else None
        if not entry:
            dossiers.append({'player':pid,'general_id':gid,'relation':'ally' if pid in visible['team'] else 'enemy',
                             'skills':[],'rules_status':'unknown','execution_supported':False})
            continue
        dossiers.append({'player':pid,'general_id':gid,'general':entry['display_name'],
            'relation':'self' if pid==visible['actor'] else 'ally' if pid in visible['team'] else 'enemy',
            'skills':[{k:s[k] for k in ('skill_id','display_name','rule_text')} for s in entry['skills']],
            'source_issues':entry.get('source_issues',[]),'mechanism_notes':entry.get('source_notes',[]),'rules_status':'user_supplied',
            'source_sha256':entry['source']['sha256'],
            'strategy_hints':strategy_hints(entry),
            'execution_supported':gid in IMPLEMENTED_GENERALS and entry['source']['sha256']==SOURCE_HASHES[gid]})
    return dossiers

def matchup_facts(visible,candidates,dossiers):
    facts=[];actor=visible['actor'];players=visible['players']
    for d in dossiers:
        if not d['execution_supported']:continue
        pid=d['player'];gid=d['general_id'];p=players[pid]
        if gid=='standard.zhang_fei':
            facts.append({'player':pid,'skill_id':gid+'.skill_1','fact':'咆哮无杀次数限制；敌方牌名未知，不能只按一张杀预留防御，也不能把手牌数当确定杀数。'})
        elif gid=='standard.huang_gai':
            facts.append({'player':pid,'skill_id':gid+'.skill_1','hp':p['hp'],
                          'fact':'苦肉先失去体力，存活再摸牌；压低其血线可能限制过牌，但伤害后仍可能有救援。失去体力不是伤害。'})
        elif gid=='standard.sun_quan':
            facts.append({'player':pid,'skill_id':gid+'.skill_1','fact':'制衡可把当前难用的牌换成未知牌；削弱手牌会减少换牌资源，但不能推断其换到什么牌。'})
        elif gid=='standard.huang_zhong':
            facts.append({'player':pid,'skill_id':gid+'.skill_1','fact':'烈弓杀无距离限制，指定目标时比较扣除杀成本后的手牌；满足条件禁闪，防具免伤和救援仍须分别检查。'})
        elif gid=='limited.谋刘赪':
            facts.append({'player':pid,'skill_ids':[gid+'.skill_1',gid+'.skill_2'],'public_marks':p.get('marks'),
                'fact':'椎为两技能共用、跨回合保留的标记；每个杀/普通锦囊的角色目标加1，每次牌结算结束满2仅扣2、必摸1，再可选拆/无次数限制杀。虚拟拆/杀同样积标记；重铸和延时锦囊不积标记。额外杀仍受距离、防具和闪影响；无次数限制表示发动时可超过次数，不表示这张杀不计入次数。自身出牌阶段莺舞杀令slash_used加1，之后手牌普通杀仍检查次数，回合外不占当前玩家次数。'})
    checks=[]
    supported={d['player']:d['general_id'] for d in dossiers if d['execution_supported']}
    if supported.get(actor)=='standard.huang_zhong':
        own=len(visible['visible_hands'][actor]);ownuids={c['uid'] for c in visible['visible_hands'][actor]}
        for a in candidates:
            if a.get('effective_card_name') not in ('杀','火杀','雷杀') or a['type']!='use_card':continue
            costs=a.get('subcards') or ([a['card_uid']] if a.get('card_uid') else [])
            after=own-len(set(costs)&ownuids)
            for target in a.get('targets',[]):
                count=players[target].get('hand_count')
                checks.append({'candidate_id':a['candidate_id'],'target':target,'source_hand_count_after_cost':after,
                    'target_hand_count':count,'liegong_forbids_dodge':after>=count if type(count) is int else None})
    return {'skill_effect_facts':facts,'current_attack_checks':checks,
            'instructions':'这些是公开条件核算，不是策略推荐。逐人考虑技能和装备；禁闪不等于无视防具，不把未知手牌当已知。'}
