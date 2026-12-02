# 引擎稳定性契约与武将接入 SOP

更新时间：2026-12-02

## 目标

任何武将（含未来新将）接入后：

1. **不崩溃**：技能选择无解、冷门时机、回放不一致等集成缺陷，只允许降级为“跳过该技能效果”，不能中断对局；
2. **可维护**：每个降级都会留下结构化诊断（技能、阶段、选择类型、原因、版本），CI 可以据此拒绝发布；
3. **可验收**：新武将必须通过“随机对局矩阵”验收后才能并入池。

## 三层保障

### 第 1 层：编译/登记层（静态）

- 武将 `.source.json` + 程序必须编译为 `EXECUTABLE`；技能数 = 程序数；
- 未审核程序、缺失原语/表达式在 `install_general.py` 阶段直接失败；
- 覆盖门禁：`mini_models` 要求 351/351 武将、701/701 技能可执行。

### 第 2 层：运行时安全兜底（`世界模型/agent_api.py`）

- 每个 agent 动作在 `trial = fork(world)` 上执行，成功才提交；异常时原世界不受影响。
- 异常分类：

| 异常 | 含义 | 运行时行为 | CI 行为 |
|---|---|---|---|
| `RuleError` | 非法动作/非法参数 | `legal_actions` 的候选探测会过滤掉 | 不出现 |
| `SkillChoiceRequired` | 正常交互：需要玩家选择 | 生成待选动作 | 正常 |
| `SkillChoiceAborted` | 技能询问**没有任何可执行答案** | **跳过该动作效果**，写 `SKILL_ABORT` 诊断，对局继续 | 报告为待修，最终要求为 0 |
| 其他异常（含 `UnsupportedRule`） | 引擎/集成缺陷 | **跳过该动作效果**，写 `ENGINE_DEFECT` 诊断，对局继续 | 出现即视为失败，禁止发布 |

- 跳过的动作会按“当前 revision + 操作 + 参数”记录，`legal_actions` 不再重复提供，避免同一动作死循环。
- 诊断保存在 `world.diagnostics`（每局），模糊测试报告输出为 `skips` / `counts.SKIPS` / `counts.ENGINE_DEFECTS` / `skip_summary`。

### 第 3 层：CI/验收层

- `测试/test_engine_never_crashes.py`：已知“选择无解”场景必须降级为 `SKILL_ABORT` 并跑完；随机样本不允许 `CRASH`/`ENGINE_DEFECT`；
- `测试/test_engine_fuzz_regressions.py`：历史 11 类跨技能缺陷的固定复现；
- `测试/test_local_match.py`：本地完整对局（标准四将 + 新四将）可结束且可重放；
- `脚本/引擎集成验收.py`：新武将接入闸门（见下）。

## 武将接入 SOP（新武将必须走完）

```powershell
# 1) 建模：写 武将建模/<将>.source.json（含技能原文/IR）与程序
# 2) 安装并编译
python -X utf8 脚本\install_general.py --tid <模板ID> --keys <program keys...>
# 3) 接入验收：随机对局矩阵（任意 1-4 名新将，其余随机补位）
python -X utf8 脚本\引擎集成验收.py --generals <模板ID> [<模板ID>...] --matches 6
#    要求：正常结束 6/6、引擎缺陷 0；退出码 0 才算通过
# 4) 回归：把该将加入 测试/test_engine_fuzz_regressions.py 或 test_new_models.py
# 5) 覆盖报表与 healthcheck
python -X utf8 脚本\资产\小程序建模覆盖.py
python -X utf8 脚本\healthcheck.py --frames 40
```

**验收不通过 = 不允许接入**（不得仅靠“运行时兜底”把缺陷藏起来）。

## 当前状态与待办（2026-12-02）

- 安全兜底上线后：新种子随机对局批次 **40/40 正常结束，0 崩溃、0 引擎缺陷、0 跳过**；
- 已知会触发 `SKILL_ABORT` 的武将（最终需清零）：张星彩、张翼、吕凯等（选择枚举/回放时机问题）；
- 历史 11 类跨技能缺陷已修复并纳入回归；
- 下一步：
  1. 把全池 351 将跑满批次，记录每个技能的触发覆盖（每个技能至少触发一次）；
  2. 逐个清零 `SKILL_ABORT`（把无解选择改成明确“放弃/跳过”语义，而不是依赖兜底）；
  3. 全池批次 `CRASH=0、ENGINE_DEFECTS=0、SKIPS=0` 后，才可宣称“任意武将接入不崩溃”。

## 维护规范

1. 机制里 `choose(...)` 前必须先过滤出**当前合法**的候选；不允许把“看起来可能行”的候选交给决策层。
2. 回放容错只允许处理“旧世界状态”（例如材料已不在手），合法但非法的参数仍必须抛 `RuleError` 供候选探测过滤。
3. 新增规则原语/表达式必须同时提供：程序、机制实现、至少一个行为回归、一个随机对局覆盖。
4. 不允许在机制内吞掉 `UnsupportedRule`：应让安全兜底记录 `ENGINE_DEFECT`，由 CI 暴露。
