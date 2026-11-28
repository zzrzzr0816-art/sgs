# task-35：新月杀 AI 作为我方决策建议器（只读 side-channel）

## 验收数字（replay 175922，90s，`输出报告/影子_175922_建议`）
```
AI建议.jsonl = 13 条（command: PlayCard 9、AskForUseCard 4；卡：骅骝 6、闪 4、决斗 3）
coverage = 0.846（fed_ok=33/39）
RESYNC = 0（≤2）
ai_steps = 0（AI 仅只读建议，不计入补位）
phantom_events = 0；池外牌 = 0；deck = 160/160
verify_engine_log.py → PASS
```
SELF 窗口覆盖：出牌（PlayCard，含目标）9 条、响应（AskForUseCard，出【闪】）4 条；每条带 evidence_frame/命令/卡面/目标（同时给识别座位号与 player_id）。

## 样例（AI建议.jsonl）
```json
{"evidence_frame":2000,"command":"PlayCard","kind":"card","player_id":2,
 "engine_seat":1,"seat":1,"card":{"id":144,"name":"骅骝","suit":4,"number":13,"type":3},
 "targets":[1],"target_player_ids":[2],"cost_cards":[],"reason":"ltk_ai:makeReply"}

{"evidence_frame":24000,"command":"AskForUseCard","kind":"card","player_id":2,
 "engine_seat":1,"seat":1,"card":{"id":145,"name":"闪","suit":3,"number":8,"type":1},
 "targets":[],"reason":"ltk_ai:makeReply"}

{"evidence_frame":25000,"command":"AskForUseCard","kind":"card","player_id":2,
 "engine_seat":1,"seat":1,"card":{"id":145,"name":"闪","suit":3,"number":8,"type":1},
 "targets":[],"reason":"ltk_ai:makeReply"}
```

## 实现
1. service `suggest_action(seat)`：只读；有 pending 时用 `player.ai:makeReply()` 取建议，规范化为 `{ok,command,kind,card{name,suit,number},targets(player_id)/target_seats,cost_cards,button,skill,value,reason}`；**不写 SVC.log、不 record_sim_event、不推进房间、不改 stats**；无 pending 返回 `{ok:false,error:"no_pending_request"}`。
2. shadow `_maybe_suggest()`：SELF 座位（own_seat/variant seat → 引擎座位）有 pending 时调用 `suggest_action`，写 `<out>/AI建议.jsonl`，每行带 evidence_frame/clock/command/kind/card/targets(识别座位+player_id)/cost_cards/button/reason；`ai_steps` 不计。
3. 转化技（龙胆）场景：`makeReply` 返回 skill/subcards 时写 `kind=skill, skill, cost_cards, as_card`（本会话 SELF 为界魏延，未出现龙胆；接口路径已支持）。

## 限制
- 本轮 SELF 建议集中在首回合出牌与响应窗口（13 条），未触发弃牌张数选择窗口（该会话 SELF 无对应 pending）。
- AI 仅建议，不产生日志/事件；屏幕点击层仍按建议执行，日志真假仍由识别事件驱动。
