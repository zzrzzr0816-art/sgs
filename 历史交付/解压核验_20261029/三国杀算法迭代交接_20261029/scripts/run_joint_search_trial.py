"""One inspectable real-engine game, not a win-rate benchmark."""
import argparse
import json
from pathlib import Path
import sys
import threading
import time
ROOT=Path(__file__).resolve().parents[1];sys.path.insert(0,str(ROOT))
from simulator.sim_gui import MatchRunner,JI_DEFAULT_LINEUP,validate_active_lineup
from decision_engine.joint_search_policy import JointSearchPolicy

def main():
    p=argparse.ArgumentParser();p.add_argument('--seed',type=int,default=17);p.add_argument('--tag',default='');p.add_argument('--max-turns',type=int,default=0)
    p.add_argument('--audit-existing',type=Path)
    for i,tid in enumerate(JI_DEFAULT_LINEUP,1):p.add_argument('--p'+str(i),default=tid)
    args=p.parse_args()
    lineup=[args.p1,args.p2,args.p3,args.p4];validate_active_lineup(lineup)
    folder=ROOT/'模拟日志/联合搜索调试';folder.mkdir(exist_ok=True)
    decisions=[]
    def emit(item):
        if item[0]=='__UPDATE__' and item[1].get('action') and args.max_turns:
            if runner.trace.frames[-1]['state']['turn_state']['number']>args.max_turns:
                runner.stop.set()
        if item[0]=='__UPDATE__' and item[1].get('decision'):
            decisions.append(item[1])
            if len(decisions)%20==0:
                state=runner.trace.frames[-1]['state']
                print(json.dumps(dict(decisions=len(decisions),record=item[1]['id'],turn=state['turn_state']['number'],hp={pid:p['hp'] for pid,p in state['players'].items()}),ensure_ascii=False),flush=True)
    if args.audit_existing:
        from types import SimpleNamespace
        path=args.audit_existing.with_suffix('.md');data=json.loads(args.audit_existing.read_text(encoding='utf8'))
        if data.get('schema_version')!='sgs-simulator-replay/1.0':raise ValueError('Not a recorded simulator game')
        runner=SimpleNamespace(trace=SimpleNamespace(frames=data['frames'],cards=data['cards'],records=data['records']),lines=[r['text'] for r in data['records']])
        decisions=[r for r in data['records'] if r.get('decision') and r.get('action')];args.seed=data['frames'][0]['state']['seed']
    else:
        runner=MatchRunner(lambda line:None,threading.Event(),record_emit=emit)
        runner.plugin_builders={'joint_search_v1':lambda:JointSearchPolicy()}
        runner.play(lineup,['joint_search_v1','play_policy'],args.seed,1)
        path=folder/f'seed_{args.seed}{args.tag}.md';path.write_text('\n'.join(runner.lines),encoding='utf-8');runner.trace.export(path)
    audits=[];suspects=[]
    for r in decisions:
        before=runner.trace.frames[r['before_id']]['state'];after=runner.trace.frames[r['after_id']]['state']
        a=r['action'];pid=a['actor'];own=before['players'][pid];uids=[a['parameters'].get('uid')]+a['parameters'].get('cards',[])
        spent=[runner.trace.cards[u]['name'] for u in uids if isinstance(u,str) and u in runner.trace.cards]
        entry=dict(record=r['id'],turn=before['turn_state']['number'],actor=pid,text=r['text'],spent=spent,decision=r['decision'],
            own_hand=[c['name'] for c in own['zones']['HAND']],hp_before={k:v['hp'] for k,v in before['players'].items()},hp_after={k:v['hp'] for k,v in after['players'].items()})
        audits.append(entry)
        if any(n in ('杀','火杀','雷杀') for n in spent) and any(before['players'][target]['team']==own['team'] for target in (a['parameters'].get('targets') or [])):
            suspects.append(dict(kind='FRIENDLY_ATTACK_REVIEW',**entry))
        if r['decision']['elapsed_ms']>1200:suspects.append(dict(kind='SLOW_DECISION',**entry))
    summary=dict(seed=args.seed,terminal=runner.trace.frames[-1]['state']['match_state'],actions=sum(bool(r.get('action')) for r in runner.trace.records),
        decisions=len(audits),search_completed=sum(r['decision']['completed_round'] for r in audits),changed=sum(r['decision']['changed'] for r in audits),
        max_ms=max((r['decision']['elapsed_ms'] for r in audits),default=0),suspects=suspects,
        errors=[s for s in runner.lines if '异常' in s or '降级次数' in s or '中止' in s],audit=audits)
    path.with_suffix('.audit.json').write_text(json.dumps(summary,ensure_ascii=False,indent=2),encoding='utf-8')
    print(json.dumps({k:v for k,v in summary.items() if k not in ('audit','suspects')},ensure_ascii=False),flush=True)
if __name__=='__main__':
    main()
    import subprocess
    subprocess.run([sys.executable,'-X','utf8',str(ROOT/'scripts/sync_ji_progress.py')],check=True)
