# 响应窗口接线（synth_145022 / 005549）

## 验收数字
synth_145022（75s，`输出报告/影子_身份测试3`）：
```
coverage={recognized_plays:69, fed_ok:63, engine_action_coverage:0.913,
          pending_total:6, resync:0}
engine_events=? (见摘要), turns=19, matches=1
pending_reasons={missing_target:5, no_boundary:1}
ai_steps=0, respond_via_ai=0, phantom_events=0, out_of_pool=0,
zero_evidence_frame=0, duplicate_action_rows=0, deck=160/160
verdict=PASS
```
005549（60s，`输出报告/影子_005549_身份测试`）：
```
coverage={recognized_plays:28, fed_ok:28, engine_action_coverage:1.0,
          pending_total:0, resync:0}
pending_reasons={}, engine_events=51, matches=1
ai_steps=0, respond_via_ai=0, phantom_events=0, out_of_pool=0,
zero_evidence_frame=0, duplicate_action_rows=0, deck=160/160
verdict=PASS
```

## 实现
1. service.lua 新增 `force_respond(seat, card, evidence_frame)`：`land_card_to_hand` 落位识别确认的响应牌 → `room:responseCard({from=p, card=card})` 直接注入响应入口 → `drive_to_boundary` 结算导出事件（无 AI、无玩家选择）。
2. shadow respond 分支：先 `_advance_to` 窗口匹配 → `abort_pending(seat)` 推进到该座位边界 → `confirmed_respond` 喂 AskForResponseCard → 若引擎无对应响应窗口，`force_respond` 直接注入（识别确认的闪/杀/无懈）；都没有则保持 PENDING（不猜目标）。
3. 强制响应/强制结算事件带 `trace_source=CONFIRMED`，即使处于 bootstrap 窗口也写入叙事；强制响应写 `[SIM] 强制响应（识别确认）` 行。仍禁止 AI，牌库黄金 160。
4. 座位轮转（first_rec_seat→rec2eng/eng2rec）对 respond/force_respond/targets 同样生效；targets 显示映射回识别号位。

## 剩余
- `missing_target` 5 条（145022）为识别日志本身缺目标且无更正行，按约定不猜。
- `no_boundary` 1 条：引擎当前请求与识别事件对不上（已 abort/force 兜底后仍失败），保持 PENDING。
- 响应注入使用 `room:responseCard` 直接进响应入口，正式 UI 闭环仍建议走 task-17 subrequest → `submit_input`。
