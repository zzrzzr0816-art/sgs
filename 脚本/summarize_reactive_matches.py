"""Report observed retaliation, never fabricate an optimal-action accuracy label."""
import json
from pathlib import Path
import sys
import statistics

ROOT=Path(__file__).resolve().parents[1]


def audits(report):
    events=report.get('events',[]); by_id={e['event_id']:e for e in events}
    def ancestors(event):
        result=[]; seen=set(); parent=event.get('parent_event')
        while parent in by_id and parent not in seen:
            seen.add(parent); parent_event=by_id[parent]; result.append(parent_event); parent=parent_event.get('parent_event')
        return result
    results=[]
    for e in events:
        if e['event_type']!='DAMAGE' or e.get('skill')!='myth.张角.skill_1': continue
        chain=ancestors(e)
        attack=next((a for a in chain if a['event_type']=='CARD_USE'),None)
        response=next((a for a in chain if a['event_type'] in ('CARD_RESPONSE','CARD_PLAY')),None)
        results.append({'damage_event':e['event_id'],'source':e['source'],'target':e['target'],
                        'final_amount':e['payload'].get('final_amount'), 'cancelled':e['cancelled'],
                        'nature':e['payload'].get('nature'), 'parent_response':response['event_id'] if response else None,
                        'initiating_card_event':attack['event_id'] if attack else None,
                        'initiating_player':attack['source'] if attack else None,
                        'initiating_card_name':attack['payload'].get('name') if attack else None,
                        'hit_initiating_player':bool(attack and e['target']==attack['source'])})
    return results


def main():
    root=ROOT/'对局记录'/(sys.argv[1] if len(sys.argv)>1 else '张角三模式完整对局_20261008_直连')
    rows=[]; details={}
    for mode in ('high','low','fast'):
        path=root/(mode+'.json')
        if not path.exists(): continue
        report=json.loads(path.read_text(encoding='utf8')); s=report['summary']; reactive=audits(report)
        teams={f'P{i+1}':team for i,team in enumerate(report['profile']['teams'])}
        friendly=[{'event_id':e['event_id'],'source':e['source'],'target':e['target'],
                   'amount':e['payload'].get('final_amount'),'card':e['payload'].get('card_view',{}).get('name')}
                  for e in report.get('events',[]) if e['event_type']=='DAMAGE' and e.get('source') in teams
                  and e.get('target') in teams and e['source']!=e['target'] and teams[e['source']]==teams[e['target']]
                  and e['payload'].get('final_amount',0)>0]
        details[mode]={'status':report['status'],'match':report['match'],'timing':s,'friendly_damage':friendly,
                       'wall_seconds':report['wall_seconds'],'turns':report['turns'],
                       'replay_equal':report.get('replay_equal') if report['status']=='COMPLETED' else None,
                       'prefix_replay_equal':report.get('prefix_replay_equal',False),'retaliation':reactive,
                       'guidao_replacements':sum(e['event_type']=='CARD_PLAY' and e.get('skill')=='myth.张角.skill_2' for e in report.get('events',[]))}
        rows.append(f"| {mode} | {report['status']} | {report['turns']} | {s['model_calls']} | {s['median_seconds']} | {s['p95_seconds']} | {s['model_time_seconds']} | {report['wall_seconds']} | {report['match'].get('winner')} |")
    seed=report['seed']
    lines=['# 张角对局验证与未完成说明','',
           f'阵容：P1张飞＋P4张飞对P2神话张角＋P3赵云。所列对局种子{seed}、黄金牌库、正常初始手牌及摸牌规则；没有预设攻击或人工替模型选牌。每局四名玩家使用同一种推理模式。','',
           '模型只接收可见状态、标准运行角色模型、公共牌规则与完整合法候选；唯一合法动作自动推进，其余每次选择请求模型。无策略替选。救援与无懈的同时点击窗口采用记录在日志中的P1至P4调度，这是测试输入顺序，不是修改世界的响应优先规则。','',
           '| 模式 | 状态 | 回合 | 请求数 | 决策中位秒 | P95秒 | 模型累计秒 | 累计运行秒 | 胜方队伍 |',
           '|---|---|---:|---:|---:|---:|---:|---:|---:|']+rows
    lines+=['','队伍0为P1/P4，队伍1为P2/P3。累计运行包括观察生成、合法候选枚举、世界执行、保存及最终回放；分段续跑的停机间隔不计。模型累计只计成功请求从输入到完整可执行动作。失败请求单独记录，不能算成成功。','',
            '各模式决策不同，后续局面与请求数量不同；本测试比较实战运行表现，不是相同局面配对准确率测试。每模式仅一局，胜负不能估计胜率，也不存在可靠的整盘“正确动作率”。','',
            '高、低模式原先8192 token上限发生截断，在保持世界状态的断点续跑中提高为32768 token、300秒等待限制；全部失败与分段参数保留。高、低续跑与其他对局存在部分并发重叠，耗时含共享服务和网络波动，不能当作独立单请求环境的严格性能排名。早期失败回复的token用量未全部记录，因此总token只算已知用量。','',
            '反击事件追溯：']
    for mode,d in details.items():
        lines.append(f"- {mode}：雷击伤害事件{len(d['retaliation'])}个，鬼道改判{d['guidao_replacements']}次，同队伤害{len(d['friendly_damage'])}次，完整局回放一致{d['replay_equal']}，已执行前缀回放一致{d['prefix_replay_equal']}。")
        for e in d['retaliation']:
            lines.append(f"  - {e['damage_event']}：{e['source']}→{e['target']}，{e['final_amount']}点{e['nature']}；起始牌{e['initiating_card_name']}，使用者{e['initiating_player']}，反击是否命中起始牌使用者：{e['hit_initiating_player']}。")
    lines+=['','本轮出现HTTP402（官方说明为余额不足），账户余额查询为0.83元。INCOMPLETE对局保留所有状态与动作，不用脚本替选补完。补测目录的high/low尚未启动。','',
            '当前实战没有产生雷击伤害事件，不能声称完成了“攻击张角造成实际雷击反收益”的完整三模式验证。6项本地规则测试验证雷击伤害、鬼道改判及获得原牌、响应中濒死，属于规则证据而非模型战术能力。','',
            '攻击触发雷击不自动等于错误：要结合受伤者、救援资源、装备和最终收益；这里只记录实际结算，未用模型解释代替战术正确性证据。','',
            '初次代理连接的三次请求均TLS握手失败，无有效模型回复，保存在相邻目录“张角三模式完整对局_20261008”。本次改为直连HTTPS，保留TLS证书验证。请求思考设置high/low/关闭，服务返回信息和用量逐条保存。']
    (root/'对局对照报告.md').write_text('\n'.join(lines)+'\n',encoding='utf8')
    (root/'反击与耗时汇总.json').write_text(json.dumps(details,ensure_ascii=False,indent=2),encoding='utf8')
    print(json.dumps(details,ensure_ascii=False,indent=2))


if __name__=='__main__': main()
