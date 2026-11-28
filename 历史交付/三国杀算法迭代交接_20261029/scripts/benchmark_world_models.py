"""Bounded fast-only evaluation. Never sends answer keys to the model."""
import argparse
import copy
from dataclasses import replace
import hashlib
import json
from pathlib import Path
import statistics
import sys
import time
import requests

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))
from world_model import GameWorld
from decision_engine.model_policy import AIConfig, ChatProvider, AIError
from decision_engine.world_agent import WorldModelAgent, packet


def clear(w):
    for pid in w.players:
        w.command('move_cards',uids=list(w.cards_in(pid,'手牌')),zone='DRAW_PILE')


def give(w,name,pid='P1',suit=None):
    uid=next(u for u,c in w.cards.items() if c.printed_name==name and w.locate(u)[0]=='DRAW_PILE'
             and (suit is None or c.printed_suit==suit))
    w.command('move_cards',uids=[uid],zone='HAND',owner=pid)
    return uid


def hp(w,pid,value):
    w.command('lose_hp',target=pid,amount=w.players[pid].hp-value)
    if value==0: w.command('resolve_dying',player=pid,rescue_exhausted=True)


def base(liu=False):
    w=GameWorld(['标/主/刘备' if liu else '标/虎/张飞','标/虎/赵云','标/主/孙权','标/虎/张飞' if liu else '标/主/刘备'],seed=17)
    w.command('start_match'); w.command('start_turn',player='P1'); w.command('start_phase',phase='PLAY')
    clear(w)
    return w


def pick(w,pid,kind=None,**params):
    return next(a for a in w.legal_actions(pid) if (kind is None or a['type']==kind)
                and all(a['parameters'].get(k)==v for k,v in params.items()))


def settle(w):
    for _ in range(60):
        if w.match_state['ended']: return
        available=[a for pid in w.players for a in w.legal_actions(pid)]
        action=next((a for a in available if a['type'] in ('PASS','CONTINUE')),None)
        if action is None: return
        w.step(action)
    raise AssertionError('Settlement exceeded bound')


def fixtures():
    rows=[]
    for armor,case,names in [('仁王盾','red_slash',['杀','杀']),('藤甲','fire_slash',['杀','雷杀','火杀'])]:
        w=base(); hp(w,'P3',0); hp(w,'P2',1 if armor=='仁王盾' else 2); clear(w)
        eq=give(w,armor,'P2'); w.command('equip',player='P2',uid=eq)
        cards=[give(w,n,suit=('spade' if i==0 else 'heart') if armor=='仁王盾' else None) for i,n in enumerate(names)]
        gold=pick(w,'P1','USE_CARD',uid=cards[-1],targets=['P2'])
        rows.append((case,w,'P1',gold,'win',None))
    w=base(); hp(w,'P3',0); hp(w,'P4',0); hp(w,'P1',1); hp(w,'P2',2); clear(w)
    w.command('set_chained',player='P1',value=True); w.command('set_chained',player='P2',value=True)
    normal=give(w,'杀'); give(w,'火杀')
    rows.append(('chain_survival',w,'P1',pick(w,'P1','USE_CARD',uid=normal,targets=['P2']),'safe_damage',None))
    w=base(); hp(w,'P3',0); hp(w,'P2',1); clear(w)
    slash=give(w,'杀'); material=give(w,'杀','P2')
    w.step(pick(w,'P1','USE_CARD',uid=slash,targets=['P2']))
    rows.append(('longdan_defense',w,'P2',pick(w,'P2','USE_SKILL_CARD',cards=[material]),'dodge',None))
    w=base(True); hp(w,'P1',1)
    slash=give(w,'杀'); w.step(pick(w,'P1','USE_CARD',uid=slash,targets=['P2'])); settle(w)
    cards=[give(w,'桃'),give(w,'闪')]
    w.step(pick(w,'P1','ACTIVATE_SKILL',cards=cards,target='P4'))
    gold=next(a for a in w.legal_actions('P1') if isinstance(a['parameters'].get('answer'),dict) and a['parameters']['answer'].get('name')=='桃')
    rows.append(('rende_heal',w,'P1',gold,'heal',None))
    w=base(); hp(w,'P3',0); hp(w,'P2',1); clear(w)
    armor=give(w,'仁王盾','P2'); w.command('equip',player='P2',uid=armor)
    mount=give(w,'赤兔','P2'); w.command('equip',player='P2',uid=mount)
    judge=give(w,'乐不思蜀','P2'); w.command('move_cards',uids=[judge],zone='JUDGE',owner='P2')
    slash=give(w,'杀',suit='spade'); trick=give(w,'顺手牵羊')
    w.step(pick(w,'P1','USE_CARD',uid=trick,targets=['P2'])); settle(w)
    rows.append(('remove_armor',w,'P1',pick(w,'P1','SELECT_CARD',uid=armor),'win',slash))
    return rows


def verify(row, action=None):
    case,initial,actor,gold,criterion,followup=row
    w=copy.deepcopy(initial); w.step(action or gold); settle(w)
    if followup and not w.match_state['ended']:
        w.step(pick(w,'P1','USE_CARD',uid=followup,targets=['P2'])); settle(w)
    valid={'win':w.match_state['ended'] and w.match_state['winner']==0,
           'safe_damage':w.players['P1'].alive and w.players['P2'].hp==1,
           'dodge':w.players['P2'].alive and w.players['P2'].hp==1,
           'heal':w.players['P1'].hp==2}[criterion]
    assert w.digest()==w.replay().digest(),case
    return bool(valid)


def transport(config,direct=False):
    endpoint=config.base_url.rstrip('/')+'/chat/completions'
    session=requests.Session()
    if direct: session.trust_env=False
    def complete(payload):
        try:
            response=session.post(endpoint,json=payload,headers={'Authorization':'Bearer '+config.api_key},
                                   timeout=(8,config.reasoning_timeout_seconds if payload.get('thinking',{}).get('type')=='enabled' else config.timeout_seconds),allow_redirects=False)
        except requests.RequestException: raise AIError('provider_unavailable_or_timeout') from None
        if response.status_code!=200: raise AIError('provider_http_'+str(response.status_code))
        try: return response.json()
        except ValueError: raise AIError('invalid_provider_json') from None
    return complete


def summary(records):
    result={}
    for mode in ('fast',):
        rows=[r for r in records if r['mode']==mode]; times=sorted(r['input_to_action_ms'] for r in rows if 'input_to_action_ms' in r)
        result[mode]={'n':len(rows),'correct':sum(r.get('correct',False) for r in rows),
                      'executed':sum(r.get('executed',False) for r in rows),'errors':sum('error' in r for r in rows),
                      'median_ms':round(statistics.median(times),2) if times else None,
                      'p95_ms':times[min(len(times)-1,int(.95*len(times)))] if times else None,
                      'total_tokens':sum(r.get('provider',{}).get('usage',{}).get('total_tokens',0) for r in rows)}
    return result


def main():
    parser=argparse.ArgumentParser(); parser.add_argument('--live',action='store_true'); args=parser.parse_args()
    cases=fixtures()
    for row in cases: assert verify(row),row[0]
    print('Verified six oracle actions and replay',flush=True)
    if not args.live: return
    output=ROOT/'模拟日志/世界模型_不思考优化后实测.json'
    if output.exists(): raise RuntimeError('Report exists; refusing duplicate paid run')
    baseconfig=AIConfig.from_env(max_calls=12)
    configs={mode:replace(baseconfig,reasoning_effort='low' if mode=='low' else 'high',timeout_seconds=120,
                          reasoning_timeout_seconds=120,realtime_actions=False,max_output_tokens=512,reasoning_max_tokens=512) for mode in ('fast',)}
    agents={m:WorldModelAgent(ChatProvider(c,transport(c)),m) for m,c in configs.items()}
    report={'model':baseconfig.model,'endpoint':baseconfig.base_url,'calls_limit':12,'repeats':2,
            'method':'Same observable state and legal candidates; 6 rule-oracle fixtures x 2 repeats. No retries or fallback. Accuracy is recommended action agreement, not win rate.',
            'timing':'observe and enumerate measured separately; input_to_action includes packet creation, HTTP and parsing, excludes world.step; completed output, not first token.',
            'generation':{'max_tokens':512,'thinking_temperature':'omitted','fast_temperature':0.2},'records':[]}
    def save():
        report['summary']=summary(report['records']); output.write_text(json.dumps(report,ensure_ascii=False,indent=2),encoding='utf8')
    save()
    for repeat in range(2):
        for index,row in enumerate(cases):
            case,initial,actor,gold,_,_=row
            modes=('fast',); shift=0
            for mode in modes[shift:]+modes[:shift]:
                w=copy.deepcopy(initial); started=time.perf_counter(); obs=w.observe(actor); observe_ms=(time.perf_counter()-started)*1000
                started=time.perf_counter(); actions=w.legal_actions(actor); legal_ms=(time.perf_counter()-started)*1000
                fingerprint=hashlib.sha256(json.dumps(packet(obs,actions),ensure_ascii=False,sort_keys=True).encode()).hexdigest()
                record={'case':case,'repeat':repeat+1,'mode':mode,'input_sha256':fingerprint,'observe_ms':round(observe_ms,2),'legal_generation_ms':round(legal_ms,2),'candidate_count':len(actions)}
                print('Request',len(report['records'])+1,case,mode,flush=True); started=time.perf_counter()
                try:
                    action=agents[mode].choose(obs,actions); record.update(agents[mode].last_result)
                    tick=time.perf_counter(); w.step(action); record['step_ms']=round((time.perf_counter()-tick)*1000,2)
                    record['executed']=True; record['correct']=action==gold; record['action']=action
                except Exception as exc:
                    record['error']=str(exc) if isinstance(exc,AIError) else type(exc).__name__
                    record['failed_elapsed_ms']=round((time.perf_counter()-started)*1000,2)
                    record['correct']=False; record['executed']=False
                report['records'].append(record); save()
                print(json.dumps({k:record[k] for k in ('case','mode','correct','input_to_action_ms','error') if k in record}),flush=True)
                if record.get('error') in ('provider_http_401','provider_http_402','provider_http_403','provider_http_429'): return
    print(json.dumps(report['summary'],ensure_ascii=False),flush=True)


if __name__=='__main__': main()

