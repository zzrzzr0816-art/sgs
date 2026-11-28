"""Render decision summaries and public matchup analysis, never private traces."""
import json
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1]
lines=['# 技能与团队推理验证','','真实模型测试；摘要为模型给出的结论，仍可能有误，不是完整对局胜率证明。','']
for filename in ('确定击杀推理验证.json','全角色技能推理验证.json'):
    data=json.loads((ROOT/'logs'/filename).read_text(encoding='utf-8'))
    lines+=['## '+filename,'',data.get('case',data.get('scenario','')),'']
    if data.get('error'):
        lines+=['调用失败：'+data['error'],''];continue
    decisions=[r['decision'] for r in data.get('decisions',[])] if 'decisions' in data else [data['decision']]
    for d in decisions:
        if d['source']!='llm':continue
        lines+=['选择：'+d['reason_short'],'']
        plan=d.get('planning_summary',{})
        for r in plan.get('matchup_analysis',[]):
            lines+=['- '+r['player']+'：'+r['threat_or_synergy']+'；配合/应对：'+r['response_plan']]
        lines.append('')
        for r in plan.get('routes',[]):
            lines+=['- 方案 '+r['first_candidate_id']+'：'+r['plan'],'  收益：'+r['gain'],'  风险：'+r['risk']]
        lines.append('')
    lines+=['验证结果：'+str(data.get('enemy_defeated',data.get('chooses_liegong_lethal_target'))),'']
lines+=['## 审查发现','','早期摘要将“留闪”与保护队友混写，已补充约束：闪只能保护响应者自己，保护队友必须指出合法的击杀、控制、无懈或桃救援手段。不得以程序通过结构校验宣称模型语义全部正确。']
(ROOT/'logs/技能与团队推理验证.md').write_text('\n'.join(lines),encoding='utf-8')
