# CharacterModel / PhaseSystem / SkillCondition / GameWorld 接口契约

版本：2026-11-13。适用于 `武将建模/**` 档案与 `世界模型` 运行时。本文是接口定义，不是实现说明。

## 1. 架构原则

1. **角色模型是完整行为模型**：不只是技能字典，还包含阶段结构（`phase_profile`）、阶段修改（技能跳过）、技能条件与效果。
2. **GameWorld 是唯一结算权威**：角色模型声明规则，世界执行规则，算法只读结果，不自行模拟另一套游戏规则。
3. **新武将优先只新增模型包**：机制能由现有规则原语表达时不改决策引擎；出现全新机制时扩展共享模拟器，而不是给单个武将开分支。

## 2. 职责边界

| 对象 | 位置 | 负责 | 禁止 |
| --- | --- | --- | --- |
| CharacterModel | `武将建模/<系列>/<包>/<武将>.json` + 编译出的 `<武将>.json` | 身份、基础属性、`phase_profile`、技能 IR、技能条件/效果 | 不实现摸牌/判定/弃牌；不写死打法分数；不直接改世界状态 |
| PhaseSystem | `世界模型/phase_system.py` | 校验并规范化 `phase_profile`；定义六种状态与记录结构 | 不调度阶段、不改世界 |
| SkillCondition | `executable_ir` 的 `when` / `condition` / `queries` / `listeners[].when` | 用表达式引用 World / Event / Query，可查阶段存在性与状态 | 不推导“本回合被跳过”等结算结果 |
| GameWorld | `世界模型/core.py` | 生成阶段实例、执行阶段通用工作、写入状态/原因/来源/事件 ID、延时锦囊判定与跳过 | 不写角色专属分支 |

调用方向固定为：CharacterModel → (compile) → runtime template → GameWorld 读取并执行 → 事件/状态 → SkillCondition 只读判定 → 算法读取。

## 3. `phase_profile` 数据契约

档案可选字段；缺省等价于六阶段全声明，因此只有“真的缺阶段”的武将才需要写。

```json
"phase_profile": {
  "schema_version": "phase-profile/1.0",
  "profile_id": "hidden_world.only_draw_play_discard",
  "phases": ["DRAW", "PLAY", "DISCARD"],
  "declared_by_skill": "myriad.庞德公.skill_2",
  "evidence": "武将原始信息/万象/巽/庞德公.txt 隐世：你只有摸牌，出牌和弃牌阶段"
}
```

规则：

- `phases` 必须是 `PREPARE/JUDGE/DRAW/PLAY/DISCARD/FINISH` 的**顺序保持子集**，不得重复，必须包含 `PLAY`。
- `declared_by_skill` 必须是本档案中真实存在的技能 ID；编译期校验。
- 只允许 `schema_version/profile_id/phases/declared_by_skill/evidence` 五个字段。
- 运行时模型仅在该字段被声明时写入；未声明角色的运行模型保持字节级不变（避免 351 份档案批量重编译）。
- 来源文本未明确的武将**不得**声明缺阶段，宁可标记待确认。

## 4. 阶段状态语义

| 状态 | 含义 | 写入者 |
| --- | --- | --- |
| `NOT_PRESENT` | 角色本身没有该阶段（档案未声明） | `start_turn` 初始化，整局不变 |
| `PENDING` | 本回合等待执行 | `start_turn` 初始化 |
| `ACTIVE` | 正在执行 | `start_phase` |
| `RESOLVED` | 正常完成 | `end_phase` |
| `SKIPPED` | 被跳过 | `start_phase`（提前跳过）、`skip_current_phase`、翻面 |
| `CANCELLED` | 被规则取消 / 回合提前结束 | `start_phase`（PHASE_START 被取消）、`end_turn` |

三种“没有执行”必须可区分：

| 情况 | 角色模型 | GameWorld 记录 |
| --- | --- | --- |
| 角色本身没有该阶段 | 不声明该阶段 | `NOT_PRESENT` + `declared_by` |
| 技能跳过某阶段 | 正常声明 + 技能提前 `skip_phase` | `SKIPPED` + `reason=SKILL` + `skill` |
| 延时锦囊跳过 | 无需修改 | `SKIPPED` + `reason=CARD_EFFECT` + `card` |

记录字段（全部 JSON 安全，随 `snapshot/digest/clone` 一起复制）：

`status`、`reason`、`skill`、`card`、`event_id`、`skip_event_id`、`declared_by`、`template_id`。

## 5. GameWorld 只读接口

| 接口 | 返回 |
| --- | --- |
| `phase_profile(player=None)` | 规范化后的档案（含 `phases`、`profile_id`、`declared_by_skill`） |
| `phase_plan(player=None)` | 本回合阶段顺序列表 |
| `next_phase()` | 最后一个已开始阶段之后的下一阶段；没有则 `None` |
| `phase_status(phase, player=None)` | 六状态之一；无记录时按计划推导 |
| `phase_present(phase)` | 该阶段是否属于当前角色 |

回合内状态：`turn_state['phases']`、`turn_state['phase_records']`、`turn_state['skip_reasons']`、`turn_state['phase_profile_id']`。
`phase_state['phase']` / `phase_state['number']` 语义不变；`_last_phase` 仍保存 canonical 索引，保持既有决策启发式（如“已过出牌阶段”）可用。

## 6. SkillCondition 如何引用阶段

- 表达式：`{'op':'PHASE_PRESENT','args':['JUDGE']}`、`{'op':'PHASE_STATUS','args':['PLAY']}`。
- 引用路径：`{'ref':'world.turn_state.phase_records.PLAY.status'}`、`{'ref':'world.turn_state.actor'}`。
- 触发时机必须使用标准 ID：`PHASE_START_<PHASE>`、`PHASE_END_<PHASE>`、`PHASE_ACTIVE_WINDOW`（仅 PLAY）、`PHASE_SKIP_REQUESTED`。
- 技能跳过必须走 `skip_phase(player, phase, skill=...)`（提前跳过）或 `skip_current_phase(player, skill=...)`（取消正在开始的阶段）；不得直接改 `phase_state`。

## 7. 新增武将的最小步骤

1. 在档案补 `phase_profile`（仅在原文明确缺阶段时）。
2. 技能 IR 写 `when/condition/effects`，使用受控算子。
3. `python 脚本/install_character.py --tid <系列>/<包>/<武将> --keys <技能程序键>`
4. `python -m 武将SDK validate --tid <系列>/<包>/<武将> --levels ABCDE`
5. 跑 `pytest 测试/test_phase_system.py` 与对应武将测试。

只有出现新机制（新的效果原语、新的目标合法性、新的阶段内动作）时才在 `世界模型/*_mechanisms.py` 增加实现，并在 `ji_runtime_extensions.MODULE_NAMES` 注册。

## 8. 搜索、克隆与回放约束

- `phase_records` 只包含字符串/None，可直接 `json.dumps`，`digest` 稳定。
- `simulation_world` 深拷贝 `turn_state`/`phase_state`，分支修改互不影响。
- `replay()` 通过重放 `commands` 重建相同记录；禁止在阶段记录里放对象引用或随机值。
- 事件 ID 单调递增且由 `_new` 生成，重放一致。

## 9. 当前已实现 / 未实现

已实现：六阶段缺省档案、角色缺阶段（庞德公 隐世）、技能提前跳过、延时锦囊跳过（乐不思蜀/兵粮寸断/闪电判定路径）、翻面跳过、阶段状态与来源记录、阶段查询表达式、延时锦囊目标免疫（`delayed_trick_target_prohibited`）。

未实现（需新机制时再扩展）：阶段顺序重排、额外阶段插入、阶段内合法动作的档案化声明、技能在 `PHASE_START` 被取消后的补偿窗口。这些机制目前没有真实武将需求，不得提前抽象。

## 10. 验证

```powershell
python -m pytest 测试/test_phase_system.py 测试/test_pangdegong_runtime.py -q
python -m 武将SDK validate --tid 万象/巽/庞德公 --levels ABCDE
```
