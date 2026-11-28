# 影子对局报告：实机识屏_20261127_230219

- 录制目录：`D:\sgs\对局记录\实机识屏_20261127_230219`
- 观察帧：922；识别事件行：154；识别日志总行：154
- 座次/武将（识别）：1号位·赵云；2号位·许褚；3号位·魏延；4号位·界典韦
- ltk 载入扩展：`gamemode,utility,shzl,mobile`（已加载武将 565）
- 模拟器武将解析：1号位·赵云→`zhaoyun`(mapping)；2号位·许褚→`xuchu`(mapping)；3号位·魏延→`weiyan`(mapping)；4号位·界典韦→`m_ex__dianwei`(mapping)

## 1. 模拟器能否产出技能事件且归属正确

识别日志里技能相关行：0（识别侧看不到技能发动/归属，这就是本次要由模拟器补齐的部分）

- 模拟器共产出战报/动画事件：{"game_log": 329, "skill": 16, "skill_anim": 16, "confirmed_play": 4}
- **武将技能事件**：6 条（原始广播 16 条，同帧同技能去重后）；归属判定：{"ok": 6}
- 牌/装备技能事件（单列）：0 条；**内部 UI 技能已剔除**：0 条；未知技能：0 条
- 技能事件计数（发动者·技能）：
  - 2号位·许褚 的【裸衣】 × 6

技能事件样例（含发动者/技能/目标/费用/归属/证据帧）：
```
[frame 7][SIM][general] 2号位·许褚 发动【裸衣】 费用=— 目标=— 结果=— skill=luoyi 归属=ok
[frame 20][SIM][general] 2号位·许褚 发动【裸衣】 费用=— 目标=— 结果=— skill=luoyi 归属=ok
[frame 39][SIM][general] 2号位·许褚 发动【裸衣】 费用=— 目标=— 结果=— skill=luoyi 归属=ok
[frame 47][SIM][general] 2号位·许褚 发动【裸衣】 费用=— 目标=— 结果=— skill=luoyi 归属=ok
[frame 102][SIM][general] 2号位·许褚 发动【裸衣】 费用=失去1点体力 目标=— 结果=2号位回复1点体力；2号位失去1点体力；2号位回复1点体力 skill=luoyi 归属=ok
[frame 118][SIM][general] 2号位·许褚 发动【裸衣】 费用=失去1点体力 目标=— 结果=2号位回复1点体力；2号位失去1点体力；2号位回复1点体力；2号位失去1点体力；2号位回复1点体力；2号位失去1点体力；2号位失去1点体力；2号位失去1点体力；2号位失去1点体力；2号位濒死/阵亡；2号位濒死/阵亡 skill=luoyi 归属=ok
```

### 识别事实 ↔ 模拟器技能归属关联

| 座次 | 武将 | 识别事实暗示的技能 | 识别命中次数 | 模拟器是否产出 | 识别事实样例 |
| --- | --- | --- | --- | --- | --- |
| 2 | 许褚 | 裸衣 | 2 | 是 | draw:2号位·许褚 摸了2张牌（摸牌阶段）；draw:2号位·许褚 摸了2张牌（摸牌阶段） |

### 独立新局技能探针（验证“能产出该技能事件并归属正确”）
```
[
 {
  "skill": "强袭",
  "skill_id": "m_ex__qiangxi",
  "seat": 4,
  "general": "界典韦",
  "candidate_targets_player_ids": [
   4,
   1,
   2
  ],
  "attempts": [
   {
    "new_match_ok": true,
    "target_player_id": 4,
    "reached_play_window": true,
    "skill_button_present": true,
    "ui_skill_buttons": [
     "m_ex__qiangxi"
    ],
    "apply_ok": true,
    "skill_events": [
     {
      "seq": 27,
      "skill": "m_ex__qiangxi",
      "skill_zh": "强袭",
      "from": 3,
      "targets": [
       4
      ],
      "cost": [],
      "cost_window": [],
      "effects_window": [
       {
        "arg": 1,
        "arg2": "</b><font color='gray'>(强袭)</font><b>",
        "from": 3,
        "type": "#LoseHP"
       },
       {
        "arg": 1,
        "arg2": "normal_damage",
        "from": 4,
        "to": [
         3
        ],
        "type": "#Damage"
       }
      ],
      "source": "SIM"
     }
    ],
    "effect_summary": "4号位失去1点体力；1号位受到1点普通伤害(来源 4号位)",
    "cost_summary": "—",
    "targets_seat": [
     1
    ],
    "ok": true
   }
  ],
  "ok": true,
  "skill_events": [
   {
    "seq": 27,
    "skill": "m_ex__qiangxi",
    "skill_zh": "强袭",
    "from": 3,
    "targets": [
     4
    ],
    "cost": [],
    "cost_window": [],
    "effects_window": [
     {
      "arg": 1,
      "arg2": "</b><font color='gray'>(强袭)</font><b>",
      "from": 3,
      "type": "#LoseHP"
     },
     {
      "arg": 1,
      "arg2": "normal_damage",
      "from": 4,
      "to": [
       3
      ],
      "type": "#Damage"
     }
    ],
    "source": "SIM"
   }
  ],
  "effect_summary": "4号位失去1点体力；1号位受到1点普通伤害(来源 4号位)",
  "cost_summary": "—",
  "targets_seat": [
   1
  ],
  "ui_skill_buttons": [
   "m_ex__qiangxi"
  ],
  "reached_play_window": true,
  "reason": "已产出“发动+费用/目标/结果”事件窗口"
 }
]
```

> 说明：这是回放之外的独立新局（AI 推进到目标座位出牌窗口后按 SkillButton 主动发动），只用于验证 ltk 模拟器的事件产物与归属能力，不代表本次录像里玩家实际发动过该技能。

## 2. 与识别事实的一致率（逐帧字段对比）

- anchor 帧数：907；set_state 调用：979；anchor/事件错误：0/0
- 校正前（纯模拟漂移）：21469/21600 = 99.4%
- 校正后（喂入识别事实）：21600/21600 = 100.0%
- 手牌数专项：校正前 3522/3600 = 97.8%；校正后 3600/3600 = 100.0%

字段明细（校正后 / 校正前）：

| 字段 | 校正后一致 | 校正前一致 |
| --- | --- | --- |
| hp | 3600/3600 = 100.0% | 3574/3600 = 99.3% |
| max_hp | 3600/3600 = 100.0% | 3590/3600 = 99.7% |
| hand_count | 3600/3600 = 100.0% | 3522/3600 = 97.8% |
| alive | 3600/3600 = 100.0% | 3596/3600 = 99.9% |
| equipment | 3600/3600 = 100.0% | 3589/3600 = 99.7% |
| judge | 3600/3600 = 100.0% | 3598/3600 = 99.9% |

## 3. 校正次数与隐藏信息落位

- SIM_CORRECTION 条数：223；类型分布：{"reveal": 5, "hand_count": 79, "equip": 11, "hp": 35, "turn": 24, "phase": 59, "judge": 2, "engine_draw": 8}
- 识别事件处理：{"game_start": 1, "turn_start": 10, "phase": 58, "use_card": 37, "draw": 8, "equip": 3, "respond": 4, "damage": 13, "lose_hand": 4, "gain": 2, "ignored_duplicate": 4, "judge_zone": 2, "other_seat": 1, "death": 3, "heal": 3, "judge": 1}
- confirmed_play：成功 4，回退 0；落位方式：{"supplement": 4}
- 识别出牌喂养：可喂（有牌面+目标）32 条，成功进结算 4 条
- 摸牌引擎化：engine_draw 8 次，与识别摸牌数一致 8 次，不一致回退 0 次（明细见下）
- 识别日志缺目标反推：缺目标 24 条，由后续 伤害/失去手牌/判定区 反推出唯一目标 11 条（{"damage": 6, "self_default": 5}），多义 1 条，仍缺 13 条（识别侧待补目标）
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
  "frame": 7
 },
 {
  "seat": 2,
  "recognition_count": 2,
  "base": 2,
  "engine_n": 2,
  "drew": 2,
  "matched": true,
  "auto_answered": 8,
  "frame": 20
 },
 {
  "seat": 3,
  "recognition_count": 2,
  "base": 2,
  "engine_n": 2,
  "drew": 2,
  "matched": true,
  "auto_answered": 0,
  "frame": 39
 },
 {
  "seat": 1,
  "recognition_count": 2,
  "base": 2,
  "engine_n": 2,
  "drew": 2,
  "matched": true,
  "auto_answered": 0,
  "frame": 74
 },
 {
  "seat": 3,
  "recognition_count": 2,
  "base": 2,
  "engine_n": 2,
  "drew": 2,
  "matched": true,
  "auto_answered": 0,
  "frame": 102
 },
 {
  "seat": 4,
  "recognition_count": 2,
  "base": 2,
  "engine_n": 2,
  "drew": 2,
  "matched": true,
  "auto_answered": 0,
  "frame": 117
 },
 {
  "seat": 1,
  "recognition_count": 2,
  "base": 2,
  "engine_n": 2,
  "drew": 2,
  "matched": true,
  "auto_answered": 0,
  "frame": 135
 },
 {
  "seat": 2,
  "recognition_count": 2,
  "base": 2,
  "engine_n": 2,
  "drew": 2,
  "matched": true,
  "auto_answered": 0,
  "frame": 143
 }
]
```

事件处理异常/回退（40 条，分类 {'use_without_target': 13, 'no_boundary_for_recorded_play': 26, 'request_not_play': 1}）：
```
[
 {
  "kind": "use_without_target",
  "seat": 1,
  "card": "杀|diamond|6",
  "frame": 6
 },
 {
  "kind": "no_boundary_for_recorded_play",
  "seat": 1,
  "card": "藤甲|club|2",
  "frame": 8
 },
 {
  "kind": "use_without_target",
  "seat": 1,
  "card": "火攻|diamond|12",
  "frame": 9
 },
 {
  "kind": "no_boundary_for_recorded_play",
  "seat": 3,
  "card": "无懈可击|heart|1",
  "frame": 10
 },
 {
  "kind": "no_boundary_for_recorded_play",
  "seat": 1,
  "card": "杀|diamond|6",
  "frame": 11
 },
 {
  "kind": "request_not_play",
  "seat": 2,
  "command": "AskForSkillInvoke",
  "frame": 21
 },
 {
  "kind": "use_without_target",
  "seat": 2,
  "card": "过河拆桥|heart|12",
  "frame": 22
 },
 {
  "kind": "use_without_target",
  "seat": 2,
  "card": "过河拆桥|club|3",
  "frame": 23
 },
 {
  "kind": "use_without_target",
  "seat": 2,
  "card": "顺手牵羊|diamond|4",
  "frame": 26
 },
 {
  "kind": "use_without_target",
  "seat": 2,
  "card": "杀|heart|10",
  "frame": 28
 },
 {
  "kind": "no_boundary_for_recorded_play",
  "seat": 3,
  "card": "铁索连环|club|12",
  "frame": 40
 },
 {
  "kind": "use_without_target",
  "seat": 4,
  "card": "过河拆桥|spade|3",
  "frame": 48
 },
 {
  "kind": "no_boundary_for_recorded_play",
  "seat": 4,
  "card": "过河拆桥|spade|3",
  "frame": 49
 },
 {
  "kind": "no_boundary_for_recorded_play",
  "seat": 3,
  "card": "藤甲|spade|2",
  "frame": 52
 },
 {
  "kind": "use_without_target",
  "seat": 4,
  "card": "过河拆桥|spade|4",
  "frame": 54
 },
 {
  "kind": "no_boundary_for_recorded_play",
  "seat": 4,
  "card": "无中生有|heart|8",
  "frame": 55
 },
 {
  "kind": "use_without_target",
  "seat": 4,
  "card": "杀|diamond|13",
  "frame": 56
 },
 {
  "kind": "no_boundary_for_recorded_play",
  "seat": 3,
  "card": "闪|diamond|11",
  "frame": 57
 },
 {
  "kind": "no_boundary_for_recorded_play",
  "seat": 4,
  "card": "杀|diamond|13",
  "frame": 58
 },
 {
  "kind": "no_boundary_for_recorded_play",
  "seat": 4,
  "card": "过河拆桥|spade|4",
  "frame": 59
 }
]
```

## 4. 实时日志流样例（归一化中文：时间/来源/座位·武将/动作/费用/目标/结果/证据帧）

```
15:03:16 [SIM] 2号位·许褚 发动【裸衣】（费用=—；目标=—；结果=—；证据帧=7）
23:03:34 [SIM] 2号位·许褚 发动【裸衣】（费用=—；目标=—；结果=—；证据帧=20）
23:03:38 [CONFIRMED] 2号位·许褚 出牌【过河拆桥】（目标=[4]；落位=supplement；证据帧=24）
23:03:43 [CONFIRMED] 2号位·许褚 出牌【雷杀】（目标=[4]；落位=supplement；证据帧=29）
23:03:43 [CONFIRMED] 2号位·许褚 出牌【雷杀】（目标=[4]；落位=supplement；证据帧=30）
23:03:52 [SIM] 2号位·许褚 发动【裸衣】（费用=—；目标=—；结果=—；证据帧=39）
23:04:00 [SIM] 2号位·许褚 发动【裸衣】（费用=—；目标=—；结果=—；证据帧=47）
23:04:59 [SIM] 2号位·许褚 发动【裸衣】（费用=失去1点体力、失去1点体力；目标=—；结果=2号位回复1点体力；2号位失去1点体力；2号位回复1点体力；证据帧=102）
23:05:15 [SIM] 2号位·许褚 发动【裸衣】（费用=失去1点体力、失去1点体力、失去1点体力、失去1点体力；目标=—；结果=2号位回复1点体力；2号位失去1点体力；2号位回复1点体力；2号位失去1点体力；2号位回复1点体力；2号位失去1点体力；2号位失去1点体力；2号位失去1点体力；2号位失去1点体力；2号位濒死/阵亡；2号位濒死/阵亡；证据帧=118）
23:05:15 [CONFIRMED] 2号位·许褚 出牌【杀】（目标=[4]；落位=supplement；证据帧=118）
```

## 5. 结论：以模拟为准 + 识别校正的最小闭环

- **能产出技能事件**：ltk 房间广播 `GameLog` 的 `#InvokeSkill/#InvokeSkillTo` 与 `Animate(InvokeSkill)` 被拦截成结构化事件，带发动者(player_id→seat→武将)、技能中文名、目标、可推断费用、效果（伤害/失去体力）、证据帧；武将技能按武将技能表核对归属。内部 UI 技能（弃牌/选牌等）与牌技能已单列剔除，不混入武将技能统计。
- **校正链路可用**：`set_state` 在任意识别帧覆盖 HP/手牌数/装备/判定/回合/阶段，校正后与识别事实的一致率见上；`confirmed_play` 把识别到的公开出牌先落位（精确牌面 / 识别补充 / 未知槽待确认）再交给 ltk 结算，对手手牌与牌堆顺序始终不伪造（未知槽只记数量）。
- **还差什么**：①`confirmed_play` 只能在模拟器正好处于该座位的出牌请求时喂入，否则会因模拟推进节奏不同出现 `no_boundary_for_recorded_play`；闭环需要在“动作等待窗口”上做更细的对齐（识别侧事件→请求窗口的映射）。②识别日志的“目标待确认”出牌已用后续 伤害/失去手牌/判定区 反推唯一目标（见 §3），反推不出或多义的仍保持 PENDING、交回 AI/记录，不猜；这部分需要识别侧补目标。③识别不出手牌牌面（对手）时，技能/牌序推断只能靠模拟器内部牌序，需在报告中持续标记“模型推断”。④要反向驱动真实客户端还需动作→UI 点击映射（action_bridge），本原型未接。

## 6. 原始数据

- 新局结果：`{"ok": true, "phase": "action", "boundary": true, "hand_counts": {"1": 5, "2": 4, "3": 4, "4": 5}}`
- 模拟器实际武将：`[{"seat": 1, "general": "zhaoyun", "general_name": "赵云", "hp": 4, "max_hp": 4}, {"seat": 2, "general": "xuchu", "general_name": "许褚", "hp": 4, "max_hp": 4}, {"seat": 3, "general": "weiyan", "general_name": "魏延", "hp": 4, "max_hp": 4}, {"seat": 4, "general": "m_ex__dianwei", "general_name": "界典韦", "hp": 4, "max_hp": 4}]`
- 导入/补丁：`{"ok": true, "diffs": [], "patches": {"generals": [], "hp": []}}`

- 备注：{"json": "D:\\sgs\\ltk引擎\\reports\\shadow_match_230219.json"}
