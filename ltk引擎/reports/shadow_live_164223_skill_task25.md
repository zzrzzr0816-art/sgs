# task-25：通用 force_skill + 严格 SKILL_USE 事件

## 验收数字（replay 164223，90s，`输出报告/影子_164223_skill25`）
```
coverage: fed_ok=67 / recognized_plays=82 = 0.817（≥0.817）
RESYNC=0（≤2）；pending=16（全 missing_target，识别本身缺目标，不猜）
engine_events=122；narrative 155 行
ai_steps=0、respond_via_ai=0、phantom=0、池外牌=0、证据帧0=0、重复动作=0、deck=160/160
verify_engine_log.py → PASS
SKILL 事件=1（流离，CONFIRMED，RECOGNITION_ONLY）；候选技能跳过（国色等 CANDIDATE）=13
```
（SKILL 事件唯一且归属正确：actor_seat=3 大乔；cost_cards=藤甲♣2；targets=[1] 庞德；
engine_modelled=false、trace=RECOGNITION_ONLY；未伪造效果。）

## SKILL 事件样例（模拟引擎事件.jsonl）
```json
{"kind":"SKILL","event":{
 "kind":"skill","actor_seat":3,"skill":"流离",
 "cost_cards":[{"name":"藤甲","suit":"club","number":2}],
 "targets":[1],"effect":null,"source":"CONFIRMED",
 "engine_modelled":false,"trace":"RECOGNITION_ONLY","evidence_frame":652000}}
```

## 实现
1. **service `force_skill(seat, skill_id, cost_cards, targets, evidence_frame)`**：
   - 校验技能存在且为 ActiveSkill/ViewAsSkill；
   - 费用牌从手牌/装备/判定区按牌面精确查找（找不到返回 `cost_card_not_found`，不崩）；
   - `skill:handleCostData(player, use_spec, {skillName})` → `skill:onUse(room, use_data)` → `drive_to_boundary` 正常结算导出事件；
   - 记录 `kind=skill` 事件（skill/seat/cost_cards/targets/effect/source=CONFIRMED/engine_modelled=true/trace=ENGINE_SKILL）；全程无 AI、无玩家选择；非法返回 `{ok:false,error}`。
2. **shadow 严格 SKILL_USE**：只消费识别 CONFIRMED 的转移/技能证据（规范转移行，技能白名单 {流离,天香,铁索连环} + 牌面/费用可解析）；`发动技能【…】（操作提示/选择牌/窗口内…）` 等 CANDIDATE 一律不喂（仅统计 `event_skill_candidate`）。
3. 执行成功写 `SKILL` 事件 `engine_modelled=true, trace=ENGINE_SKILL`；执行失败降级 `source=RECOGNITION_ONLY, engine_modelled=false`，`effect=null`，绝不伪造效果。
4. SKILL schema：`actor/skill/cost_cards/targets/effect/source/engine_modelled/evidence_frame/trace`。

## 限制
- 本会话流离窗口未被引擎对齐（识别滞后），故唯一 SKILL 事件为 RECOGNITION_ONLY；无伪造。
- 候选技能（国色等）13 条全部跳过，未生成 SKILL 事件。


## 技能实时流接入（技能_live.jsonl，105 条 CONFIRMED）
输出：`输出报告/影子_164223_skill25b`
```
SKILL 行=10：国色 9（≥5）、流离 1（去重后）
skill_dedup_removed=96；skill_seat_unknown=13；skill_groups=10
engine_modelled=false 10（本会话引擎窗口未对齐，全部 RECOGNITION_ONLY）
coverage=0.817（fed_ok=67/82）；RESYNC=0；pending=16（missing_target）
ai=0/respond_via_ai=0/phantom=0/池外=0/证据帧0=0/重复动作=0/deck=160
verify_engine_log.py → PASS
```
SKILL 样例（国色 CONVERSION：engine_modelled=false，virtual=乐不思蜀，materials=方块牌）：
```json
{"kind":"SKILL","event":{"kind":"skill","actor_seat":3,"skill":"国色",
 "cost_cards":[{"name":"铁索连环","suit":"club","number":11}],"targets":[],
 "effect":null,"source":"CONFIRMED","engine_modelled":false,
 "trace":"RECOGNITION_ONLY","virtual":"乐不思蜀","materials":["方块牌"],
 "evidence_frame":203}}
```
流离（费用+目标精确，force_skill 尝试失败→RECOGNITION_ONLY）：
```json
{"kind":"SKILL","event":{"kind":"skill","actor_seat":3,"skill":"流离",
 "cost_cards":[{"name":"藤甲","suit":"club","number":2}],"targets":[1],
 "effect":null,"source":"CONFIRMED","engine_modelled":false,
 "trace":"RECOGNITION_ONLY","evidence_frame":652000}}
```
规则：只吃 status=CONFIRMED；同一次发动多帧按 (skill, actor, 帧间≤80) 去重合并；seat 空+SELF 用 own_seat/general 反推，推不出跳过并计数；流离有精确费用+目标时走 `force_skill`，失败降级 RECOGNITION_ONLY（不伪造）；国色 CONVERSION 只记录 SKILL（virtual=乐不思蜀/materials=方块牌），引擎执行交给现有普通牌 force_play 路径。
