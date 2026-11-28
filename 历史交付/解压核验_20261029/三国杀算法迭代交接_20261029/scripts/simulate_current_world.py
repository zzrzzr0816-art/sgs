"""Offline full-match rule demonstration. Never presented as model inference."""
import argparse
from dataclasses import asdict
import json
from pathlib import Path
import sys
import time

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))
from world_model import GameWorld
from scripts.simulate_agent_match import pick
from scripts.summarize_reactive_matches import audits


def choose(obs,actions):
    enemies=set(obs['identity']['living_enemies'])
    # A deterministic example chooser lives outside the world; it sees no hidden cards.
    for a in actions:
        answer=a['parameters'].get('answer')
        if isinstance(answer,dict) and answer.get('activate'):
            if answer.get('target') in enemies or ('target' not in answer and answer.get('cards')): return a
    for a in actions:
        answer=a['parameters'].get('answer')
        if isinstance(answer,dict) and answer.get('name') in ('杀','火杀','雷杀') and set(answer.get('targets',[]))<=enemies:
            return a
    for a in actions:
        if a['type']=='USE_EQUIPMENT': return a
    return pick(obs,actions)


def main():
    parser=argparse.ArgumentParser(); parser.add_argument('--seed',type=int,default=13)
    parser.add_argument('--output',default='当前模型离线完整对局'); args=parser.parse_args()
    output=ROOT/'模拟日志'/args.output; output.mkdir(parents=True,exist_ok=True)
    path=output/'match.json'
    if path.exists():raise RuntimeError('Existing report; choose another output directory')
    w=GameWorld(['标/虎/张飞','神话/风/张角','标/虎/赵云','标/主/刘备'],seed=args.seed)
    report={'driver':'OFFLINE_DETERMINISTIC_DEMO_CHOOSER','model_calls':0,'training_eligible':False,
            'scope':'Rule execution and replay only; no model accuracy or inference latency measurement.',
            'seed':args.seed,'templates':w.initial_templates,'template_versions':w.template_versions,
            'profile':w.PROFILE,'status':'RUNNING','records':[]}
    started=time.perf_counter()
    def save():
        report.update(match=dict(w.match_state),turns=w.turn_state['number'],steps=len(report['records']),
                      wall_seconds=round(time.perf_counter()-started,3))
        path.write_text(json.dumps(report,ensure_ascii=False,indent=2),encoding='utf8')
    save()
    try:
        for number in range(2000):
            if w.match_state['ended']:break
            for pid in w.seat_order:
                actions=w.legal_actions(pid)
                if actions:break
            else:raise RuntimeError('Nonterminal world has no legal action')
            obs=w.observe(pid); a=choose(obs,actions); result=w.step(a)
            report['records'].append({'number':number+1,'actor':pid,'turn':obs['turn']['number'],
                'phase':obs['phase']['phase'],'identity':obs['identity'],'candidate_count':len(actions),
                'action':a,'result':result,'hp':{p:s.hp for p,s in w.players.items()}})
            if len(report['records'])%25==0:save()
        if not w.match_state['ended']:raise RuntimeError('Safety bound reached')
        report['replay_equal']=w.digest()==w.replay().digest()
        if not report['replay_equal']:raise RuntimeError('Replay mismatch')
        report['status']='COMPLETED'
    except Exception as e:
        report['status']='INCOMPLETE';report['error']=type(e).__name__+': '+str(e)
    report.update(commands=w.commands,events=[asdict(e) for e in w.events],final_digest=w.digest())
    report['retaliation']=audits(report)
    report['skill_events']={s['skill_id']:sum(e.skill==s['skill_id'] for e in w.events)
        for t in w.templates.values() for s in t['skills']}
    save()
    names={pid:w.players[pid].character.template_id.split('/')[-1] for pid in w.players}
    lines=['# 当前模型离线完整对局','',
        '驱动：离线固定选择器，模型调用0次，不是模型实战，不用于训练资格或推理准确率。','',
        '阵容：P1张飞＋P4刘备（队伍0）；P2张角＋P3赵云（队伍1）。',
        f"状态：{report['status']}；回合数：{report['turns']}；行动数：{report['steps']}；回放一致：{report.get('replay_equal')}。",'',
        f"最终血量：{ {p:s.hp for p,s in w.players.items()} }；胜方队伍：{w.match_state['winner']}。",'',
        '## 行动日志','', '|步|回合|行动者|动作|参数|血量|','|---|---|---|---|---|---|']
    for row in report['records']:
        a=row['action'];params=json.dumps(a['parameters'],ensure_ascii=False,separators=(',',':')).replace('|','\\|')
        lines.append(f"|{row['number']}|{row['turn']}|{row['actor']}{names[row['actor']]}|{a['type']}|{params}|{row['hp']}|")
    lines+=['','## 雷击结算记录','',json.dumps(report['retaliation'],ensure_ascii=False,indent=2)]
    (output/'对局日志.md').write_text('\n'.join(lines)+'\n',encoding='utf8')
    print(json.dumps({k:report[k] for k in ('status','turns','steps','match','wall_seconds','replay_equal','skill_events') if k in report},ensure_ascii=False))


if __name__=='__main__':main()
