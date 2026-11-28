"""Readable log of actual model-driven actions; no invented accuracy labels."""
import json
from pathlib import Path
import sys


def main():
    path=Path(sys.argv[1]); r=json.loads(path.read_text(encoding='utf8'))
    modeled=[s for s in r['steps'] if s['driver']=='MODEL' and 'input_to_action_ms' in s]
    names={f'P{i+1}':t.split('/')[-1] for i,t in enumerate(r['templates'])}
    initial=r['steps'][0]['observation']['players']
    hp={pid:p['hp'] for pid,p in initial.items()}
    for e in r.get('events',[]):
        if e['event_type']=='HP_CHANGE' and not e['cancelled']:hp[e['target']]+=e['payload'].get('actual_delta',0)
    teams={pid:p['team'] for pid,p in initial.items()}
    friendly=[e for e in r.get('events',[]) if e['event_type']=='DAMAGE' and e.get('source') in teams
              and e['source']!=e['target'] and teams[e['source']]==teams[e['target']]
              and e['payload'].get('final_amount',0)>0]
    summary=r['summary']
    mode_label='低思考' if r['mode']=='low' else '不思考'
    mode_verified=all(s['provider'].get('thinking_enabled') == (r['mode']=='low') and (r['mode']!='low' or s['provider'].get('reasoning_effort')=='low') for s in modeled)
    lines=[f'# 真实{mode_label}对局','',
           f"状态：{r['status']}；模型：{r['model']}；seed：{r['seed']}。",
           f"阵容：P1{names['P1']}＋P4{names['P4']}（队伍0），P2{names['P2']}＋P3{names['P3']}（队伍1）。",
           f"胜方：队伍{r['match']['winner']}；回合：{r['turns']}；行动：{summary['steps']}；回放一致：{r.get('replay_equal')}。",
           f'最终体力：{hp}。','',
           f"真实模型调用：{summary['successful_model_calls']}成功／{summary['model_calls']}请求；{mode_label}模式核验：{mode_verified}。",
           f"输入到动作中位数：{summary['median_seconds']}秒；P95：{summary['p95_seconds']}秒；最大：{summary['max_seconds']}秒。",
           f"模型调用累计耗时：{summary['model_time_seconds']}秒；整局程序耗时（含规则处理与回放）：{r['wall_seconds']}秒；记录的tokens：{summary['total_tokens']}。",'',
           '耗时是完成输出而非首token。单一合法动作自动执行，真实选择使用模型；无启发式替代。理由仍是模型声明，不等于已核实的规则事实。本局没有逐动作最优答案，不报告策略准确率或胜率。','',
           '## 雷击实际伤害','',json.dumps(r.get('retaliation_events',[]),ensure_ascii=False,indent=2),'',
           f'己方角色间实际伤害事件数：{len(friendly)}（包含群体锦囊，不能直接视为错误行动）。','',
           '## 完整行动日志','', '|步|回合|玩家|驱动|动作|参数|模型理由|调用秒|',
           '|---|---|---|---|---|---|---|---|']
    for s in r['steps']:
        a=s.get('action',{});params=json.dumps(a.get('parameters',{}),ensure_ascii=False,separators=(',',':')).replace('|','\\|')
        reason=s.get('reason_short',s.get('error','')).replace('|','\\|').replace('\n',' ')
        seconds=round(s['input_to_action_ms']/1000,3) if 'input_to_action_ms' in s else ''
        lines.append(f"|{s['number']}|{s['turn']}|{s['actor']}{names[s['actor']]}|{s['driver']}|{a.get('type','')}|{params}|{reason}|{seconds}|")
    output=path.with_name('对局日志.md');output.write_text('\n'.join(lines)+'\n',encoding='utf8')
    print(json.dumps({'status':r['status'],'hp':hp,'friendly_damage':len(friendly),'output':str(output)},ensure_ascii=False))


if __name__=='__main__':main()
