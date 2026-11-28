# W00 项目基线快照

- 规范依据：《三国杀极速版 2v2 高强度纯算法决策引擎 · V2 完整算法开发与实施规范》V2.0 第十七部分 W00。
- 执行日期：2026-11-11。
- 执行范围：只读检查、记录接口、入口、测试命令、固定局面与基线对局结果。
- 未修改：`世界模型/`、牌库模型、DeckTracker、武将技能执行逻辑、`simulator/` 现有模拟器。
- 新增文件仅限本目录与本目录的采集脚本 `脚本/v2_capture_baseline.py`。

## 1. 验收对照

| W00 要求 | 结果 | 证据 |
|---|---|---|
| 原有模拟器可以正常运行 | 通过 | `python -X utf8 simulator/sim_gui.py --headless --a play_policy --b play_policy --seed 17` 正常终局：195 步 / 7 回合 / 队伍 B 获胜 |
| 保存至少 10 个固定局面 | 通过 | `W00_scenarios.json` 中 `S01`–`S10`，共 10 个 |
| 保存当前算法版本和对局结果 | 通过 | `W00_inventory.json` 文件哈希；`W00_scenarios.json` 每局 `winner_team / steps / turns / final_digest` |
| 不修改现有系统 | 通过 | 仅新增基线采集脚本与基线数据，未改写任何现有模块 |
| 接口无法确认时标记 BLOCKED_INTERFACE | 已执行 | 见第 9 节 |

## 2. 项目基线指纹

- Python：3.14.3（`pyproject.toml` 要求 `>=3.10`）。
- 当前目录不是 git 仓库，无法记录 commit；使用文件 SHA-256 作为版本指纹。
- 可执行武将：72 名。系列分布：极 27、标 26、神话 18、限定 1；志 0、谋 0。
- 基线策略：`决策引擎.play_policy.choose_action`（启发式，非搜索）。
- 模拟器默认算法：队伍 A `fast_focus`，队伍 B `play_policy`。

| 文件 | 字节 | SHA-256 |
|---|---:|---|
| `世界模型/core.py` | 114564 | `0759d276d679b96c4128a2ccf297a0ddceecbaee2c01c3a0a6dda58b245e9c22` |
| `世界模型/agent_api.py` | 38084 | `1a0a3eb0a7faa5f3564c45847f2bc391269610494a1624984737afec1a884e5a` |
| `世界模型/card_models.py` | 11285 | `9ec87b84da3c4a41723866b2f7ca4f11ab626d92645137881098042216eafd30` |
| `世界模型/runtime_compiler.py` | 12121 | `6f17cc9a69550676c391e1974b536035056e74be35e3f04a8d9aecaa8f2bbf4c` |
| `世界模型/card_needs.py` | 12053 | `4129b5cd3b31ab54b162450efc8482d831df23dc11a6d98e452f1615ec01bd23` |
| `simulator/sim_gui.py` | 35958 | `efc5d04119216ad2ced6075b0be50edb4748955afe3efd51c7e6cd1c8fa52188` |
| `simulator/replay.py` | 5432 | `ce2b45ead8dd3ff75b9586fb4eae05dadfb45b11bae2ad5f294d1962a073f539` |
| `决策引擎/play_policy.py` | 16461 | `acfcb1923894ae7932bcdeed6cd49c7d08ec538b2837e8bb46ba3feea278f616` |
| `决策引擎/maximum_gain_search.py` | 16160 | `4ab1873914e97b25c534059b83c5b11e89a88f79f0a503b3b9aa8e24f1d0ea69` |
| `决策引擎/realtime_search.py` | 2373 | `77a078002282c22aca87321a04edf1c961a323175ee7cdd9984c570a35e6209e` |
| `决策引擎/joint_search_policy.py` | 12064 | `b7c35c9ff795af785307b3c8c7c09f40b41f7702017b0e2bd98dbfef9da6579e` |
| `武将建模/运行角色索引.json` | 13205 | `167a2d0d6b7a1c19f1a67ed650b894d8d1fdf53eecce1362a748b55f78062294` |

## 3. 接口清单

### 3.1 World Model 公开接口

模块：`世界模型/__init__.py` 导出 `GameWorld, RuleError, UnsupportedRule, Zone, Card, ResponseWindow`。

| 接口 | 位置 | 作用 | V2 用途 |
|---|---|---|---|
| `GameWorld(templates: list[str], seed=0, model_root=None, strict=True, card_rules=True, authoring=False)` | `世界模型/core.py` | 构造四人对局世界 | Adapter 持有 world handle |
| `GameWorld.observe(player) -> dict` | `世界模型/core.py` | 生成该玩家观察 `observable/1.0` | 生成 `Observation` |
| `GameWorld.legal_actions(player) -> list[dict]` | `世界模型/core.py` | 返回合法动作描述 | 生成 `ActionSemantic` |
| `GameWorld.step(action) -> dict` | `世界模型/core.py` | 校验并执行动作 | `applyAction` |
| `GameWorld.digest() -> str` | `世界模型/core.py` | 世界摘要 | 回放一致性 |
| `GameWorld.replay() -> GameWorld` | `世界模型/core.py` | 按命令重放 | 复现验证 |
| `GameWorld.snapshot() -> dict` | `世界模型/core.py` | 全量内部状态 | 禁止策略读取 |
| `GameWorld.cards_in(owner, term)` | `世界模型/core.py` | 区域查牌 | Adapter 只读辅助 |
| `GameWorld.command(name, skill_choices=None, **args)` | `世界模型/core.py` | 显式规则命令 | 固定局面构造 |
| `世界模型.agent_api.observe(world, viewer)` | `世界模型/agent_api.py` | 观察投影 | Observation Adapter |
| `世界模型.agent_api.legal_actions(world, player)` | `世界模型/agent_api.py` | 候选枚举 + 合法性探测 | Action Adapter |
| `世界模型.agent_api.step(world, selected)` | `世界模型/agent_api.py` | 重新校验后执行 | Transition |
| `世界模型.agent_api.apply_action(world, selected)` | `世界模型/agent_api.py` | 应用已选动作 | Transition |
| `世界模型.simulation_copy.simulation_world(world)` | `世界模型/simulation_copy.py` | 安全探测副本 | `cloneWorld` |

### 3.2 Observation 契约

`schema_version = "observable/1.0"`，关键字段：

- `viewer`、`revision`、`identity`（`player_id/team_id/teammates/enemies`）、`seat_layout`。
- `players`：`player_id/team/hp/max_hp/armor/alive/chained/face_up/wine_bonus/hand_count/equipment/judge/skills/skill_states/marks/rules`。
- 手牌字段：`hand_visible(world, viewer, owner)` 为真时才出现 `players[pid].hand`；队友手牌由 `PROFILE['teammate_hand_visibility']=True` 决定可见。
- `turn`、`phase`、`match`、`response_windows`、`dying`、`public_history`、`current_event`。
- `draw_pile_count`、`discard_pile`、`usage_counters`、`skill_turn_marks`、`rule_modifiers`。
- `visibility = {'teammate_hand': True, 'enemy_hand': 'COUNT_ONLY_UNLESS_EXPLICITLY_REVEALED', 'special_zone': 'NOT_EXPOSED_WITHOUT_VISIBILITY_RULE'}`。

### 3.3 Action 契约

每个合法动作结构：

```json
{"actor": "P1", "type": "USE_CARD", "operation": "use_card", "parameters": {}, "revision": 9}
```

- `revision = len(world.commands)`，不是 `world.revision`（该属性不存在）。
- 主动出牌阶段存在 `END_PLAY_PHASE` 作为阶段结束动作。
- `step` 会重新调用 `legal_actions` 并逐项比较，伪造或过期动作抛 `RuleError`。

### 3.4 模拟器插件契约

`simulator/sim_gui.py` 与 `simulator/policies/my_algorithm_template.py`：

- 模块级 `NAME`（可选）。
- `build(**kwargs)` 返回策略对象。
- 策略对象提供 `name: str` 与 `choose(world, player, actions) -> (action, report)`。
- 只能返回世界模型给出的合法动作；非法选择会被明确降级并统计。

### 3.5 现有基线策略接口

| 策略 | 签名 | 说明 |
|---|---|---|
| `play_policy.choose_action(observation, actions) -> (action, packet)` | `决策引擎/play_policy.py` | 当前 W00 基线 |
| `MaximumGainSearch(samples=3, max_nodes=20000, ...).choose(world, actor)` | `决策引擎/maximum_gain_search.py` | 满宽搜索，预算不足抛 `SearchIncomplete` |
| `MaximumGainSearch.scenarios(world, actor)` | 同上 | 现有隐藏世界采样入口 |
| `RealtimeSearch(decision_ms=350).choose(world, actor)` | `决策引擎/realtime_search.py` | 实时搜索 |
| `JointSearchPolicy(decision_ms=600, samples=2).choose(world, actor, actions)` | `决策引擎/joint_search_policy.py` | 联合搜索原型 |

### 3.6 Skill IR 契约

运行角色文件顶层字段：`schema_version / template_id / general_id / execution_status / base_state / skills`。

技能字段：`skill_id / name / status / skill_class / activation_type / timing / optional / priority / executable_ir / event_branches / resolution_links / card_needs`。

- `executable_ir`：可执行效果、监听器、公共状态等。
- `event_branches`：事件分支。
- `resolution_links`：结算链。
- `card_needs`：由 Runtime Compiler 推导的材料依赖，只作决策辅助，不改变合法性。

### 3.7 回放与日志

- `simulator/replay.py` 导出 `schema_version = "sgs-simulator-replay/1.0"`，`perspective = "OMNISCIENT_SPECTATOR_NOT_POLICY_INPUT"`。
- `ReplayTrace.export(md_path)` 同时生成 `.json`（帧与记录）和 `.html`（可点击回放）。
- 全知回放明确不进入策略观察接口。

## 4. 入口清单

| 入口 | 命令 | 用途 |
|---|---|---|
| 模拟器 GUI | `python -X utf8 simulator/sim_gui.py` | 桌面整局模拟 |
| 模拟器无头 | `python -X utf8 simulator/sim_gui.py --headless --a play_policy --b play_policy --seed 17 --output 对局记录/x.md` | 自动整局 + 战报 + 回放 |
| 军师 JSON | `python -m 决策引擎` 或 `sgs-advisor` | 单条建议 |
| 算法入口 | `python -m 决策引擎.algorithm` 或 `sgs-algorithm` | 算法决策 |
| 闭环纯算法对局 | `python -X utf8 脚本/simulate_agent_match.py --policy maximum` | observe/legal_actions/step 闭环 |
| 基线固定局面采集 | `python -X utf8 脚本/v2_capture_baseline.py` | 生成本目录数据 |
| 回放查看 | 打开 `simulator/replay_view.html` 或导出的 `.html` | 逐帧查看 |

## 5. 测试命令与基线结果

标准命令：

```text
python -X utf8 脚本/offline_test.py tests -q
python -X utf8 脚本/offline_test.py 测试/test_世界模型.py 测试/test_agent_api.py 测试/test_simulator_replay.py -q
```

W00 实测（关键三文件）：

```text
61 passed, 71 subtests passed, 1 failed in 18.31s
OFFLINE_NETWORK_AUDIT {'network_attempts_blocked': 0, 'successful_network_connections': 0}
```

既有失败（未修复，W00 只记录）：

- 测试：`测试/test_agent_api.py::AgentApiTests::test_all_26_generals_have_executable_initial_action_surfaces`
- 子用例：`template='神话/林/贾诩'`
- 异常：`世界模型.core.RuleError: 完杀 requires a living target above one HP`
- 位置：`世界模型/myth_forest_mechanisms.py` 的 `wansha_lose_hp`。

该失败与 V2 新增代码无关，属于现有世界模型基线缺陷；修改它超出 W00 允许范围。

## 6. 十个固定局面

座次与队伍：P1/P4 为队伍 A，P2/P3 为队伍 B。固定局面统一取“P1 主动出牌阶段、存在 `END_PLAY_PHASE` 的第一个多动作决策点”。

| 局面 | P1 | P2 | P3 | P4 | 种子 | revision | 合法动作数 | 基线选择 |
|---|---|---|---|---:|---:|---:|---|
| S01 | 极关羽 | 极马超 | 极蔡文姬 | 极郭嘉 | 17 | 9 | 26 | `USE_CARD` |
| S02 | 极赵云 | 极陆逊 | 极鲁肃 | 极孙尚香 | 23 | 13 | 5 | `USE_CARD` |
| S03 | 极诸葛亮 | 极周瑜 | 极鲁肃 | 极郭嘉 | 31 | 12 | 24 | `USE_CARD` |
| S04 | 极张飞 | 极典韦 | 极吕布 | 极许褚 | 41 | 9 | 12 | `USE_CARD` |
| S05 | 极大乔 | 极貂蝉 | 极甄姬 | 极小乔 | 53 | 9 | 13 | `USE_CARD` |
| S06 | 极曹操 | 极董卓 | 极何太后 | 极袁绍 | 61 | 14 | 12 | `ACTIVATE_SKILL` |
| S07 | 极孙策 | 极祝融 | 极马超 | 极太史慈 | 71 | 12 | 11 | `USE_CARD` |
| S08 | 极关羽 | 极赵云 | 极马超 | 极张飞 | 83 | 9 | 31 | `USE_CARD` |
| S09 | 极周瑜 | 极诸葛亮 | 极郭嘉 | 极陆逊 | 97 | 10 | 19 | `USE_CARD` |
| S10 | 极蔡文姬 | 极大乔 | 极曹植 | 极甄姬 | 103 | 9 | 38 | `USE_CARD` |

每个局面保存：

- `seed`、`lineup`、`teams`、`turn`、`phase`、`actor`、`revision`。
- `state_digest`、`observation_hash`、完整 `observation`。
- `legal_action_count`、完整 `legal_actions`。
- `baseline_selected`（`action_id / type / parameters / policy`）。
- `position_replay_equal`。

## 7. 基线对局结果

基线策略双方均为 `play_policy`；步数上限 600，墙钟上限 60 秒（模拟器自身另有 4000 步停滞保护）。

| 局面 | 结果 | 胜方 | 步数 | 回合 | 停止原因 | 回放一致 | 耗时(s) |
|---|---|---|---:|---:|---|---|---:|
| S01 | 终局 | B | 195 | 7 | `TERMINAL` | 是 | 12.46 |
| S02 | 终局 | A | 196 | 4 | `TERMINAL` | 是 | 16.06 |
| S03 | 终局 | B | 197 | 7 | `TERMINAL` | 是 | 15.08 |
| S04 | 未终局 | — | 600 | 8 | `STEP_LIMIT` | 是 | 82.61 |
| S05 | 终局 | B | 280 | 8 | `TERMINAL` | 是 | 26.70 |
| S06 | 未终局 | — | 600 | 24 | `STEP_LIMIT` | 是 | 81.17 |
| S07 | 终局 | B | 169 | 5 | `TERMINAL` | 是 | 10.86 |
| S08 | 未终局 | — | 599 | 4 | `TIME_LIMIT` | 是 | 84.33 |
| S09 | 终局 | A | 343 | 15 | `TERMINAL` | 是 | 32.78 |
| S10 | 终局 | B | 405 | 15 | `TERMINAL` | 是 | 48.61 |

基线统计（10 局）：终局 7 局，其中队伍 A 2 局、队伍 B 5 局；未终局 3 局（S04、S06、S08）。

未终局是旧基线策略的真实表现，不是 W00 执行错误；三项均满足 `replay_equal=true`且 `legal_actions` 未出现非法动作。该现象说明旧启发式在武系互攻、权系回复阵容中会长时间拉锯，后续 W20 配对评估必须记录未终局率，不能只统计终局胜率。

## 8. 复现方式

```text
python -X utf8 脚本/v2_capture_baseline.py
```

脚本只调用 `GameWorld` 的 `observe / legal_actions / step / digest / replay`，以及 `决策引擎.play_policy.choose_action`；不读取敌方隐藏手牌进入策略，不修改世界模型。

固定局面数据：`baseline/W00_scenarios.json`。
版本与文件指纹：`baseline/W00_inventory.json`。

## 9. 已知阻塞与接口缺口

| 编号 | 类型 | 内容 | 证据 | 对 V2 的影响 |
|---|---|---|---|---|
| B01 | `BLOCKED_SKILL_IR` | 志系列 7 名、谋系列 25 名无运行 IR | `武将建模/运行角色索引.json` 仅 72 名可执行，系列分布无志/谋 | 不得为其生成策略；W10/W19 必须标记阻塞 |
| B02 | `BLOCKED_VISION_LIVE` | 实时视觉与小程序点击闭环不在本版范围 | 规范头部；仓库仅有离线视觉/采集工具 | W00–W20 不实现视觉在线闭环 |
| B03 | `BLOCKED_INTERFACE(APPLY_ACTION_SEED)` | `SimulatorAdapter.applyAction(world, action, seed)` 的 `seed` 无对应现有接口 | `GameWorld.__init__` 仅接受初始 `seed`；动作随机来自内部 `world.rng` | W05 必须明确：Adapter 忽略外部 seed、以世界内部 RNG 为唯一随机源，或增加隔离 Worker；不得擅自改写 世界模型 |
| B04 | `BLOCKED_INTERFACE(SPECIAL_ZONE)` | 特殊区公开可见性未定义 | `世界模型/agent_api.py` 返回 `special_zone: NOT_EXPOSED_WITHOUT_VISIBILITY_RULE`；`MaximumGainSearch.scenarios` 在特殊区有牌时抛 `public_search_special_zone_visibility_not_supported` | W07 粒子采样遇到特殊区牌时必须报 `BLOCKED_INTERFACE`，不得推测可见性 |
| B05 | `INTERFACE_RECORDED(TEAMMATE_HAND)` | 队友手牌在现有 2v2 规则中可见 | `GameWorld.PROFILE['teammate_hand_visibility']=True`，`hand_visible` 对同队返回真 | V2 Observation 应把“已观察到的队友手牌”视为合法信息；不得读取未观察牌。与规范 3.3 的措辞需在 W05 统一解释 |
| B06 | `BASELINE_DEFECT(REPLAY_DIGEST)` | 极孙策局面 S07 的中间态 `world.digest()` 与 `replay().digest()` 不同 | 实测差异键：`players/P1/character/skill_state/ji.孙策.skill_3`；live 为 `{}`，replay 缺失该空字典 | W03 的 Observation/Information Set 哈希必须基于观察投影，不能直接依赖 `world.digest()` 做等价判断 |
| B07 | `BASELINE_TEST_FAILURE` | `神话/林/贾诩` 完杀初始动作面测试失败 | `RuleError: 完杀 requires a living target above one HP` | W00 不修复；W19 覆盖前需确认是否影响 V2 合法性 |
| B08 | `INTERFACE_GAP(TERMINAL_RESULT)` | 无 `terminalResult(world, rootTeamId)` 方法 | `match_state['winner']` 为 `0`/`1`/`None`，`teams=[0,1,1,0]` | W05 映射：`0→队伍A`、`1→队伍B`、`None→未终局` |
| B09 | `INTERFACE_GAP(HASH)` | 无 `hashObservableState` | 现有 `digest()` 是世界摘要，不是观察哈希 | W03 新增 canonical JSON + SHA-256，输入仅 Observation |

非阻塞映射：

- `cloneWorld` → `世界模型.simulation_copy.simulation_world`。
- `currentActor` → `observation['turn']['actor']` 或 `world.turn_state['actor']`（Adapter 内部）。
- `currentPhase` → `observation['phase']['phase']`。
- 现有信念采样 → `MaximumGainSearch.scenarios` / `AggressiveResourceSearch.sample_worlds`，W07 再验证权重、ESS、重采样与守恒。

## 10. 验收与回滚

W00 验收结论：通过（10 个固定局面、基线对局结果、接口与入口清单、测试命令与既有失败均已记录）。

回滚方式：删除 `脚本/v2_capture_baseline.py` 与 `文档资料/2v2纯算法规范_20261111/baseline/` 即可；未触碰任何现有系统文件，无需回滚现有模块。

后续工单入口：W01 配置与版本系统。W01 开始前不得创建 `决策引擎/v2/` 之外的决策逻辑，不得改写 `世界模型`。
