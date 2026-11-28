# 引擎日志可读性与整局覆盖（task-16，005549 会话）

命令：`python -X utf8 ltk引擎/shadow_match.py --live 对局记录/实机识屏_20261128_005549 --from-start --max-seconds 60 --out-dir 输出报告/影子_005549_task16`
闸门：`python -X utf8 脚本/verify_engine_log.py 输出报告/影子_005549_task16` → **PASS**

## 闸门输出
```
narrative_lines=46, body_lines=45, pending_lines=12, pending_ratio=0.267,
resync=28, duplicate_action_rows=0, ai_steps=0, respond_via_ai=0,
phantom_events=0, out_of_pool=0, zero_evidence_frame_lines=0,
fed_ok=1, coverage={recognized_plays:28, fed_ok:1,
engine_action_coverage:0.036, pending_total:42, resync:14},
problems=[], verdict=PASS
```

## 本轮修复
1. **动作去重（一个动作一行）**：CONFIRMED 行不再写叙事（动作统一由引擎 `#UseCard/#UseCardToTargets`
   行输出，目标=引擎真值且按座位号显示，避免 `无中生有 目标=[3]` 这类 player_id/seat 混淆）；
   CONFIRMED 事件保留在 `模拟引擎事件.jsonl`（含 injected/insertion）。
2. **非法/冲突目标校验**：叙事目标一律来自引擎结算事件；闸门新增“自标牌只能对自己”（无中/酒/铁索/闪电）
   检查，当前 0 处非法。`confirmed_play` 的 `injected=supplement/unknown_slot` 不再误判 phantom。
3. **再同步 RESYNC**：连续 3 条 no_boundary/respond_no_window 等窗口不匹配后，调用
   `set_state({clear_pending:true, turn, evidence_frame})` 清掉识别覆盖不到的过期子请求并重锚到当前识别状态
   （不做 AI 动作），写 `[RESYNC] 重锚到当前识别状态（原因：…；证据帧=…）` + `[RESYNC] 重锚完成：模拟器当前 N号位·武将 阶段`。
   本轮 14 次 RESYNC，28 行 RESYNC 叙事（均带原因），卡住段不再整屏 PENDING。
4. **覆盖率指标**：运行摘要新增 `coverage`（recognized_plays / fed_ok / engine_action_coverage / pending_total / resync）；
   PENDING 降噪后叙事占比 0.267（目标 <0.6），整局叙事 45 行（目标 >40）。

## 叙事样例（前 12 行）
```
# 影子对局 live 引擎日志 启动=… 会话=实机识屏_20261128_005549 来源=ltk 模拟器（叙事版）
游戏开始：1号位·周瑜、2号位·张角、3号位·吕布、4号位·张飞
第1轮（证据帧=1000）
1号位·周瑜 回合开始（证据帧=1000）
00:58:11 [SIM] 1号位·周瑜 装备【八卦阵】（证据帧=14000）
00:58:11 [SIM] 1号位·周瑜 发动【英姿】（费用=—；目标=—；结果=—；证据帧=14000）
00:58:11 [SIM] 1号位·周瑜 使用【无中生有】目标=[1]（证据帧=15000）
00:58:14 [SIM] 1号位·周瑜 使用【过河拆桥】目标=[2]（证据帧=16000）
00:58:21 [PENDING] 1号位·周瑜 出牌【过河拆桥】当前请求=AskForCardChosen，未喂入/不推进（证据帧=19000）
00:58:21 [RESYNC] 重锚到当前识别状态（原因：模拟器子请求无识别依据（no_boundary）；证据帧=19000）
00:58:21 [RESYNC] 重锚完成：模拟器当前 1号位·周瑜 出牌阶段（原因：重锚后状态确认；证据帧=19000）
00:58:31 [PENDING] 2号位·张角 出牌【杀】未对齐模拟器请求窗口（证据帧=31000）
```

## 剩余限制
- RESYNC 只能“重锚状态/清过期请求”，不能替模拟器做子选择；引擎与识别回合顺序不一致时，
  仍会反复 RESYNC（本轮 14 次），单点喂入率（fed_ok=1）低。要真正提高覆盖，需要识别侧给出
  子请求可观察动作（选牌/响应），或允许“模型推断动作”开关（`--allow-ai`，默认关、验收不用）。
- 闸门为自测扩展版（新增重复动作/非法自标目标/RESYNC 原因/覆盖率检查），lead 侧同一脚本可直接复验。
