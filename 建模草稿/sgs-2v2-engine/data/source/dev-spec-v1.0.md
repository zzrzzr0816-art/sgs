# 三国杀 2v2 专用策略模型训练系统——最终交付文档

版本：v1.0  
交付对象：Trae  
用途：作为后续数据建模、训练系统开发、模型训练、评测与实时接入的最高优先级执行文档。  
核心原则：

> **模型学习“如何在结构化牌局中决策”，而不是背具体武将、技能名或固定套路。**

---

# 目录

1. 项目目标  
2. 核心设计原则  
3. 总体系统架构  
4. 牌局统一坐标系  
5. 游戏状态建模  
6. 日志与事件模型  
7. 回合、阶段与决策窗口  
8. 卡牌、技能与规则 IR  
9. 复杂机制统一抽象  
10. 武将替换 / 变身机制  
11. 版本化规则系统  
12. 手牌、转化与虚拟牌  
13. 隐藏信息与 Belief State  
14. 合法动作与动作空间  
15. 收益、价值与长期目标  
16. Policy / Value / Belief 模型  
17. 多步搜索与动作序列  
18. 训练数据构造  
19. Ground Truth 隔离  
20. 标签与训练目标  
21. 数据增强  
22. 固定评测集  
23. 历史错题库  
24. Skill IR 解析可靠性  
25. 错误处理与失败机制  
26. 开发阶段 P0～P8  
27. 每阶段固定产出  
28. 首轮执行要求  
29. 首轮必须验证的机制  
30. 禁止事项  
31. 最终验收标准  
32. Trae 执行口令

---

# 1. 项目目标

构建一个面向三国杀 2v2 的专用策略模型训练系统。

系统输入不是截图，而是：

```text
游戏原生日志
+
每条关键日志之后的完整牌局状态
+
当前隐藏信息预测
+
当前技能 / 卡牌规则 IR
+
当前合法动作
```

模型最终任务：

> 给定当前牌局状态、最近事件、技能规则、隐藏信息信念和合法动作，判断哪个动作最有利于己方最终获胜。

最终数据流：

```text
Game Log
   ↓
Event Parser
   ↓
State Builder
   ↓
Belief State
   ↓
Skill / Card IR
   ↓
Legal Action Generator
   ↓
Policy / Search / Value
   ↓
Best Action
```

最终不是训练一个“会聊天的三国杀模型”，而是训练：

```text
结构化牌局状态
→ 决策
```

---

# 2. 核心设计原则

## 2.1 不训练具体武将

武将名可以保留用于：

- 日志追踪
- 调试
- 展示
- 规则模板索引

但策略模型不能主要依赖：

```text
“张角”
“关索”
“鲍三娘”
```

来直接做决策。

错误学习方式：

```text
看到张角
→ 不杀
```

正确学习方式：

```text
使用杀
→ 对方可能响应闪
→ 响应闪可能触发技能
→ 技能可能造成己方损失
→ 综合期望收益下降
```

原因：

- 武将会改版
- 技能会修改
- 平台版本不同
- 新武将持续加入
- 同名武将可能有多个版本

---

## 2.2 规则在模型外，策略在模型内

外部系统负责：

```text
会发生什么
```

模型负责：

```text
什么更值得做
```

### 模型外明确维护

- 游戏阶段
- 事件顺序
- 合法动作
- 卡牌规则
- 技能规则
- 次数限制
- 距离
- 座次
- 判定
- 延时效果
- 特殊标记
- 技能获得 / 失去 / 禁用
- 手牌转化
- 规则修改
- 武将变身
- 生命周期

### 模型内部学习

- 资源价值
- 风险
- 卡牌保留价值
- 长短期收益
- 队友收益
- 敌方收益
- 出牌顺序
- 技能发动时机
- 不发动技能的价值
- 多步组合
- 最终胜率

---

# 3. 总体系统架构

```text
                   ┌──────────────┐
                   │ 原始游戏日志 │
                   └──────┬───────┘
                          ↓
                   ┌──────────────┐
                   │ Log Parser   │
                   └──────┬───────┘
                          ↓
                   ┌──────────────┐
                   │ Event Stream │
                   └──────┬───────┘
                          ↓
                   ┌──────────────┐
                   │ State Builder│
                   └──────┬───────┘
                          ↓
        ┌─────────────────┼─────────────────┐
        ↓                 ↓                 ↓
  Belief State        Skill / Card IR   Rule State
        └─────────────────┼─────────────────┘
                          ↓
                 Legal Action Generator
                          ↓
                       Pruning
                          ↓
                 Candidate Actions
                          ↓
             ┌────────────┴────────────┐
             ↓                         ↓
       Policy Model                 Search
                                       ↓
                                  Value Model
             └────────────┬────────────┘
                          ↓
                     Best Action
                          ↓
                  Execution / Replay
```

---

# 4. 牌局统一坐标系

必须同时存在三类身份。

## 4.1 Player ID

代表真实玩家实体：

```text
player_A
player_B
player_C
player_D
```

特点：

- 一局内固定
- 不因换座改变
- 不因武将变身改变
- 不因技能获得改变

---

## 4.2 Seat ID

桌面当前座次：

```text
P1
P2
P3
P4
```

示例：

```text
player_A → P1
player_B → P2
player_C → P3
player_D → P4
```

如果技能调换座次：

```text
player_A ↔ player_C
```

则变成：

```text
player_A → P3
player_C → P1
```

Player ID 不变。

---

## 4.3 Relation

从当前决策者视角：

```text
SELF
ALLY
ENEMY
```

可扩展：

```text
ENEMY_A
ENEMY_B
```

关系不能和座位绑定。

禁止模型学到：

```text
P2 通常是敌人
```

正确目标：

```text
当前敌人的状态和能力是什么
```

---

# 5. 游戏状态建模

每条关键日志后必须附带完整状态快照。

每名玩家至少包含：

```text
player_id
seat_id
relation

general_id
general_version
general_name

hp
max_hp
armor
alive

gender
kingdom

hand_count
known_hand
unknown_hand_count

equipment
judgement_zone

marks
special_resources

native_skills
granted_skills
temporary_skills
disabled_skills

status
```

---

## 5.1 手牌信息

建议：

```text
hand_count
confirmed_cards
unknown_count
```

例如：

```text
P2:
  hand_count: 4
  confirmed_cards:
    - 闪
  unknown_count: 3
```

---

## 5.2 特殊资源

必须独立建模：

```text
armor
rage
marks
skill_tokens
limited_skill_used
usage_counter
```

不能全部塞进 HP。

---

## 5.3 基础状态必须与技能分离

例如：

```text
初始体力
体力上限
护甲
性别
势力
武将名
武将版本
```

必须独立存在。

不能因为某角色当前体力是 4 就认为其体力上限也是 4。

---

# 6. 日志与事件模型

整个游戏统一视为事件驱动系统。

例如使用【杀】：

```text
CardUseDeclared
↓
TargetSelected
↓
TargetConfirmed
↓
BecomeTarget
↓
ResponseWindow
↓
CardResponded / NoResponse
↓
CardEffectResolve
↓
Damage
↓
HpChange
↓
DyingCheck
↓
CardResolutionFinished
```

---

## 6.1 日志必须是时间轴

例如：

```text
184 P1 使用【杀】
185 P1 指定 P3
186 P3 成为目标
187 P3 获得响应窗口
188 P3 打出【闪】
189 【闪】结算
190 【杀】被抵消
191 【杀】结算结束
```

---

## 6.2 每条关键日志后附完整状态

形式：

```text
Event N
+
State N
```

这样模型不需要自己长期维护全部状态。

---

# 7. 回合、阶段与决策窗口

必须显式建模六阶段：

```text
TurnStart

PhaseStart(PREPARE)
PhaseEnd(PREPARE)

PhaseStart(JUDGE)
PhaseEnd(JUDGE)

PhaseStart(DRAW)
PhaseEnd(DRAW)

PhaseStart(PLAY)
PhaseEnd(PLAY)

PhaseStart(DISCARD)
PhaseEnd(DISCARD)

PhaseStart(FINISH)
PhaseEnd(FINISH)

TurnEnd
```

---

## 7.1 决策窗口

每个需要玩家选择的时点都必须生成：

```text
DecisionWindow
```

至少包含：

```text
decision_owner
window_type
current_event
current_phase
response_to
legal_actions
active_modifiers
deadline
```

例如：

```text
window_type = PLAY_PHASE_ACTION
```

或：

```text
window_type = RESPONSE_DODGE
```

---

# 8. 卡牌、技能与规则 IR

自然语言技能不能直接交给策略模型自行猜测。

必须先转换为结构化 IR。

基础结构：

```text
Trigger
Condition
Activation
Cost
Target
Effect
UsageLimit
Duration
Priority
```

示例：

```text
当你成为【杀】的目标后，你可以摸一张牌。
```

解析为：

```text
Trigger:
  event = BECOME_TARGET

Condition:
  event.target == SELF
  event.card.name == SLASH

Activation:
  OPTIONAL

Cost:
  NONE

Effect:
  DRAW(SELF, 1)
```

---

# 9. 复杂机制统一抽象

复杂机制尽量统一拆成通用原语。

必须支持至少以下 12 类：

```text
1. Event
2. StateMutation
3. ResourceMutation
4. ZoneMutation
5. PhaseMutation
6. TopologyMutation
7. SkillMutation
8. RuleModifier
9. Transformation
10. PersistentEffect
11. Duration
12. CharacterMutation
```

---

## 9.1 Event

表示：

```text
发生了什么
```

---

## 9.2 StateMutation

普通状态变化。

---

## 9.3 ResourceMutation

例如：

```text
HP
MAX_HP
ARMOR
MARK
USAGE_COUNT
SKILL_RESOURCE
```

---

## 9.4 ZoneMutation

牌区域变化：

```text
HAND
EQUIPMENT
JUDGEMENT
DRAW_PILE
DISCARD_PILE
TABLE
SPECIAL_ZONE
```

---

## 9.5 PhaseMutation

必须支持：

```text
SKIP_PHASE
INSERT_PHASE
EXTRA_PHASE
REPEAT_PHASE
REPLACE_PHASE
END_PHASE_EARLY
```

例如跳过出牌阶段：

```text
PhaseMutation:
  type = SKIP
  target = PLAY
  scope = CURRENT_TURN
```

日志仍然写：

```text
PLAY_PHASE_SKIPPED
```

---

## 9.6 TopologyMutation

表示：

```text
座次变化
距离关系变化
相邻关系变化
```

例如：

```text
SwapSeat(player_A, player_C)
```

之后必须重新计算：

```text
seat mapping
adjacency
distance
attack range
```

---

## 9.7 SkillMutation

支持：

```text
ADD
REMOVE
DISABLE
ENABLE
COPY
TEMPORARY_GRANT
```

技能集合不能假设固定。

---

## 9.8 RuleModifier

用于修改游戏规则，例如：

```text
无距离限制
额外使用一张杀
不能使用桃
不能成为杀目标
无次数限制
```

示例：

```text
RuleModifier:
  rule = SLASH_DISTANCE_CHECK
  operation = BYPASS
```

---

## 9.9 Transformation

用于：

```text
红色牌视为杀
黑色牌视为无懈可击
某装备牌当杀
某牌响应时视为闪
```

必须保留：

```text
physical_card
virtual_card
original_suit
original_rank
original_type
transformation_source
```

---

## 9.10 PersistentEffect

用于：

```text
延时锦囊
持续状态
未来触发器
```

例如【乐不思蜀】：

```text
使用
↓
进入判定区
↓
CreatePersistentEffect
↓
未来判定阶段触发
↓
判定
↓
可能产生 SKIP PLAY
```

---

## 9.11 Duration

所有临时效果必须明确生命周期：

```text
THIS_EVENT
THIS_CARD
THIS_PHASE
THIS_TURN
UNTIL_NEXT_TURN
UNTIL_SOURCE_DIES
PERMANENT
CUSTOM_CONDITION
```

---

# 10. 武将替换 / 变身机制

必须正式加入：

```text
CharacterMutation
```

用于处理：

- 变身为另一武将
- 替换武将
- 临时变身
- 恢复原武将
- 双将切换
- 复制武将模板
- 更换角色基础属性

---

## 10.1 Player 与 Character 必须分离

正确结构：

```text
PlayerEntity
│
├── player_id
├── team
├── seat
├── hand
├── equipment
├── game_history
│
└── CharacterInstance
     ├── general_id
     ├── general_version
     ├── name
     ├── gender
     ├── kingdom
     ├── max_hp
     ├── skills
     └── character_bound_state
```

例如鲍三娘相关“许身”版本存在：

```text
某角色
→ 用关索替换其武将
```

则：

```text
PlayerEntity 不变
```

但：

```text
CharacterInstance:
旧武将
→
关索
```

---

## 10.2 CharacterMutation 至少支持

```text
REPLACE_GENERAL
TRANSFORM_GENERAL
RESTORE_GENERAL
CHANGE_GENDER
CHANGE_KINGDOM
CHANGE_NAME
CHANGE_BASE_MAX_HP
CHANGE_GENERAL_TEMPLATE
```

---

## 10.3 替换时必须明确保留与重置规则

例如：

```text
CharacterReplacement:
  target = player_B

  from_general = XXX
  to_general = GUAN_SUO

  preserve:
    player_id = true
    seat = true
    team_relation = true
    cards = rule_defined
    equipment = rule_defined
    marks = rule_defined

  replace:
    general_name = true
    gender = true
    kingdom = true
    native_skills = true
    base_max_hp = rule_defined
```

不能让策略模型猜：

```text
哪些保留
哪些清除
哪些重新计算
```

必须由规则版本明确。

---

# 11. 版本化规则系统

仅保存：

```text
general_name = 鲍三娘
```

是不够的。

必须至少保存：

```text
general_id
general_version
platform
ruleset
patch_version
```

原因：

- 移动版
- OL
- 十周年
- 一将成名
- 其他版本

同名角色技能可能不同。

---

## 11.1 GeneralTemplate

建议：

```text
GeneralTemplate:
  general_id
  version_id
  platform
  ruleset
  name
  gender
  kingdom
  base_max_hp
  initial_hp
  initial_armor
  native_skills
```

---

## 11.2 SkillTemplate

建议：

```text
SkillTemplate:
  skill_id
  version_id
  source_general
  text
  parsed_ir
```

策略模型读取的是：

```text
Skill IR
```

不是只读技能名。

---

# 12. 手牌、转化与虚拟牌

一张实体牌可以拥有多个使用方式。

例如：

```text
红桃桃
```

在某技能下：

```text
红色牌可当杀
```

则：

```text
PhysicalCard:
  name = PEACH

Capabilities:
  - use_as = PEACH
  - use_as = SLASH
    source = skill_x
```

合法动作展开：

```text
桃
├─ 当桃使用
├─ 转化为杀攻击 P2
├─ 转化为杀攻击 P4
├─ 弃置
└─ 保留
```

策略模型要学习：

```text
转化为杀
=
获得攻击价值
-
失去治疗价值
```

---

# 13. 隐藏信息与 Belief State

三国杀属于部分可观测博弈。

必须分离：

```text
confirmed
possible
unknown
ground_truth
```

---

## 13.1 Belief State

至少包括：

```text
HiddenHandBelief
DeckBelief
UnknownCardLocation
OpponentResponseBelief
```

示例：

```text
P2:
  hand_count: 4
  confirmed:
    闪: 1
  unknown_count: 3

  belief:
    杀: 0.46
    桃: 0.21
    闪: 0.38
    无懈可击: 0.17
```

---

## 13.2 必须区分两个概率

```text
P(对方有闪)
```

和：

```text
P(对方会出闪 | 当前局面)
```

因为：

```text
有闪
≠
一定应该出闪
```

例如对方可能故意掉血触发技能。

---

# 14. 合法动作与动作空间

策略模型不负责最基础的合法性判断。

外部规则引擎生成：

```text
LegalActions
```

例如：

```text
Slash(P2)
Slash(P4)
Equip(weapon_01)
ActivateSkill(skill_x, P3)
EndPlayPhase
```

---

## 14.1 Pass / Decline 必须是合法动作

必须支持：

```text
不发动技能
不出闪
不使用无懈
不救人
不追加目标
不继续出杀
结束出牌阶段
放弃可选效果
```

不能：

```text
能发动
→
默认发动
```

---

# 15. 收益、价值与长期目标

禁止用固定线性值作为最终策略：

```text
掉1血 = +1
摸1牌 = +0.5
```

可以作为中间特征，但不是最终目标。

---

## 15.1 Utility Vector

建议包含：

```text
HP
Hand
Equipment
CardQuality
CardFlexibility
DamagePotential
Defense
Tempo
Position
SkillResource
KillProbability
DeathRisk
AllyBenefit
EnemyBenefit
FuturePotential
InformationValue
```

---

## 15.2 最终目标

模型最终应尽量优化：

```text
Win Probability
```

或：

```text
Δ Win Probability
```

即：

```text
某动作对己方最终胜率的边际影响
```

---

# 16. Policy / Value / Belief 模型

至少预留三个模块。

---

## 16.1 Belief Model

负责：

```text
隐藏手牌预测
牌堆分布预测
关键响应牌概率
对手响应行为概率
```

---

## 16.2 Policy Model

输入：

```text
Recent Events
Current State
Belief State
Skill IR
Legal Actions
```

输出：

```text
Action Ranking
```

或：

```text
Action Probability
```

---

## 16.3 Value Model

输入：

```text
State
```

输出：

```text
Current Position Value
```

或：

```text
State + Action
→ Value
```

后续用于浅层搜索。

---

# 17. 多步搜索与动作序列

仅评价当前一步是不够的。

例如：

```text
技能换牌
→ 装备
→ 使用杀
```

第一步即时收益可能很低，但整个组合很强。

所以后续应支持：

```text
State
↓
Action
↓
Future State
↓
Best Future Action
↓
Value
```

第一阶段不需要深搜索。

优先：

```text
当前回合后续 2～5 步
```

---

# 18. 训练数据构造

每个决策点建议形成独立训练样本。

推荐结构：

```json
{
  "match_id": "xxx",
  "decision_id": "xxx_184",

  "recent_events": [],

  "state": {
    "turn": {},
    "players": {},
    "zones": {},
    "topology": {},
    "persistent_effects": [],
    "rule_modifiers": []
  },

  "belief": {
    "players": {}
  },

  "skills": {
    "P1": [],
    "P2": [],
    "P3": [],
    "P4": []
  },

  "decision_window": {
    "owner": "P1",
    "type": "PLAY_PHASE",
    "legal_actions": []
  },

  "actual_action": {},

  "labels": {
    "preferred_action": null,
    "action_quality": null,
    "state_value": null,
    "eventual_result": null
  },

  "ground_truth": {}
}
```

---

# 19. Ground Truth 隔离

必须严格区分：

```text
observable_state
belief_state
ground_truth
```

例如：

```text
对手真实手牌：
杀 / 闪 / 桃
```

但当前只知道：

```text
闪
```

策略模型输入只能看到：

```text
confirmed = 闪
unknown_count = 2
belief = ...
```

真实：

```text
杀 / 闪 / 桃
```

只能用于：

- Belief Model 训练
- 数据分析
- 回放
- 评测

禁止泄漏给策略模型。

---

# 20. 标签与训练目标

原始日志中的“实际动作”不能默认当成正确答案。

必须区分：

```text
actual_action
preferred_action
action_quality
eventual_result
```

原因：

日志玩家可能：

- 打错
- 随机
- 操作一般
- 策略错误
- 超时
- 误点

---

## 20.1 Behavior Cloning

允许第一版建立：

```text
Behavior Cloning Baseline
```

但必须明确：

```text
仅作为 baseline
```

不能当最终策略模型。

---

## 20.2 时序信用分配

不能：

```text
赢了
→
前面每一步都正确
```

也不能：

```text
输了
→
所有动作都错误
```

需要逐步支持：

```text
State S
Action A
Future Events
Outcome
Value(S,A)
```

可采用：

```text
n-step return
bootstrapped value
action ranking
counterfactual comparison
teacher correction
rollout comparison
```

首版不要求全部实现，但 Schema 必须兼容。

---

# 21. 数据增强

至少加入三类。

---

## 21.1 座次随机化

相同局面随机变换：

```text
P1/P2/P3/P4
```

避免模型记住座位偏见。

---

## 21.2 武将名 Mask

训练 / 评测时支持：

```text
general_name = MASKED
```

只保留：

```text
GeneralTemplate
Skill IR
```

用于检测模型是否在背武将名字。

---

## 21.3 同构状态重映射

可以随机重映射：

```text
player_id
seat_id
skill_internal_id
card_instance_id
```

确保模型学习结构，不学字符串。

---

# 22. 固定评测集

正式训练前必须建立固定评测集。

至少包含：

```text
普通基本牌
技能触发
锦囊
延时锦囊
手牌转化
隐藏信息
主动技能
不发动技能
阶段跳过
额外阶段
动态技能
技能失效
座次变化
武将替换 / 变身
复杂多步组合
无懈链
历史错题
```

---

## 22.1 首版数量

建议：

```text
200 个固定决策点
```

后续：

```text
500+
```

---

## 22.2 每题保存

```text
State
Belief
Skill IR
Legal Actions

Best Action
Acceptable Actions
Clearly Bad Actions
Reason
```

---

## 22.3 固定指标

每个版本必须输出：

```text
Top-1 Accuracy
Acceptable Action Rate
Clearly Bad Action Rate
Critical Mistake Rate
Average Decision Latency
P95 Decision Latency
Illegal Action Rate
```

---

# 23. 历史错题库

典型错题应独立维护。

例如：

```text
明知对方响应后可能触发高风险技能，
仍然为了逼一张闪主动制造负收益。
```

每条错题保存：

```text
原始状态
错误动作
正确动作
可接受动作
错误原因
涉及技能
涉及规则
涉及收益
修正标签
```

用途：

```text
训练
+
回归测试
```

---

# 24. Skill IR 解析可靠性

禁止：

```text
LLM
→
直接输出 IR
→
直接执行
```

必须：

```text
技能文本
↓
Parser / LLM
↓
Schema Validation
↓
Rule Consistency Check
↓
自动测试
↓
Executable IR
```

---

## 24.1 每个技能自动生成测试

尽量包含：

```text
可发动
不可发动
错误阶段
次数耗尽
非法目标
生命周期结束
多目标
嵌套事件
```

---

## 24.2 无法解析时

必须停止。

输出：

```text
Unsupported Rule
原始技能文本
无法映射部分
当前缺失原语
建议扩展
影响范围
```

禁止静默猜测。

---

# 25. 错误处理与失败机制

遇到以下情况必须停止当前步骤：

- 日志字段缺失
- 状态冲突
- Skill IR 无法表达
- Ground Truth 泄漏
- Legal Actions 异常
- 回放状态不一致
- 测试集污染
- 模型输出非法动作
- 版本信息缺失
- 武将替换后的状态无法确定

输出固定格式：

```text
ERROR

发生位置：
输入：
预期：
实际：
可能原因：
影响范围：
建议修复：
是否需要修改 Schema：
是否需要修改 IR：
是否需要修改开发文档：
```

禁止：

```text
填默认值继续跑
```

---

# 26. 开发阶段 P0～P8

## P0：数据规范

完成：

- Event Schema
- State Schema
- Belief Schema
- Decision Window Schema
- Ground Truth Schema
- Player / Seat / Relation
- GeneralTemplate
- SkillTemplate
- CharacterMutation
- Duration
- RuleModifier
- Skill IR

验收：

```text
至少完整表达一局真实 2v2
```

---

## P1：原生日志 → 结构化数据

目标：

```text
原始日志
↓
Event
↓
State Snapshot
```

任意决策点都能知道：

```text
发生了什么
当前四人状态
当前已知什么
当前未知什么
当前可以做什么
```

---

## P2：规则 / 技能 IR

覆盖：

```text
基本牌
锦囊
装备
判定
延时锦囊
阶段
技能触发
手牌转化
RuleModifier
动态技能
座次变化
武将替换
生命周期
```

---

## P3：固定评测集 + Baseline

建立：

```text
Random Legal Baseline
Rule Baseline
Behavior Cloning Baseline
```

所有后续模型与基线比较。

---

## P4：Policy Model v1

目标：

```text
State + Belief + Skill IR + LegalActions
→ Action Ranking
```

首版可只处理单步决策。

记录：

```text
模型版本
训练集版本
测试集版本
准确率
错误率
非法动作率
延迟
模型大小
```

---

## P5：Value Model

目标：

```text
State
→ Value
```

或：

```text
State + Action
→ Value
```

逐步逼近：

```text
Win Probability
```

---

## P6：Belief Model

目标：

```text
Observable History
→ Hidden Information Distribution
```

至少：

```text
关键响应牌概率
手牌类别概率
```

后续扩展：

```text
DeckBelief
OpponentPolicy
```

---

## P7：浅层搜索

流程：

```text
Candidate Action
↓
State Transition
↓
Future Actions
↓
Value
↓
Backpropagate
```

优先：

```text
本回合 2～5 步
```

---

## P8：实时接入

输入：

```text
实时游戏日志
```

输出：

```text
推荐动作
候选动作排名
置信度
关键风险
必要的简短原因
```

---

# 27. 每阶段固定产出

每阶段必须输出：

```text
1. 本阶段完成内容
2. 新增文件
3. 修改文件
4. Schema 变化
5. 测试结果
6. 未解决问题
7. 风险
8. 最耗时间部分
9. 最耗 Token / 算力部分
10. 是否发现原计划错误
11. 下一阶段建议
```

---

# 28. 首轮执行要求

收到本文件后：

**不要立即开始大规模训练。**

第一轮只做：

```text
A. 检查现有日志格式
B. 正式设计 Schema
C. 选少量真实日志端到端转换
D. 验证 Skill IR
E. 验证 CharacterMutation
F. 建立最小固定评测集
G. 给出训练基线方案
```

禁止首轮：

```text
全部日志
→
清洗
→
直接微调
```

必须先确认：

```text
数据结构正确
规则表达正确
标签边界正确
```

---

# 29. 首轮必须验证的机制

至少验证以下真实或人工构造案例：

```text
1. 普通杀 → 闪 → 结算
2. 成为目标触发技能
3. 响应后触发技能
4. 无懈可击链
5. 延时锦囊
6. 跳过出牌阶段
7. 额外阶段
8. 手牌视为其他牌
9. 一张实体牌多个用途
10. 调换座次
11. 距离重新计算
12. 临时获得技能
13. 失去技能
14. 技能失效
15. 主动技能选择不发动
16. 出牌阶段限一次
17. 本回合额外使用次数
18. 特殊标记
19. 护甲
20. 隐藏手牌预测
21. 判断牌概率
22. 武将替换 / 变身
23. 变身后技能集合变化
24. 变身后性别 / 势力变化
25. 变身后体力上限处理
26. 不同版本同名武将
```

如果以上机制无法统一表达：

```text
先修 Schema / IR
```

不要进入训练。

---

# 30. 禁止事项

禁止：

1. 把所有技能硬编码成武将专属 if/else。
2. 把武将名作为策略模型主要依据。
3. 把对手真实隐藏手牌泄漏给策略模型。
4. 把实际玩家动作默认当正确答案。
5. 用最终胜负给整局所有动作统一打标签。
6. 默认“能发动技能 = 应该发动”。
7. 让模型自己负责最基础合法性判断。
8. 用固定卡牌价值代替局面价值。
9. 遇到新技能时自行编造规则。
10. 为了跑通训练静默删除异常数据。
11. 只汇报训练 loss，不跑固定评测。
12. 每次换模型都更换测试题。
13. 把 Player ID 和 Seat ID 绑定死。
14. 把 PlayerEntity 和 CharacterInstance 当成同一个对象。
15. 忽略武将版本 / 平台 / patch。
16. 武将替换时默认只替换技能而不检查其他属性。
17. 让模型猜变身后哪些状态保留。

---

# 31. 最终验收标准

项目成功不看：

```text
模型会不会解释三国杀
```

也不看：

```text
模型记住多少武将
```

真正验收标准：

> 在没有依赖具体武将名字的情况下，给模型当前完整牌局状态、Skill IR、Belief State、合法动作和事件历史，模型能否稳定选择高质量动作。

进一步要求：

- 新武将加入不需要重新设计策略模型
- 技能文本改版主要修改规则 IR
- 同名武将不同版本可同时存在
- 武将变身可正确更新 CharacterInstance
- 隐藏信息不泄漏
- 不发动技能可以被正确选择
- 多步动作能通过浅层搜索处理
- 历史错题不回归
- 延迟满足实时决策要求

---

# 32. Trae 执行口令

请以本文件作为当前项目最高优先级设计约束。

执行顺序固定为：

```text
先建模
↓
再验证数据
↓
再验证复杂规则
↓
再建立固定评测
↓
再做 Baseline
↓
再训练 Policy
↓
再训练 Value / Belief
↓
最后接入搜索与实时系统
```

如果现有代码、旧文档、日志格式与本文件冲突：

```text
1. 不自动覆盖
2. 列出冲突
3. 判断影响
4. 给出迁移方案
5. 再执行
```

最终目标不是：

```text
尽快跑出一个模型
```

而是：

> 建立一个能够持续加入新武将、新技能、新卡牌、新机制、新版本，而不需要整体推翻重训的三国杀 2v2 专用策略模型系统。
