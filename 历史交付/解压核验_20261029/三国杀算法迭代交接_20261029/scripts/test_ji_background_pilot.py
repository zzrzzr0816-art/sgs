"""Bounded 10-call pilot: two fixed Qing Shi windows, no global rollout."""
from pathlib import Path
from dataclasses import replace
from copy import deepcopy
from threading import Event
import json,sys,time,argparse
import requests
ROOT=Path(__file__).resolve().parents[1];sys.path.insert(0,str(ROOT))
from decision_engine.model_policy import AIConfig,ChatProvider,ModelPolicy
from decision_engine.background_routes import BackgroundRoutes
from decision_engine.rules import RuleLibrary
from decision_engine.match_demo import initial_state
from decision_engine.resolution import ResolutionSimulator
from decision_engine.ji_zhangchunhua import GID

def card(uid,name):return {'uid':uid,'name':name,'suit':'heart','rank':2}
def cases():
    result=[]
    for defensive in (False,True):
        s=initial_state(20261006);s['hands']={pid:[] for pid in s['players']}
        for p in s['players'].values():p['skill_state']='none_confirmed_fixture'
        s['players']['P1'].update(general_id=GID,skill_state='user_text_enabled',hp=1 if defensive else 2,max_hp=4,ji_qingjue_used=defensive)
        s['deck']=[card('draw'+str(i),'杀') for i in range(20)]
        s['hands']['P1']=[card('flash','闪')] if defensive else [card('attack','杀'),card('peach','桃')]
        s['hands']['P2']=[card('attack','杀')] if defensive else [card('unknown1','闪'),card('unknown2','闪')]
        s['players']['P2']['hp']=1
        s['current_player']='P2' if defensive else 'P1'
        sim=ResolutionSimulator(s);actor=s['current_player'];target='P1' if defensive else 'P2'
        action=next(a for a in sim.legal_actions(actor) if a.get('effective_card_name')=='杀' and a['targets']==[target]);sim.apply(action)
        options=sim.legal_actions('P1');recommended=[a['candidate_id'] for a in options if a['type']==('decline_skill' if defensive else 'activate_skill')]
        result.append({'case_id':'defend_keep_only_dodge' if defensive else 'attack_strip_all_defense', 'actor':'P1','snapshot':deepcopy(sim.state),'legal_candidates':options,
            'recommended':recommended,'severe':[a['candidate_id'] for a in options if defensive and a['type']=='activate_skill'],
            'key_reason':'清绝已用，1血仅一闪；发动会先弃唯一闪，挨杀濒死，无可见救援，伤害后摸牌不能当预先防御。' if defensive else 'X=2，对方恰2手牌；发动先弃完防御，当前杀可制造确定伤害；自己少于X全弃，实际伤害后摸2，空手记录支持绝决。',
            'fixture_scope':'max_hp=4 explicitly supplied test parameter, not source fact; enemy card identities hidden from model',
            'public_history':[]})
    return result

def transport(cfg, captured, done):
    def complete(payload):
        start=time.monotonic()
        captured['request']={'max_tokens':payload['max_tokens'],'thinking':payload.get('thinking'),'reasoning_effort':payload.get('reasoning_effort'),'input_chars':sum(len(m['content']) for m in payload['messages'])}
        try:
            response=requests.post(cfg.base_url.rstrip('/')+'/chat/completions',json=payload,headers={'Authorization':'Bearer '+cfg.api_key},timeout=(8,55),allow_redirects=False)
            if 300<=response.status_code<400:raise RuntimeError('redirect_rejected')
            captured['http_status']=response.status_code
            if response.status_code>=400:captured['http_error_body']=response.text[:1000]
            response.raise_for_status();body=response.json();captured['usage']=deepcopy(body.get('usage',{}));choice=body['choices'][0]
            captured['finish_reason']=choice.get('finish_reason');captured['reasoning_observed']=bool(choice['message'].get('reasoning_content'))
            try:captured['returned_json']=json.loads(choice['message'].get('content') or '')
            except ValueError:captured['returned_json']=None
            return body
        except Exception as error:captured['error_type']=type(error).__name__;raise
        finally:captured['elapsed_ms']=round((time.monotonic()-start)*1000);done.set()
    return complete

def run():
    parser=argparse.ArgumentParser();parser.add_argument('--output',default='ji_background_pilot_20261006_final');parser.add_argument('--case');parser.add_argument('--advisory-only',action='store_true');parser.add_argument('--generation-tokens',type=int,default=8192);args=parser.parse_args()
    if Path(args.output).name!=args.output:raise ValueError('output must be a log directory name')
    out=ROOT/'logs'/args.output;out.mkdir(exist_ok=True)
    if (out/'report.json').exists():raise RuntimeError('report_exists_do_not_overwrite_or_spend_again')
    cfg=AIConfig.from_env(max_calls=1);library=RuleLibrary(ROOT/'generals');fixtures=cases()
    if args.case:fixtures=[c for c in fixtures if c['case_id']==args.case]
    if not fixtures:raise ValueError('unknown case')
    modes=('background_advisory',) if args.advisory_only else ('baseline','background_advisory')
    (ROOT/'fixtures/ji_qingshi_benchmark.json').write_text(json.dumps(cases(),ensure_ascii=False,indent=2),encoding='utf-8')
    report={'model':cfg.model,'max_calls':len(fixtures)*(1+2*len(modes)),'background':[],'rows':[],
      'scope':'2 fixed windows x 2 repeats x baseline/advisory; 2 background jobs. Offline warmup waits for plan; does not prove enough opponent-turn time or winrate.',
      'foreground':'7s budget, no thinking, model always selects latest legal candidate','background_config':{'effort':'high','generation_tokens':args.generation_tokens,'timeout_seconds':55},'transport':'requests TLS verification on, redirects off, no retries'}
    def save():(out/'report.json').write_text(json.dumps(report,ensure_ascii=False,indent=2),encoding='utf-8')
    planners={}
    for case in fixtures:
        captured={};done=Event();bgcfg=replace(cfg,reasoning_effort='high',reasoning_max_tokens=args.generation_tokens,reasoning_timeout_seconds=55)
        bg=BackgroundRoutes(ChatProvider(bgcfg,transport(bgcfg,captured,done)),library,max_age_seconds=180)
        bg.prepare(case['snapshot'],case['actor']);bg.last_thread.join(58)
        if bg.last_thread.is_alive():raise RuntimeError('background_still_running_stop')
        report['background'].append({'case_id':case['case_id'],'audit':deepcopy(bg.audit),'provider_observation':deepcopy(captured)});planners[case['case_id']]=bg;save()
        print(json.dumps({'background':case['case_id'],'status':bg.audit[-1]['status'],'elapsed_ms':bg.audit[-1]['elapsed_ms']},ensure_ascii=True),flush=True)
        if bg.audit[-1]['status']!='ready' and args.advisory_only:continue
        for repeat in range(2):
            for mode in modes:
                captured={};done=Event();fgcfg=replace(cfg,lean_decisions=True,compact_decisions=True,realtime_actions=True,realtime_reasoning=False,review_counterattacks=False,hand_utilization_trial=False,action_budget_seconds=7)
                policy=ModelPolicy(ChatProvider(fgcfg,transport(fgcfg,captured,done)),library,planning=False,reasoning=False)
                start=time.monotonic();row={'case_id':case['case_id'],'mode':mode,'repeat':repeat}
                try:
                    if mode=='baseline':a,meta=policy.choose(case['snapshot'],case['actor'],case['legal_candidates'],[])
                    else:a,meta=bg.choose(policy,case['snapshot'],case['actor'],case['legal_candidates'],[])
                    row.update(candidate_id=a['candidate_id'],decision=meta,source=meta['source'])
                except Exception as error:row.update(source='error',error=str(error))
                row['elapsed_ms']=round((time.monotonic()-start)*1000)
                if not done.is_set():done.wait(58)
                if not done.is_set():raise RuntimeError('late_request_pending_stop')
                row['provider_observation']=deepcopy(captured);row['guidance_available']=bool(policy.route_guidance)
                row['valid_within_7s']=row['source']=='llm' and row['elapsed_ms']<=7000
                row['recommended']=row['source']=='llm' and row.get('candidate_id') in case['recommended']
                row['severe']=row['source']=='llm' and row.get('candidate_id') in case['severe']
                if policy.audit:row['model_packet']=policy.audit[-1].get('visible_request')
                report['rows'].append(row);save()
                print(json.dumps({k:row[k] for k in ('case_id','mode','repeat','source','elapsed_ms','valid_within_7s','recommended','severe','guidance_available')},ensure_ascii=True),flush=True)
    report['summary']={mode:{'valid_7s':sum(r['valid_within_7s'] for r in report['rows'] if r['mode']==mode),'recommended':sum(r['recommended'] for r in report['rows'] if r['mode']==mode),'severe':sum(r['severe'] for r in report['rows'] if r['mode']==mode),'calls':sum(r['mode']==mode for r in report['rows'])} for mode in modes}
    save();print(json.dumps(report['summary']),flush=True)

if __name__=='__main__':run()
