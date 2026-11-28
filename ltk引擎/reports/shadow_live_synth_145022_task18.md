# task-18：引擎侧子请求接口 + 方案 A 座位轮转 + Plan D 强制结算（synth_145022）

命令：`python -X utf8 ltk引擎/shadow_match.py --live 临时文件/synth_145022 --from-start --max-seconds 75 --out-dir 输出报告/影子_身份测试3`
闸门：`python -X utf8 脚本/verify_engine_log.py 输出报告/影子_身份测试3` → **PASS**

## 验收数字
```
coverage={recognized_plays:69, fed_ok:52, engine_action_coverage:0.754,
          pending_total:14, resync:4}
engine_events=74, lines=324, turns=19, matches=1
pending_reasons={respond_unsupported:AskForUseCard:1, respond_no_window:11, missing_target:2}
deck_audit=160/160, ai_steps=0, phantom_events=0, out_of_pool=0,
zero_evidence_frame=0, duplicate_action_rows=0, errors=1
problems=[], verdict=PASS
```

## 实现
1. **方案 A 座位轮转（shadow 内部，不改 identity 语义）**：`first_rec_seat` 取日志首个 `turn_start/phase` 座位（synth=2）；`eng=((rec-first)%4)+1`，四将按轮转分配（engine 1 号位=甄姬），feeding/respond/submit_input/set_state/targets/anchor 全链路转换，叙事按 `eng2rec` 反向显示识别号位。建局单入口：仅当 `first_rec_seat` 已定且四将齐时 `_start_match()`，同处写 `第1轮/N号位 回合开始`；MATCH_START jsonl 记录 first_rec_seat/rec2eng/engine_generals。
2. **Plan D `force_play(seat,card,targets,evidence_frame)`（service.lua）**：`land_card_to_hand` 落位识别确认牌 → `room:useCard({from,card,tos,extra_data})`（无则 `room:useVirtualCard`）→ `drive_to_boundary` 结算并导出事件；不做玩家选择、不用 AI；返回 ok/events/boundary。shadow 在 `no_boundary` / `request_not_play` / `respond_no_window` 分支：`_try_live_sub` → `force_play` → 仍失败才 PENDING；成功写 `[SIM] 强制结算（识别确认）` 并维护回合栈（切回合时补 回合结束/回合开始 结构行）。本轮 `force_play_ok=45`。
3. **子请求接口**：`pending_request()`（command/player/seat/prompt/data/required）、`submit_input(seat,input)`（card/skill/choice/button/cancel，非法回滚不崩）、`abort_pending()` 兜底；`--subrequest-file` / `子请求_live.jsonl` 联调通道。
4. 自标牌（无中/酒/闪电）强制目标=自己；叙事目标统一映射回识别号位（修掉“酒 目标=[3]”类假非法）。

## 叙事前 15 行
```
# 影子对局 live 引擎日志 …（叙事版）
游戏开始：1号位·关羽、2号位·甄姬、3号位·待确认、4号位·魏延
第1轮（证据帧=2000）
2号位·甄姬 回合开始（证据帧=2000）
2号位·甄姬 回合结束（栈对齐；证据帧=16000）
1号位·关羽 回合开始（强制结算对齐；证据帧=16000）
14:53:42 [SIM] 强制结算（识别确认）：1号位·关羽 使用【过河拆桥】目标=[3]（证据帧=16000）
14:53:45 [SIM] 强制结算（识别确认）：1号位·关羽 使用【铁索连环】目标=[1]（证据帧=20000）
14:53:46 [SIM] 强制结算（识别确认）：1号位·关羽 使用【顺手牵羊】目标=[2]（证据帧=19000）
14:53:49 [SIM] 强制结算（识别确认）：1号位·关羽 使用【过河拆桥】目标=[2]（证据帧=15000）
1号位·关羽 回合结束（栈对齐；证据帧=29000）
2号位·甄姬 回合开始（强制结算对齐；证据帧=29000）
14:54:03 [SIM] 强制结算（识别确认）：2号位·甄姬 使用【杀】目标=[1]（证据帧=29000）
2号位·甄姬 回合结束（栈对齐；证据帧=41000）
3号位·曹操 回合开始（强制结算对齐；证据帧=41000）
```

## 限制
- 响应窗口仍无识别输入（respond_no_window=11 / AskForUseCard 1）→ PENDING，需 task-17 subrequest 接真实输入；`respond` 目前不强制结算（不猜响应目标）。
- 强制结算用房间出牌入口，绕过 UI 请求窗口；适合影子日志覆盖，正式决策仍应走 pending_request/submit_input 闭环。
- errors=1（个别 force_play 被引擎拒绝，已记错误日志，不影响闸门）。
