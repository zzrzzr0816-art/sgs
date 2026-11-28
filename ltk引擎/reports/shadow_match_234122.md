# 影子对局报告：实机识屏_20261127_234122

- 录制目录：`D:\sgs\对局记录\实机识屏_20261127_234122`
- 观察帧：1227；识别事件行：228；识别日志总行：228
- 座次/武将（识别）：1号位·陆逊；2号位·周瑜；3号位·神关羽；4号位·黄月英
- ltk 载入扩展：`gamemode,utility,shzl,mini`（已加载武将 344）
- 模拟器武将解析：1号位·陆逊→`luxun`(mapping)；2号位·周瑜→`zhouyu`(mapping)；3号位·神关羽→`mini__godguanyu`(mapping)；4号位·黄月英→`huangyueying`(mapping)

## 1. 模拟器能否产出技能事件且归属正确

识别日志里技能相关行：0（识别侧看不到技能发动/归属，这就是本次要由模拟器补齐的部分）

- 模拟器共产出战报/动画事件：{"game_log": 303, "skill": 44, "skill_anim": 43, "confirmed_play": 32}
- **武将技能事件**：6 条（原始广播 44 条，同帧同技能去重后）；归属判定：{"ok": 6}
- 牌/装备技能事件（单列）：1 条；**内部 UI 技能已剔除**：23 条；未知技能：0 条
- 已剔除的内部 UI 技能（不计入武将技能/归属统计）：
  - 1号位·陆逊 的【弃牌】 × 20
  - 4号位·黄月英 的【弃牌】 × 2
  - 1号位·陆逊 的【选牌】 × 1
- 技能事件计数（发动者·技能）：
  - 4号位·黄月英 的【集智】 × 6

技能事件样例（含发动者/技能/目标/费用/归属/证据帧）：
```
[frame 19][SIM][general] 4号位·黄月英 发动【集智】 费用=— 目标=— 结果=— skill=jizhi 归属=ok
[frame 50][SIM][general] 4号位·黄月英 发动【集智】 费用=— 目标=— 结果=— skill=jizhi 归属=ok
[frame 106][SIM][general] 4号位·黄月英 发动【集智】 费用=— 目标=— 结果=— skill=jizhi 归属=ok
[frame 171][SIM][general] 4号位·黄月英 发动【集智】 费用=— 目标=— 结果=— skill=jizhi 归属=ok
[frame 174][SIM][general] 4号位·黄月英 发动【集智】 费用=— 目标=— 结果=— skill=jizhi 归属=ok
[frame 200][SIM][general] 4号位·黄月英 发动【集智】 费用=— 目标=— 结果=— skill=jizhi 归属=ok
[frame 137][SIM][card_skill] 4号位·黄月英 发动【白银狮子】 费用=— 目标=— 结果=4号位回复1点体力 skill=##silver_lion_skill_2_trig 归属=card_skill
```

### 识别事实 ↔ 模拟器技能归属关联

| 座次 | 武将 | 识别事实暗示的技能 | 识别命中次数 | 模拟器是否产出 | 识别事实样例 |
| --- | --- | --- | --- | --- | --- |
| 2 | 周瑜 | 英姿 | 5 | 否 | draw:2号位·周瑜 摸了3张牌（摸牌阶段）；draw:2号位·周瑜 摸了3张牌（摸牌阶段）；draw:2号位·周瑜 摸了3张牌（摸牌阶段） |
| 4 | 黄月英 | 集智 | 5 | 是 | use_card:4号位·黄月英 使用【无中生有♥J】；use_card:4号位·黄月英 使用【五谷丰登♥4】；use_card:4号位·黄月英 使用【桃园结义♥A】 |

## 2. 与识别事实的一致率（逐帧字段对比）

- anchor 帧数：1211；set_state 调用：1324；anchor/事件错误：0/0
- 校正前（纯模拟漂移）：28854/29037 = 99.4%
- 校正后（喂入识别事实）：29037/29037 = 100.0%
- 手牌数专项：校正前 4752/4837 = 98.2%；校正后 4837/4837 = 100.0%

字段明细（校正后 / 校正前）：

| 字段 | 校正后一致 | 校正前一致 |
| --- | --- | --- |
| hp | 4840/4840 = 100.0% | 4792/4840 = 99.0% |
| max_hp | 4840/4840 = 100.0% | 4807/4840 = 99.3% |
| hand_count | 4837/4837 = 100.0% | 4752/4837 = 98.2% |
| alive | 4840/4840 = 100.0% | 4838/4840 = 100.0% |
| equipment | 4840/4840 = 100.0% | 4830/4840 = 99.8% |
| judge | 4840/4840 = 100.0% | 4835/4840 = 99.9% |

## 3. 校正次数与隐藏信息落位

- SIM_CORRECTION 条数：317；类型分布：{"reveal": 4, "hp": 59, "hand_count": 87, "equip": 10, "turn": 40, "phase": 97, "judge": 5, "engine_draw": 15}
- 识别事件处理：{"equip": 6, "other_seat": 8, "game_start": 1, "turn_start": 16, "phase": 94, "draw": 15, "use_card": 46, "damage": 10, "respond": 6, "discard": 3, "heal": 10, "ignored_duplicate": 8, "death": 2, "gain": 1, "other": 1, "judge_zone": 1}
- confirmed_play：成功 32，回退 0；落位方式：{"supplement": 30, "hand_exact": 2}
- 识别出牌喂养：可喂（有牌面+目标）47 条，成功进结算 32 条
- 摸牌引擎化：engine_draw 15 次，与识别摸牌数一致 10 次，不一致回退 5 次（明细见下）
- 识别日志缺目标反推：缺目标 30 条，由后续 伤害/失去手牌/判定区 反推出唯一目标 19 条（{"damage": 7, "self_default": 10, "all_targets": 2}），多义 0 条，仍缺 11 条（识别侧待补目标）
- 因隐藏信息无法唯一落位（保持未知/待确认）的条目：0；类型：{}

engine_draw 明细（识别数 vs 引擎触发后摸牌数）：
```
[
 {
  "seat": 1,
  "recognition_count": 2,
  "base": 2,
  "engine_n": 2,
  "drew": 2,
  "matched": true,
  "auto_answered": 1,
  "frame": 8
 },
 {
  "seat": 2,
  "recognition_count": 3,
  "base": 2,
  "engine_n": 2,
  "drew": 2,
  "matched": false,
  "auto_answered": 0,
  "frame": 23
 },
 {
  "seat": 4,
  "recognition_count": 2,
  "base": 2,
  "engine_n": 2,
  "drew": 2,
  "matched": true,
  "auto_answered": 2,
  "frame": 48
 },
 {
  "seat": 1,
  "recognition_count": 2,
  "base": 2,
  "engine_n": 2,
  "drew": 2,
  "matched": true,
  "auto_answered": 0,
  "frame": 67
 },
 {
  "seat": 2,
  "recognition_count": 3,
  "base": 2,
  "engine_n": 2,
  "drew": 2,
  "matched": false,
  "auto_answered": 0,
  "frame": 86
 },
 {
  "seat": 4,
  "recognition_count": 2,
  "base": 2,
  "engine_n": 2,
  "drew": 2,
  "matched": true,
  "auto_answered": 3,
  "frame": 97
 },
 {
  "seat": 1,
  "recognition_count": 2,
  "base": 2,
  "engine_n": 2,
  "drew": 2,
  "matched": true,
  "auto_answered": 4,
  "frame": 105
 },
 {
  "seat": 2,
  "recognition_count": 3,
  "base": 2,
  "engine_n": 2,
  "drew": 2,
  "matched": false,
  "auto_answered": 0,
  "frame": 121
 },
 {
  "seat": 4,
  "recognition_count": 2,
  "base": 2,
  "engine_n": 2,
  "drew": 2,
  "matched": true,
  "auto_answered": 1,
  "frame": 133
 },
 {
  "seat": 1,
  "recognition_count": 2,
  "base": 2,
  "engine_n": 2,
  "drew": 2,
  "matched": true,
  "auto_answered": 0,
  "frame": 154
 },
 {
  "seat": 2,
  "recognition_count": 3,
  "base": 2,
  "engine_n": 2,
  "drew": 2,
  "matched": false,
  "auto_answered": 0,
  "frame": 171
 },
 {
  "seat": 4,
  "recognition_count": 2,
  "base": 2,
  "engine_n": 2,
  "drew": 2,
  "matched": true,
  "auto_answered": 3,
  "frame": 182
 },
 {
  "seat": 2,
  "recognition_count": 3,
  "base": 2,
  "engine_n": 2,
  "drew": 2,
  "matched": false,
  "auto_answered": 0,
  "frame": 200
 },
 {
  "seat": 4,
  "recognition_count": 2,
  "base": 2,
  "engine_n": 2,
  "drew": 2,
  "matched": true,
  "auto_answered": 4,
  "frame": 211
 },
 {
  "seat": 1,
  "recognition_count": 2,
  "base": 2,
  "engine_n": 2,
  "drew": 2,
  "matched": true,
  "auto_answered": 0,
  "frame": 224
 }
]
```

事件处理异常/回退（31 条，分类 {'no_boundary_for_recorded_play': 13, 'use_without_target': 13, 'engine_draw_mismatch': 5}）：
```
[
 {
  "kind": "no_boundary_for_recorded_play",
  "seat": 2,
  "card": "麒麟弓|heart|5",
  "frame": 0
 },
 {
  "kind": "use_without_target",
  "seat": 1,
  "card": "火攻|diamond|12",
  "frame": 10
 },
 {
  "kind": "no_boundary_for_recorded_play",
  "seat": 2,
  "card": "决斗|spade|1",
  "frame": 20
 },
 {
  "kind": "no_boundary_for_recorded_play",
  "seat": 2,
  "card": "决斗|spade|1",
  "frame": 21
 },
 {
  "kind": "engine_draw_mismatch",
  "seat": 2,
  "recognition_count": 3,
  "base": 2,
  "engine_n": 2,
  "drew": 2,
  "matched": false,
  "auto_answered": 0,
  "frame": 23
 },
 {
  "kind": "no_boundary_for_recorded_play",
  "seat": 2,
  "card": "杀|diamond|8",
  "frame": 24
 },
 {
  "kind": "no_boundary_for_recorded_play",
  "seat": 2,
  "card": "杀|diamond|8",
  "frame": 25
 },
 {
  "kind": "use_without_target",
  "seat": 2,
  "card": "杀|spade|10",
  "frame": 27
 },
 {
  "kind": "no_boundary_for_recorded_play",
  "seat": 2,
  "card": "杀|spade|10",
  "frame": 29
 },
 {
  "kind": "use_without_target",
  "seat": 1,
  "card": "杀|spade|9",
  "frame": 73
 },
 {
  "kind": "use_without_target",
  "seat": 1,
  "card": "杀|diamond|7",
  "frame": 74
 },
 {
  "kind": "no_boundary_for_recorded_play",
  "seat": 2,
  "card": "闪|diamond|11",
  "frame": 82
 },
 {
  "kind": "engine_draw_mismatch",
  "seat": 2,
  "recognition_count": 3,
  "base": 2,
  "engine_n": 2,
  "drew": 2,
  "matched": false,
  "auto_answered": 0,
  "frame": 86
 },
 {
  "kind": "no_boundary_for_recorded_play",
  "seat": 2,
  "card": "仁王盾|club|2",
  "frame": 87
 },
 {
  "kind": "use_without_target",
  "seat": 1,
  "card": "火杀|heart|7",
  "frame": 108
 },
 {
  "kind": "no_boundary_for_recorded_play",
  "seat": 2,
  "card": "闪|diamond|8",
  "frame": 109
 },
 {
  "kind": "no_boundary_for_recorded_play",
  "seat": 2,
  "card": "骅骝|diamond|13",
  "frame": 119
 },
 {
  "kind": "no_boundary_for_recorded_play",
  "seat": 2,
  "card": "桃|heart|8",
  "frame": 120
 },
 {
  "kind": "engine_draw_mismatch",
  "seat": 2,
  "recognition_count": 3,
  "base": 2,
  "engine_n": 2,
  "drew": 2,
  "matched": false,
  "auto_answered": 0,
  "frame": 121
 },
 {
  "kind": "use_without_target",
  "seat": 2,
  "card": "火杀|diamond|4",
  "frame": 123
 }
]
```

## 4. 实时日志流样例（归一化中文：时间/来源/座位·武将/动作/费用/目标/结果/证据帧）

```
23:44:50 [CONFIRMED] 1号位·陆逊 出牌【青釭剑】（目标=—；落位=supplement；证据帧=9）
23:44:57 [CONFIRMED] 1号位·陆逊 出牌【火攻】（目标=[1]；落位=supplement；证据帧=12）
23:45:00 [SIM] 4号位·黄月英 发动【集智】（费用=—；目标=—；结果=—；证据帧=19）
23:45:07 [CONFIRMED] 1号位·陆逊 出牌【闪】（目标=[4]；落位=supplement；证据帧=28）
23:45:47 [CONFIRMED] 4号位·黄月英 出牌【八卦阵】（目标=—；落位=supplement；证据帧=49）
23:45:50 [SIM] 4号位·黄月英 发动【集智】（费用=—；目标=—；结果=—；证据帧=50）
23:45:50 [CONFIRMED] 4号位·黄月英 出牌【无中生有】（目标=[3]；落位=supplement；证据帧=50）
23:45:56 [CONFIRMED] 4号位·黄月英 出牌【杀】（目标=[2]；落位=supplement；证据帧=51）
23:45:56 [CONFIRMED] 4号位·黄月英 出牌【杀】（目标=[2]；落位=supplement；证据帧=52）
23:45:58 [CONFIRMED] 4号位·黄月英 出牌【杀】（目标=[2]；落位=supplement；证据帧=54）
23:45:58 [CONFIRMED] 4号位·黄月英 出牌【杀】（目标=[2]；落位=supplement；证据帧=55）
23:46:00 [CONFIRMED] 4号位·黄月英 出牌【杀】（目标=[2]；落位=supplement；证据帧=57）
23:46:00 [CONFIRMED] 4号位·黄月英 出牌【杀】（目标=[2]；落位=supplement；证据帧=58）
23:46:05 [CONFIRMED] 1号位·陆逊 出牌【桃】（目标=[1]；落位=hand_exact；证据帧=68）
23:46:18 [CONFIRMED] 1号位·陆逊 出牌【杀】（目标=[4]；落位=supplement；证据帧=83）
23:46:19 [CONFIRMED] 1号位·陆逊 出牌【杀】（目标=[4]；落位=supplement；证据帧=84）
23:46:26 [CONFIRMED] 4号位·黄月英 出牌【闪】（目标=[1]；落位=supplement；证据帧=89）
23:46:32 [SIM] 4号位·黄月英 发动【集智】（费用=—；目标=—；结果=—；证据帧=106）
23:46:32 [CONFIRMED] 1号位·陆逊 出牌【桃】（目标=[1]；落位=supplement；证据帧=106）
23:46:36 [CONFIRMED] 1号位·陆逊 出牌【火杀】（目标=[4]；落位=supplement；证据帧=110）
23:46:56 [SIM] 4号位·黄月英 发动【白银狮子】（费用=—；目标=—；结果=4号位回复1点体力；证据帧=137）
23:46:56 [CONFIRMED] 2号位·周瑜 出牌【火杀】（目标=[3]；落位=supplement；证据帧=137）
23:46:59 [CONFIRMED] 1号位·陆逊 出牌【杀】（目标=[4]；落位=supplement；证据帧=141）
23:46:59 [CONFIRMED] 1号位·陆逊 出牌【杀】（目标=[4]；落位=supplement；证据帧=142）
23:47:07 [CONFIRMED] 4号位·黄月英 出牌【桃】（目标=[3]；落位=supplement；证据帧=144）
23:47:09 [CONFIRMED] 1号位·陆逊 出牌【桃】（目标=[1]；落位=supplement；证据帧=155）
23:47:11 [CONFIRMED] 1号位·陆逊 出牌【酒】（目标=[1]；落位=supplement；证据帧=157）
23:47:21 [SIM] 4号位·黄月英 发动【集智】（费用=—；目标=—；结果=—；证据帧=171）
23:47:26 [CONFIRMED] 2号位·周瑜 出牌【铁索连环】（目标=[4]；落位=hand_exact；证据帧=172）
23:47:27 [CONFIRMED] 4号位·黄月英 出牌【无懈可击】（目标=[4]；落位=supplement；证据帧=173）
23:47:31 [SIM] 4号位·黄月英 发动【集智】（费用=—；目标=—；结果=—；证据帧=174）
23:47:31 [CONFIRMED] 4号位·黄月英 出牌【无懈可击】（目标=[4]；落位=supplement；证据帧=174）
23:47:52 [SIM] 4号位·黄月英 发动【集智】（费用=—；目标=—；结果=—；证据帧=200）
23:47:58 [CONFIRMED] 2号位·周瑜 出牌【火攻】（目标=[4]；落位=supplement；证据帧=202）
23:48:13 [CONFIRMED] 4号位·黄月英 出牌【乐不思蜀】（目标=[4]；落位=supplement；证据帧=219）
23:48:13 [CONFIRMED] 4号位·黄月英 出牌【酒】（目标=[3]；落位=supplement；证据帧=220）
23:48:15 [CONFIRMED] 4号位·黄月英 出牌【杀】（目标=[4]；落位=supplement；证据帧=221）
23:48:15 [CONFIRMED] 4号位·黄月英 出牌【杀】（目标=[4]；落位=supplement；证据帧=222）
23:48:20 [CONFIRMED] 1号位·陆逊 出牌【绝影】（目标=—；落位=supplement；证据帧=225）
```

## 5. 结论：以模拟为准 + 识别校正的最小闭环

- **能产出技能事件**：ltk 房间广播 `GameLog` 的 `#InvokeSkill/#InvokeSkillTo` 与 `Animate(InvokeSkill)` 被拦截成结构化事件，带发动者(player_id→seat→武将)、技能中文名、目标、可推断费用、效果（伤害/失去体力）、证据帧；武将技能按武将技能表核对归属。内部 UI 技能（弃牌/选牌等）与牌技能已单列剔除，不混入武将技能统计。
- **校正链路可用**：`set_state` 在任意识别帧覆盖 HP/手牌数/装备/判定/回合/阶段，校正后与识别事实的一致率见上；`confirmed_play` 把识别到的公开出牌先落位（精确牌面 / 识别补充 / 未知槽待确认）再交给 ltk 结算，对手手牌与牌堆顺序始终不伪造（未知槽只记数量）。
- **还差什么**：①`confirmed_play` 只能在模拟器正好处于该座位的出牌请求时喂入，否则会因模拟推进节奏不同出现 `no_boundary_for_recorded_play`；闭环需要在“动作等待窗口”上做更细的对齐（识别侧事件→请求窗口的映射）。②识别日志的“目标待确认”出牌已用后续 伤害/失去手牌/判定区 反推唯一目标（见 §3），反推不出或多义的仍保持 PENDING、交回 AI/记录，不猜；这部分需要识别侧补目标。③识别不出手牌牌面（对手）时，技能/牌序推断只能靠模拟器内部牌序，需在报告中持续标记“模型推断”。④要反向驱动真实客户端还需动作→UI 点击映射（action_bridge），本原型未接。

## 6. 原始数据

- 新局结果：`{"ok": true, "phase": "action", "boundary": true, "hand_counts": {"1": 5, "2": 4, "3": 4, "4": 5}}`
- 模拟器实际武将：`[{"seat": 1, "general": "luxun", "general_name": "陆逊", "hp": 3, "max_hp": 3}, {"seat": 2, "general": "zhouyu", "general_name": "周瑜", "hp": 3, "max_hp": 3}, {"seat": 3, "general": "mini__godguanyu", "general_name": "神关羽", "hp": 5, "max_hp": 5}, {"seat": 4, "general": "huangyueying", "general_name": "黄月英", "hp": 3, "max_hp": 3}]`
- 导入/补丁：`{"ok": true, "diffs": [], "patches": {"generals": [], "hp": []}}`

- 备注：{"json": "D:\\sgs\\ltk引擎\\reports\\shadow_match_234122.json"}
