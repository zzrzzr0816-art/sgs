"""Summarize already played local games; never run or alter their state/actions."""
import json
import sys
from collections import Counter
from datetime import datetime
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1];sys.path.insert(0,str(ROOT))
from simulator.replay import ReplayTrace
from scripts.build_ji_model_catalog import build

def main():
    folder=ROOT/'模拟日志/联合搜索调试';rows=[]
    for seed,batch in [(28,'six'),(29,'six'),(30,'eight'),(31,'eight')]:
        for version in ['before','final']:
            stem=f'seed_{seed}_{batch}_ji_{version}'
            data=json.loads((folder/(stem+'.json')).read_text(encoding='utf8'))
            audit=json.loads((folder/(stem+'.audit.json')).read_text(encoding='utf8'))
            # Older formatting omitted dynamic transformation output. Preserve all
            # recorded states, actions and timings; only make the label explicit.
            for record in data['records']:
                output=record.get('action',{}).get('parameters',{}).get('name')
                if record.get('action',{}).get('type')=='USE_SKILL_CARD' and output and '转化为【' not in record['text']:
                    record['text']=record['text'].replace(' 材料：',f' 转化为【{output}】 材料：',1)
            trace=ReplayTrace();trace.cards=data['cards'];trace.frames=data['frames'];trace.records=data['records']
            path=folder/(stem+'.md');path.write_text('\n'.join(r['text'] for r in data['records'])+'\n',encoding='utf8');trace.export(path)
            actions=[r for r in data['records'] if r.get('action')]
            skill_counts=Counter(r['action']['parameters'].get('skill') for r in actions if r['action']['parameters'].get('skill'))
            totals=[sum(r.get('timing',{}).get(k,0) for k in ('legal_actions_ms','decision_ms','settlement_ms')) for r in actions]
            final=data['frames'][-1]['state']
            rows.append(dict(seed=seed,batch=batch,version=version,terminal=audit['terminal'],
                turns=final['turn_state']['number'],actions=audit['actions'],errors=audit['errors'],
                max_joint_decision_ms=audit['max_ms'],max_measured_action_total_ms=round(max(totals),3),
                skill_actions=dict(skill_counts),replay=f'模拟日志/联合搜索调试/{stem}.html'))
    (folder/'six_eight_ji_comparison.audit.json').write_text(json.dumps(rows,ensure_ascii=False,indent=2)+'\n',encoding='utf8')
    catalog=build();remaining=[r['name'] for r in catalog['characters'] if r['execution_status']!='EXECUTABLE' and not r['rule_dependencies']]
    (ROOT/'模型/极系列建模/下一批可接入.json').write_text(json.dumps({'status':'NOT_YET_INSTALLED','remaining_characters':remaining,
        'stop_at_blank_skills':False,'acceptance':['SOURCE_COMPLETE','ALL_SKILLS_EXECUTABLE','COMPILER_CARD_NEEDS','SKILL_REGRESSIONS','TWO_CHANGED_LINEUP_GAMES','TARGETED_COUNTEREXAMPLE_FIX']},ensure_ascii=False,indent=2)+'\n',encoding='utf8')
    record=dict(time=datetime.now().astimezone().isoformat(),stage='TWO_BATCHES_AND_REVIEW_COMPLETED',
        new_characters=['极陆逊','极小乔','极郭嘉','极蔡文姬'],runtime_characters=8,runtime_skills=16,
        game_results=rows,tests=318,subtests=119,successful_network_connections=0,
        report='模拟日志/联合搜索调试/全极八将接入与分批迭代.md',remaining_source_complete_characters=remaining)
    with (ROOT/'模型/极系列建模/执行日志.jsonl').open('a',encoding='utf8') as out:out.write(json.dumps(record,ensure_ascii=False)+'\n')
    print(json.dumps({'stats':catalog['stats'],'remaining_source_complete':len(remaining),'games':len(rows)},ensure_ascii=False))
if __name__=='__main__':main()
