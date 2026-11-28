# task-23：目标转移（流离）引擎建模 + redirect 事件字段

## 验收数字（新 replay 日志）
会话：`临时文件/replay/实机识屏_20261128_164223`（task-22 规范转移行；原始会话日志为旧版无转移行）
命令：`--live 临时文件/replay/实机识屏_20261128_164223 --from-start --max-seconds 120 --hold-seconds 0.8`
输出：`输出报告/影子_164223_流离2`

```
coverage: fed_ok=67 / recognized_plays=82 = 0.817（基线 81.7%，未下降）
RESYNC: 0（≤2）
pending: 22（全部 missing_target，识别本身缺目标，不猜）
engine_events=78；narrative 158 行；ai=0、respond_via_ai=0、phantom=0、池外牌=0、
证据帧0=0、重复动作=0、deck=160/160
verify_engine_log.py → PASS
redirect_fallback=7，redirect_result_lines=6，event_redirect=1
```

## 流离样例（叙事）
```
17:22:51 [SIM] 目标转移（识别确认；引擎未建模）：4号位·黄月英 的【雷杀】原目标 3号位·大乔
        → 技能【流离】弃置【藤甲♣2】→ 新目标 1号位·庞德（ENGINE_MODELLED=false；证据帧=652000）
17:22:52 [SIM] 结算（识别确认）：1号位·庞德 受到2点雷电伤害
        （来自 4号位·黄月英 的【雷杀】；ENGINE_MODELLED=false；证据帧=653000）
```

## 事件流 redirect 字段
每次转移写 `模拟引擎事件.jsonl` 的 `REDIRECT` 事件：
```
{"kind":"REDIRECT","event":{
  "kind":"redirect","actor_seat":4,"card":{"name":"雷杀","suit":1,"number":4},
  "target_original":3,"target_final":1,"redirect_skill":"流离",
  "cost_cards":[{"name":"藤甲","suit":"club","number":2}],
  "trace":"RECOGNITION_REDIRECT","engine_modelled":false}}
```
`force_play` 事件在降级路径同样带 `target_original/target_final/redirect_skill/cost_cards/target_source/engine_modelled/trace`。

## 实现
1. 解析 task-22 规范转移行 `技能【流离】将【牌】目标从 X 转移给 Y（弃置 牌）` → `redirect` 事件；旧格式仍支持“技能提示/选牌/更正”合成 redirect。
2. shadow 收到 redirect：匹配同牌面确认出牌 → 先 `force_play` **原目标**（触发流离窗口）→ 若 `pending_request` 出现该座位的 AskForUseActiveSkill/AskForSkillInvoke，则 service `redirect_liuli(owner, cost_card, final_seat)` 完整走技能请求（弃置费+新目标）；成功则 `ENGINE_MODELLED=true`。
3. 引擎未在窗口时降级：按**最终目标** `force_play`，事件/叙事标 `ENGINE_MODELLED=false`，不伪造技能；另用识别伤害事件补一条“结算（识别确认）”。
4. 费用牌显示统一 ♠♥♣♦（藤甲♣2），targets/座位按轮转映射回识别号位。

## 限制
- 本会话引擎侧未落在流离请求窗口（识别日志滞后/引擎已到下一边界），7 次转移均走降级 `ENGINE_MODELLED=false`；不伪造引擎技能。
- 降级只影响“技能归属/费用”在引擎内的复现，出牌目标/伤害与识别事实一致，`trace=RECOGNITION_REDIRECT` 可审计。


## 误报修复（rev4）
复验发现旧实现把普通更正误配成【国色】转移（6/7 条假 REDIRECT，费用【?】）。已加硬约束：
1. REDIRECT 只来自规范转移行（`技能【X】将【牌】目标从 A 转移给 B（弃置 …）`），技能白名单={流离,天香,铁索连环}；
2. 牌面必须与同名牌使用事件完全匹配（名+花色+点数），费用牌必须非空且牌面可解析（`?`/未识别一律拒绝）；
3. 不再用“技能提示+选牌+更正”拼凑 REDIRECT；无法匹配保持普通更正，统计 `redirect_rejected`。
修复后重跑（输出报告/影子_164223_流离3，90s）：
```
coverage=0.817（fed_ok=67/82，未下降）；RESYNC=0；pending=16（全 missing_target）
engine_events=87；叙事 155 行；ai=0/phantom=0/池外=0/证据帧0=0/重复动作=0/deck160
REDIRECT=1（唯一：流离/藤甲♣2/大乔→庞德）；国色等误报=0
verify_engine_log.py → PASS
```
叙事唯一转移行：
```
17:22:51 [SIM] 目标转移（识别确认；引擎未建模）：4号位·黄月英 的【雷杀】原目标 3号位·大乔
 → 技能【流离】弃置【藤甲♣2】→ 新目标 1号位·庞德（ENGINE_MODELLED=false；证据帧=652000）
17:22:52 [SIM] 结算（识别确认）：1号位·庞德 受到2点雷电伤害（来自 4号位·黄月英 的【雷杀】）
```
REDIRECT 事件样例：
```json
{"kind":"REDIRECT","event":{"kind":"redirect","actor_seat":4,
 "card":{"name":"雷杀","suit":"spade","number":4},
 "target_original":3,"target_final":1,"redirect_skill":"流离",
 "cost_cards":[{"name":"藤甲","suit":"club","number":2}],
 "trace":"RECOGNITION_REDIRECT","engine_modelled":false}}
```
