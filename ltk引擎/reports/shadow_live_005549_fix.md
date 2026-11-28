# 实机实时影子对局（live 模式）验收：005549 会话

- 会话：`对局记录/实机识屏_20261128_005549`（周瑜/张角/吕布/张飞）
- 命令：`python -X utf8 ltk引擎/shadow_match.py --live <会话> --from-start --max-seconds 60 --out-dir D:\sgs\输出报告\影子_005549_最终验收`
- 闸门：`python -X utf8 脚本/verify_engine_log.py D:\sgs\输出报告\影子_005549_最终验收` → **PASS**

## 闸门输出
```
{
 "ai_steps": 0,
 "respond_via_ai": 0,
 "phantom_events": 0,
 "out_of_pool": 0,
 "zero_evidence_frame_lines": 0,
 "fed_ok": 5,
 "pending_reasons": {
  "no_boundary": 31,
  "respond_no_window": 6,
  "respond_unsupported:AskForUseCard": 1
 }
}
```

## 验收数字
- 识别日志行：162；叙事行：54；引擎事件：13
- **ai_steps=0**（live 禁止 AI 补位）、**respond_via_ai=0**（响应只走识别确认的 `confirmed_respond`）、**phantom=0**、池外牌=0
- 黄金 2v2 牌堆：160/160 张匹配，缺失 []；叙事里出现的牌 ⊆ 黄金 160 张（闸门校验）
- 更正行合并：prepass/延迟队列回填 17 条，合成 15 条；缺目标立刻 PENDING 已消除（pending_missing_target=0）
- fed_ok=5（旧版 3~5）；pending 原因分类：`{"no_boundary": 31, "respond_no_window": 6, "respond_unsupported:AskForUseCard": 1}`（no_boundary = 模拟器停在 ltk 子请求/顺序窗口上，live 禁止 AI 推进所以不喂）
- 延迟：单行处理均值 4.06ms / p95 5.98ms；端到端 ≈ 154.06ms；errors=0

## 修复前 / 修复后对照

【修复前（lead 旧版 live，节选）】
00:58:07 [CORRECTED] set_state:turn seat=3 ...（176 行校正行混在叙事）
2号位·张角 使用【烂银甲】目标=[2]
2号位·张角 装备【烂银甲】
3号位·吕布 使用【八卦阵】目标=[3]
2号位·张角 使用【闪】目标=[4]
2号位·张角 #ChainStateChange chained
00:58:07 [SIM] 2号位·张角 装备【战象】/【女装】（池外牌）
首条不是“游戏开始”；证据帧=0；ai_steps=61、respond_via_ai=4；phantom>0

# 影子对局 live 引擎日志 启动=2026-11-28T11:04:33 会话=实机识屏_20261128_005549 来源=ltk 模拟器（叙事版：仅 SIM/CONFIRMED/PENDING）
游戏开始：1号位·周瑜、2号位·张角、3号位·吕布、4号位·张飞
第1轮（证据帧=1000）
1号位·周瑜 回合开始（证据帧=1000）
00:58:11 [SIM] 1号位·周瑜 使用【无中生有】目标=[1]（证据帧=14000）
00:58:11 [CONFIRMED] 1号位·周瑜 出牌【无中生有】（目标=[3]；落位=supplement；证据帧=15000）
00:58:11 [SIM] 1号位·周瑜 使用【无中生有】目标=[1]（证据帧=15000）
00:58:14 [CONFIRMED] 1号位·周瑜 出牌【过河拆桥】（目标=[2]；落位=supplement；证据帧=16000）
00:58:14 [SIM] 1号位·周瑜 使用【过河拆桥】目标=[2]（证据帧=16000）
00:58:14 [CONFIRMED] 1号位·周瑜 出牌【杀】（目标=[2]；落位=unknown_slot；证据帧=17000）
00:58:14 [SIM] 1号位·周瑜 使用【杀】目标=[2]（证据帧=17000）
00:58:14 [SIM] 1号位·周瑜 发动【英姿】（费用=—；目标=—；结果=—；证据帧=17000）
00:58:21 [CONFIRMED] 1号位·周瑜 出牌【过河拆桥】（目标=[2]；落位=supplement；证据帧=19000）
00:58:21 [SIM] 1号位·周瑜 使用【过河拆桥】目标=[2]（证据帧=19000）
00:58:23 [CONFIRMED] 1号位·周瑜 装备【大宛】（目标=—；落位=unknown_slot；证据帧=21000）
00:58:23 [SIM] 1号位·周瑜 装备【大宛】（证据帧=21000）
00:58:31 [PENDING] 2号位·张角 出牌【杀】未对齐模拟器请求窗口（证据帧=31000）
00:58:32 [PENDING] 3号位·吕布 打出【闪】未对齐响应窗口（证据帧=32000）

## 关键修复（本轮）

1. **live 禁止 AI 补位**：`_advance_to` 不再 `apply(ai)`；请求对不上直接 `[PENDING] 未喂入`，不推进、不替玩家行动。`engine_draw` 去掉对既有 pending 的 AI 应答。stats `ai_steps=0`、`respond_via_ai=0`。
2. **黄金 2v2 牌堆**：`new_match(deck=golden_2v2.json 的 160 张)`，服务端按牌面白名单建牌堆，`deck_audit` 160/160；池外牌（烂银甲/战象/女装等）不可能再进手牌。事件带 `card_allowed`，池外牌直接 PHANTOM 不写叙事。
3. **来源追溯**：每个引擎事件带 `trace_source`（CONFIRMED/CORRECTED/SETUP）与 `trace_frame`；`confirmed_play` 里模拟器手牌没有、按识别补插的牌标 `injected=true` 与 insertion 方式（supplement/unknown_slot），**不算 PHANTOM**；只有无识别来源的玩家动作才算 phantom（目标 0）。
4. **更正行合并**：解析 `更正：X 对 Y 使用【card】/ 展示【card】响应…`；`--from-start` 先整份日志预扫描做两遍回填，其余走缺目标延迟队列（约 8–10 秒/40 行窗口）等更正行到达再喂；窗口到期才写 PENDING（missing_target）。
5. **叙事结构**：首行唯一 `游戏开始：四将`，随后 `第1轮` → `N号位 回合开始`；bootstrap/选将/发牌/首帧事件静默；回合栈校验（无“回合结束先于开始”）；头部只允许 1 行，无 dict/`====`/调试行；`set_state` 校正行默认只进 `模拟引擎校正明细.txt`。

## 剩余限制

- live 不允许 AI 推进后，若模拟器停在识别日志覆盖不到的 ltk 子请求（如 `AskForCardChosen`、响应窗口）上，引擎会停在原地，后续识别事件只能写 PENDING（原因码 `no_boundary`/`respond_no_window`），需要识别侧补出这些子请求对应的可观察动作，或产品上允许“模型推断动作”开关（`--allow-ai`，默认关闭，验收不使用）。
- 牌局前几帧识别不全时，四将未齐前不建局；`待确认` 会出现在 `游戏开始` 行。
