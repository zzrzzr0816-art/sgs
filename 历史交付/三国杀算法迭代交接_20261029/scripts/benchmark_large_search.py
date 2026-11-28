"""Compare fixed scenes with the recorded small budget and new defaults."""
import json
from pathlib import Path
import sys
ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT));sys.path.insert(0,str(ROOT/'tests'))
from scripts.benchmark_world_models import base,give,hp
from test_team_skill_chains import game
from decision_engine.aggressive_resource_search import AggressiveResourceSearch

def scenes():
    w=base();give(w,'杀');give(w,'酒');hp(w,'P2',2)
    yield '酒杀减员',w
    w=game('神话/风/张角');give(w,'杀');give(w,'闪','P4');give(w,'杀','P4',suit='spade')
    hp(w,'P2',2);hp(w,'P3',2)
    yield '队友雷击配合',w

def main():
    output=ROOT/'模拟日志/大预算搜索验证_20261008';output.mkdir(parents=True,exist_ok=True)
    rows=[]
    for name,w in scenes():
        for label,algo in [('小预算',AggressiveResourceSearch(samples=2,extra_actions=1,max_nodes=24,representatives=1,beam=2,max_depth=32,max_resolution_actions=40)),
                           ('大预算',AggressiveResourceSearch())]:
            before=w.digest();a,r=algo.choose(w,'P1')
            assert before==w.digest() and a in w.legal_actions('P1')
            rows.append({'scene':name,'profile':label,'action':a,'evaluation':r})
            (output/'验证.json').write_text(json.dumps({'status':'RUNNING','model_calls':0,'cases':rows},ensure_ascii=False,indent=2),encoding='utf8')
            print(name,label,r['elapsed_ms'],'ms','truncated',r['truncated_candidates'],'action',a['type'],a['parameters'],flush=True)
    (output/'验证.json').write_text(json.dumps({'status':'COMPLETED','model_calls':0,'cases':rows},ensure_ascii=False,indent=2),encoding='utf8')
    lines=['# 大预算搜索固定局面验证','', '同一公开局面比较小预算与新默认预算，未调用模型。没有策略准确率/最优性结论。','',
        '|局面|预算|毫秒|截断候选|实际搜索节点|','|---|---|---|---|---|']
    for row in rows:
        r=row['evaluation'];lines.append(f"|{row['scene']}|{row['profile']}|{r['elapsed_ms']}|{r['truncated_candidates']}|{sum(x['search_nodes'] for x in r['rankings'])}|")
    (output/'验证报告.md').write_text('\n'.join(lines)+'\n',encoding='utf8')

if __name__=='__main__':main()
