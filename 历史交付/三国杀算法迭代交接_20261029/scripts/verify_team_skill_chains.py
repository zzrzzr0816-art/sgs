"""Actual algorithm-driven ally response chains; no model calls or accuracy labels."""
from dataclasses import asdict
import json
from pathlib import Path
import sys
import time

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT));sys.path.insert(0,str(ROOT/'tests'))
from test_team_skill_chains import game,drive_resolution
from scripts.benchmark_world_models import give,hp
from decision_engine.aggressive_resource_search import AggressiveResourceSearch

def main():
    output=ROOT/'模拟日志/队友技能链验证_20261008';output.mkdir(parents=True,exist_ok=True)
    rows=[]
    for seed in (17,19,23):
        w=game('神话/风/张角',seed)
        give(w,'杀');give(w,'闪','P4');give(w,'杀','P4',suit='spade');hp(w,'P2',2);hp(w,'P3',2)
        algo=AggressiveResourceSearch(samples=3,extra_actions=0,max_nodes=240,beam=3)
        start=time.perf_counter();action,details=algo.choose(w,'P1')
        w.step(action);actions=[action]+drive_resolution(w,algo)
        row={'seed':seed,'initial_action':action,'evaluation':details,'actions':actions,
             'elapsed_ms':round((time.perf_counter()-start)*1000,2),
             'final_hp':{p:d.hp for p,d in w.players.items()},
             'dead_enemies':[p for p in ('P2','P3') if not w.players[p].alive],
             'replay_equal':w.digest()==w.replay().digest(),'events':[asdict(e) for e in w.events]}
        assert action['parameters'].get('targets')==['P4'] and row['dead_enemies'] and row['replay_equal']
        rows.append(row)
    (output/'验证.json').write_text(json.dumps({'model_calls':0,'cases':rows},ensure_ascii=False,indent=2),encoding='utf8')
    lines=['# 队友技能链验证','',
        'P1张飞＋P4张角，敌方P2/P3均2血。张角已知持有闪和黑桃改判材料。使用真实算法决策与世界结算。',
        '三个种子均选择杀队友，并通过闪、雷击及必要的鬼道使敌方减员；均回放一致。不是胜率或最优性证明。','',
        '|种子|整段毫秒|减员敌方|最终体力|','|---|---|---|---|']
    for r in rows:lines.append(f"|{r['seed']}|{r['elapsed_ms']}|{r['dead_enemies']}|{r['final_hp']}|")
    (output/'验证报告.md').write_text('\n'.join(lines)+'\n',encoding='utf8')
    print(json.dumps([{k:r[k] for k in ('seed','elapsed_ms','dead_enemies','replay_equal')} for r in rows],ensure_ascii=False))

if __name__=='__main__':main()
