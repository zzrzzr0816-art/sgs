# 影子对局报告：实机识屏_20261128_005549

- 录制目录：`D:\sgs\对局记录\实机识屏_20261128_005549`
- 观察帧：447；识别事件行：145；识别日志总行：162
- 座次/武将（识别）：1号位·周瑜；2号位·张角；3号位·吕布；4号位·张飞
- ltk 载入扩展：`gamemode,utility,shzl`（已加载武将 152）
- 模拟器武将解析：1号位·周瑜→`zhouyu`(mapping)；2号位·张角→`zhangjiao`(mapping)；3号位·吕布→`lvbu`(mapping)；4号位·张飞→`zhangfei`(mapping)

## 1. 模拟器能否产出技能事件且归属正确

识别日志里技能相关行：0（识别侧看不到技能发动/归属，这就是本次要由模拟器补齐的部分）

- 模拟器共产出战报/动画事件：{"game_log": 244, "skill": 7, "skill_anim": 6, "confirmed_play": 15}
- **武将技能事件**：5 条（原始广播 7 条，同帧同技能去重后）；归属判定：{"ok": 5}
- 牌/装备技能事件（单列）：0 条；**内部 UI 技能已剔除**：0 条；未知技能：1 条
- 未知归属技能（如实列出，不猜）：[{"skill": "xbow", "skill_zh": "连弩", "seat": 3, "general": "吕布"}]
- 技能事件计数（发动者·技能）：
  - 2号位·张角 的【雷击】 × 3
  - 1号位·周瑜 的【英姿】 × 1
  - 3号位·吕布 的【无双】 × 1

技能事件样例（含发动者/技能/目标/费用/归属/证据帧）：
```
[frame None][SIM][general] 1号位·周瑜 发动【英姿】 费用=— 目标=— 结果=— skill=yingzi 归属=ok
[frame 34][SIM][general] 3号位·吕布 发动【无双】 费用=— 目标=— 结果=— skill=wushuang 归属=ok
[frame 34][SIM][general] 2号位·张角 发动【雷击】 费用=— 目标=[4] 结果=— skill=leiji 归属=ok
[frame 85][SIM][general] 2号位·张角 发动【雷击】 费用=— 目标=[4] 结果=— skill=leiji 归属=ok
[frame 116][SIM][general] 2号位·张角 发动【雷击】 费用=— 目标=[4] 结果=— skill=leiji 归属=ok
```

### 识别事实 ↔ 模拟器技能归属关联

| 座次 | 武将 | 识别事实暗示的技能 | 识别命中次数 | 模拟器是否产出 | 识别事实样例 |
| --- | --- | --- | --- | --- | --- |
| 1 | 周瑜 | 英姿 | 1 | 是 | draw:1号位·周瑜 摸了3张牌（摸牌阶段） |

## 2. 与识别事实的一致率（逐帧字段对比）

- anchor 帧数：445；set_state 调用：523；anchor/事件错误：0/0
- 校正前（纯模拟漂移）：10524/10655 = 98.8%
- 校正后（喂入识别事实）：10655/10655 = 100.0%
- 手牌数专项：校正前 1715/1775 = 96.6%；校正后 1775/1775 = 100.0%

字段明细（校正后 / 校正前）：

| 字段 | 校正后一致 | 校正前一致 |
| --- | --- | --- |
| hp | 1776/1776 = 100.0% | 1740/1776 = 98.0% |
| max_hp | 1776/1776 = 100.0% | 1756/1776 = 98.9% |
| hand_count | 1775/1775 = 100.0% | 1715/1775 = 96.6% |
| alive | 1776/1776 = 100.0% | 1768/1776 = 99.5% |
| equipment | 1776/1776 = 100.0% | 1769/1776 = 99.6% |
| judge | 1776/1776 = 100.0% | 1776/1776 = 100.0% |

## 3. 校正次数与隐藏信息落位

- SIM_CORRECTION 条数：233；类型分布：{"reveal": 4, "hand_count": 62, "turn": 30, "hp": 51, "phase": 69, "equip": 7, "engine_draw": 10}
- 识别事件处理：{"game_start": 1, "turn_start": 11, "phase": 64, "draw": 10, "use_card": 20, "lose_hand": 4, "other_seat": 2, "respond": 7, "damage": 7, "discard": 3, "equip": 1, "other": 5, "gain": 3, "death": 2, "heal": 1, "judge": 2, "judge_zone": 1, "ignored_duplicate": 1}
- confirmed_play：成功 15，回退 0；落位方式：{"supplement": 14, "hand_exact": 1}
- 识别出牌喂养：可喂（有牌面+目标）28 条，成功进结算 15 条
- 摸牌引擎化：engine_draw 10 次，与识别摸牌数一致 9 次，不一致回退 1 次（明细见下）
- 识别日志缺目标反推：缺目标 5 条，由后续 伤害/失去手牌/判定区 反推出唯一目标 5 条（{"self_default": 3, "damage": 1, "all_targets": 1}），多义 0 条，仍缺 0 条（识别侧待补目标）
- 因隐藏信息无法唯一落位（保持未知/待确认）的条目：0；类型：{}

engine_draw 明细（识别数 vs 引擎触发后摸牌数）：
```
[
 {
  "seat": 1,
  "recognition_count": 3,
  "base": 2,
  "engine_n": 2,
  "drew": 2,
  "matched": false,
  "auto_answered": 0,
  "frame": 13
 },
 {
  "seat": 2,
  "recognition_count": 2,
  "base": 2,
  "engine_n": 2,
  "drew": 2,
  "matched": true,
  "auto_answered": 0,
  "frame": 29
 },
 {
  "seat": 3,
  "recognition_count": 2,
  "base": 2,
  "engine_n": 2,
  "drew": 2,
  "matched": true,
  "auto_answered": 0,
  "frame": 41
 },
 {
  "seat": 4,
  "recognition_count": 2,
  "base": 2,
  "engine_n": 2,
  "drew": 2,
  "matched": true,
  "auto_answered": 0,
  "frame": 51
 },
 {
  "seat": 2,
  "recognition_count": 2,
  "base": 2,
  "engine_n": 2,
  "drew": 2,
  "matched": true,
  "auto_answered": 0,
  "frame": 85
 },
 {
  "seat": 3,
  "recognition_count": 2,
  "base": 2,
  "engine_n": 2,
  "drew": 2,
  "matched": true,
  "auto_answered": 0,
  "frame": 96
 },
 {
  "seat": 4,
  "recognition_count": 2,
  "base": 2,
  "engine_n": 2,
  "drew": 2,
  "matched": true,
  "auto_answered": 0,
  "frame": 114
 },
 {
  "seat": 2,
  "recognition_count": 2,
  "base": 2,
  "engine_n": 2,
  "drew": 2,
  "matched": true,
  "auto_answered": 0,
  "frame": 129
 },
 {
  "seat": 3,
  "recognition_count": 2,
  "base": 2,
  "engine_n": 2,
  "drew": 2,
  "matched": true,
  "auto_answered": 0,
  "frame": 141
 },
 {
  "seat": 2,
  "recognition_count": 2,
  "base": 2,
  "engine_n": 2,
  "drew": 2,
  "matched": true,
  "auto_answered": 0,
  "frame": 159
 }
]
```

事件处理异常/回退（14 条，分类 {'engine_draw_mismatch': 1, 'no_boundary_for_recorded_play': 11, 'use_without_target': 1, 'request_not_play': 1}）：
```
[
 {
  "kind": "engine_draw_mismatch",
  "seat": 1,
  "recognition_count": 3,
  "base": 2,
  "engine_n": 2,
  "drew": 2,
  "matched": false,
  "auto_answered": 0,
  "frame": 13
 },
 {
  "kind": "no_boundary_for_recorded_play",
  "seat": 1,
  "card": "过河拆桥|spade|3",
  "frame": 15
 },
 {
  "kind": "no_boundary_for_recorded_play",
  "seat": 1,
  "card": "过河拆桥|club|3",
  "frame": 18
 },
 {
  "kind": "no_boundary_for_recorded_play",
  "seat": 4,
  "card": "杀|diamond|7",
  "frame": 35
 },
 {
  "kind": "no_boundary_for_recorded_play",
  "seat": 1,
  "card": "杀|diamond|6",
  "frame": 44
 },
 {
  "kind": "use_without_target",
  "seat": 4,
  "card": "五谷丰登|heart|3",
  "frame": 52
 },
 {
  "kind": "no_boundary_for_recorded_play",
  "seat": 4,
  "card": "顺手牵羊|diamond|3",
  "frame": 59
 },
 {
  "kind": "no_boundary_for_recorded_play",
  "seat": 4,
  "card": "雷杀|club|5",
  "frame": 60
 },
 {
  "kind": "no_boundary_for_recorded_play",
  "seat": 4,
  "card": "火攻|heart|2",
  "frame": 63
 },
 {
  "kind": "no_boundary_for_recorded_play",
  "seat": 4,
  "card": "过河拆桥|spade|12",
  "frame": 72
 },
 {
  "kind": "no_boundary_for_recorded_play",
  "seat": 4,
  "card": "雷杀|spade|7",
  "frame": 75
 },
 {
  "kind": "request_not_play",
  "seat": 2,
  "command": "AskForUseActiveSkill",
  "frame": 86
 },
 {
  "kind": "no_boundary_for_recorded_play",
  "seat": 4,
  "card": "杀|club|11",
  "frame": 115
 },
 {
  "kind": "no_boundary_for_recorded_play",
  "seat": 4,
  "card": "决斗|diamond|1",
  "frame": 119
 }
]
```

## 4. 实时日志流样例（归一化中文：时间/来源/座位·武将/动作/费用/目标/结果/证据帧）

```
00:58:07 [SIM] 1号位·周瑜 发动【英姿】（费用=—；目标=—；结果=—；证据帧=None）
00:58:11 [CONFIRMED] 1号位·周瑜 出牌【无中生有】（目标=[2]；落位=supplement；证据帧=14）
00:58:31 [CONFIRMED] 2号位·张角 出牌【杀】（目标=[1]；落位=supplement；证据帧=30）
00:58:32 [CONFIRMED] 3号位·吕布 出牌【闪】（目标=[3]；落位=supplement；证据帧=31）
00:58:36 [CONFIRMED] 2号位·张角 出牌【南蛮入侵】（目标=[2]；落位=supplement；证据帧=33）
00:58:37 [SIM] 3号位·吕布 发动【无双】（费用=—；目标=—；结果=—；证据帧=34）
00:58:37 [SIM] 2号位·张角 发动【雷击】（费用=—；目标=[4]；结果=—；证据帧=34）
00:58:37 [CONFIRMED] 3号位·吕布 出牌【杀】（目标=[3]；落位=hand_exact；证据帧=34）
00:58:48 [CONFIRMED] 3号位·吕布 出牌【桃】（目标=[1]；落位=supplement；证据帧=42）
00:58:50 [CONFIRMED] 3号位·吕布 出牌【八卦阵】（目标=—；落位=supplement；证据帧=43）
00:59:32 [CONFIRMED] 2号位·张角 出牌【闪】（目标=[4]；落位=supplement；证据帧=76）
00:59:43 [SIM] 2号位·张角 发动【雷击】（费用=—；目标=[4]；结果=—；证据帧=85）
00:59:51 [CONFIRMED] 3号位·吕布 出牌【杀】（目标=[4]；落位=supplement；证据帧=95）
00:59:51 [CONFIRMED] 3号位·吕布 出牌【火攻】（目标=[4]；落位=supplement；证据帧=97）
00:59:58 [CONFIRMED] 3号位·吕布 出牌【杀】（目标=[4]；落位=supplement；证据帧=104）
01:00:05 [SIM] 2号位·张角 发动【雷击】（费用=—；目标=[4]；结果=—；证据帧=116）
01:00:05 [CONFIRMED] 2号位·张角 出牌【闪】（目标=[4]；落位=supplement；证据帧=116）
01:00:27 [CONFIRMED] 2号位·张角 出牌【杀】（目标=[1]；落位=supplement；证据帧=130）
01:00:28 [CONFIRMED] 3号位·吕布 出牌【闪】（目标=[3]；落位=supplement；证据帧=131）
01:00:32 [CONFIRMED] 3号位·吕布 出牌【兵粮寸断】（目标=[2]；落位=supplement；证据帧=140）
```

## 5. 结论：以模拟为准 + 识别校正的最小闭环

- **能产出技能事件**：ltk 房间广播 `GameLog` 的 `#InvokeSkill/#InvokeSkillTo` 与 `Animate(InvokeSkill)` 被拦截成结构化事件，带发动者(player_id→seat→武将)、技能中文名、目标、可推断费用、效果（伤害/失去体力）、证据帧；武将技能按武将技能表核对归属。内部 UI 技能（弃牌/选牌等）与牌技能已单列剔除，不混入武将技能统计。
- **校正链路可用**：`set_state` 在任意识别帧覆盖 HP/手牌数/装备/判定/回合/阶段，校正后与识别事实的一致率见上；`confirmed_play` 把识别到的公开出牌先落位（精确牌面 / 识别补充 / 未知槽待确认）再交给 ltk 结算，对手手牌与牌堆顺序始终不伪造（未知槽只记数量）。
- **还差什么**：①`confirmed_play` 只能在模拟器正好处于该座位的出牌请求时喂入，否则会因模拟推进节奏不同出现 `no_boundary_for_recorded_play`；闭环需要在“动作等待窗口”上做更细的对齐（识别侧事件→请求窗口的映射）。②识别日志的“目标待确认”出牌已用后续 伤害/失去手牌/判定区 反推唯一目标（见 §3），反推不出或多义的仍保持 PENDING、交回 AI/记录，不猜；这部分需要识别侧补目标。③识别不出手牌牌面（对手）时，技能/牌序推断只能靠模拟器内部牌序，需在报告中持续标记“模型推断”。④要反向驱动真实客户端还需动作→UI 点击映射（action_bridge），本原型未接。

## 6. 原始数据

- 新局结果：`{"ok": true, "phase": "action", "boundary": true, "hand_counts": {"1": 6, "2": 4, "3": 4, "4": 5}}`
- 模拟器实际武将：`[{"seat": 1, "general": "zhouyu", "general_name": "周瑜", "hp": 3, "max_hp": 3}, {"seat": 2, "general": "zhangjiao", "general_name": "张角", "hp": 3, "max_hp": 3}, {"seat": 3, "general": "lvbu", "general_name": "吕布", "hp": 4, "max_hp": 4}, {"seat": 4, "general": "zhangfei", "general_name": "张飞", "hp": 4, "max_hp": 4}]`
- 导入/补丁：`{"ok": true, "diffs": [], "patches": {"generals": [], "hp": []}}`

- 备注：{"json": "D:\\sgs\\ltk引擎\\reports\\shadow_match_005549.json"}
