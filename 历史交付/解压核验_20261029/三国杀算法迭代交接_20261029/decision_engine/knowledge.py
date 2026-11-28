"""Version-pinned strategy drafts and failure patterns, separate from rule facts."""
from copy import deepcopy
from functools import lru_cache
from pathlib import Path
import json

ROOT=Path(__file__).resolve().parents[1]

class KnowledgeLibrary:
    def __init__(self,directory=None):
        directory=Path(directory or ROOT/'knowledge')
        self.public=json.loads((directory/'public.json').read_text(encoding='utf-8'))
        self.packs={}
        for path in (directory/'generals').glob('*.json'):
            pack=json.loads(path.read_text(encoding='utf-8'))
            if pack['general_id'] in self.packs:raise ValueError('duplicate_knowledge_pack')
            self.packs[pack['general_id']]=pack

    def context(self,visible,candidates,dossiers,scope="window"):
        if scope not in {"window","lineup"}:raise ValueError("unknown_knowledge_scope")
        actor=visible['actor'];players=visible['players'];w=visible['response_window']
        window='dying' if players[actor]['hp']<=0 else 'response' if w.get('active') else 'finish' if visible['current_phase']=='finish' else 'play'
        out={'retrieval_scope':scope,'version':self.public['version'],'evidence_status':'strategy_draft_not_rule_text',
             'PUBLIC':[r['text'] for r in self.public['principles'] if scope=='lineup' or 'all' in r['windows'] or window in r['windows']],
             'SELF':[],'ALLY':[],'ENEMY':[],'INTERACTION':[],'MISTAKES':[],'missing_packs':[]}
        applicable={}
        for d in dossiers:
            pid=d['player'];p=players[pid]
            if p.get('skill_state')!='user_text_enabled':continue
            pack=self.packs.get(p.get('general_id'))
            if not pack or pack['skill_revision']!=p.get('skill_revision') or pack['source_sha256']!=d.get('source_sha256'):
                out['missing_packs'].append({'player':pid,'general_id':p.get('general_id')});continue
            relation='SELF' if pid==actor else 'ALLY' if pid in visible['team'] else 'ENEMY'
            section={'SELF':'use','ALLY':'ally','ENEMY':'counter'}[relation]
            notes=[r['text'] for r in pack[section] if scope=='lineup' or window in r['windows']]
            out[relation].append({'player':pid,'general_id':pack['general_id'],'knowledge':notes})
            applicable[pid]=pack
            if relation=='ENEMY' and window=='play':
                options=[]
                for a in candidates:
                    if pid not in a.get('targets',[]):continue
                    name=a.get('effective_card_name')
                    tag='下牌' if name in {'过河拆桥','顺手牵羊'} else '直伤' if name in {'火攻','决斗'} else None
                    if tag and tag in pack['counter_tags']:
                        options.append({'candidate_id':a['candidate_id'],'tag':tag,'condition':'仅合法机制匹配，仍核对费用、响应与额外收益；不是推荐动作。'})
                if options:out['INTERACTION'].append({'enemy':pid,'mechanism_matches':options})
        flags=[]
        own=players[actor]
        if actor in applicable and own.get('general_id')=='ji.张春华' and w.get('skill_choice','').startswith('ji_zch_'):
            ids=[a['candidate_id'] for a in candidates if a.get('source_skill')=='ji.张春华.skill_2' and a['type']=='activate_skill']
            incoming=w.get('card_name') in {'杀','火杀','雷杀'} and w.get('source')!=actor and actor in w.get('qingshi_card_targets',[])
            hand=visible['visible_hands'].get(actor,[]);resources=hand+own.get('equipment',[])
            x=w.get('qingshi_x')
            forced_empty=type(x) is int and len(resources)<=x and any(c['name']=='闪' for c in hand)
            critical=incoming and forced_empty and own['hp']<=1 and own.get('ji_qingjue_used') is True
            flags.append({'pattern_id':'FUTURE_REWARD_UNREACHABLE','severity':'CRITICAL' if critical else 'CHECK',
                          'candidate_ids':ids,'current_facts':{'incoming_used_card':incoming,'discard_all_resources_if_activated':forced_empty,'hp':own['hp'],'qingjue_used':own.get('ji_qingjue_used')},
                          'timeline':'情逝支付→当前牌响应/伤害→濒死与救援→存活后才可能等到回合结束绝决。弃牌不会撤销已经使用的杀。',
                          'uncertainty':'可见救援与其他伤害修正仍须核对；警告不等于程序禁止该动作。'})
            if own.get('ji_qingjue_used'):flags.append({'pattern_id':'RECOVERY_RESOURCE_ALREADY_USED','severity':'CHECK','candidate_ids':ids})
        for pid,pack in applicable.items():
            if pid not in visible['team'] and pack['general_id']=='boundary.界张角' and not players[pid].get('turn_disabled_nonlocked'):
                ids=[a['candidate_id'] for a in candidates if a.get('effective_card_name') in {'杀','火杀','雷杀'} and pid in a.get('targets',[])]
                bagua=any(c['name']=='八卦阵' for c in players[pid].get('equipment',[]))
                if ids and (players[pid].get('hand_count',0)>0 or bagua):
                    flags.append({'pattern_id':'RESPONSE_COUNTER_OMISSION','severity':'HIGH','candidate_ids':ids,'timeline':'闪响应→雷击→判定/鬼道→伤害与救援；无法仅按逼一张闪计收益。'})
        for flag in flags:
            pattern=next(p for p in self.public['mistake_patterns'] if p['id']==flag['pattern_id'])
            out['MISTAKES'].append({**deepcopy(flag),'check':pattern['check']})
        out['scope']='仅当前在场且版本匹配的知识包；标签与策略是推断，原始规则、合法候选与当前状态优先。'
        return out

@lru_cache(maxsize=1)
def default_knowledge():return KnowledgeLibrary()
