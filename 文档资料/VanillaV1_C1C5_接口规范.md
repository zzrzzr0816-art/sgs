# Vanilla V1：C1 / C5 接口规范（实现前置）

本规范只定义接口与语义，不含评分权重。实现阶段严禁修改任何既有估值、门槛、
`tauAttack`、HTN 常量与 World Model 规则；决策层最终仍返回原动作（Shadow Mode）。

---

## 0. 共享基础

```
BeliefState ──► BranchGenerator ──► PlanGenerator ──► 现有决策层（只读候选）
   隐藏信息        联合分支生成        战术组合          记录 / 验证 / 不改变动作
```

三条硬约束：

1. **不在 C1/C5 内各自算概率**。可用性一律来自同一组粒子世界，保证
   「牌的总量守恒」与「多目标响应互斥」由同一份抽样决定。
2. **不把结果压成标量**。分支保留 `resource_available / damage / state_delta`，
   收益判断交给统一评价层。
3. **队友伤害不折算成固定扣分**，作为 `ally_damage` 字段交出去。

---

## 1. BeliefState

```python
@dataclass(frozen=True)
class BeliefState:
    actor: str
    particles: tuple[Particle, ...]      # 每个粒子：座位 -> 手牌组成（牌名计数）
    known: dict[str, tuple[str, ...]]    # 已知区域：自己手牌、公共装备、判定区
    pool_counts: dict[str, int]          # 未知牌池的牌名计数（守恒用）
    hand_sizes: dict[str, int]           # 各座位手牌数（公开）
    response_history: dict[str, dict]    # {'P2': {'dodges': 0, 'slashes': 0}}

    def availability(self, seat: str, card: str) -> float:
        """粒子中该座位持有 `card` 的比例；0 或 1 时表示确定。"""

    def joint(self, requirements: dict[str, str]) -> list[tuple[float, dict[str, bool]]]:
        """多目标联合可用性：同一粒子同时判定，返回 (权重, {座位: 是否可用})。"""
```

不变量：

- `sum(粒子权重) == 1`；
- 每个粒子内 `Σ 座位手牌组成 + 未知牌库 == pool_counts`（守恒）；
- `availability` 只能读粒子，不读 world 的隐藏区。

---

## 2. 分支数据结构（顺序 1 的交付物）

```python
@dataclass(frozen=True)
class ResponseOption:
    seat: str
    required: str            # '闪' | '杀' | '无懈可击'
    available: bool          # 该粒子下是否持有
    will_respond: bool       # 是否选择使用（与 available 分离）
    consumed: tuple[str, ...]# 实际消耗的牌（通常 1 张）
    damage: int              # 该目标承受的伤害
    hp_before: int
    hp_after: int
    hand_after: int
    team_side: str           # 'ally' | 'enemy'（相对 root 队伍）

@dataclass(frozen=True)
class Branch:
    branch_id: str
    kind: str                # 'single_attack' | 'aoe_joint'
    weight: float            # 该分支的联合概率
    options: tuple[ResponseOption, ...]
    enemy_damage: int
    ally_damage: int
    enemy_resources_consumed: dict[str, int]   # {'闪': 1, '杀': 0}
    ally_resources_consumed: dict[str, int]
    state_delta: dict        # {'targets': {seat: {'hp': .., 'hand': ..}}}
    next_context: dict       # 供下一刀使用：目标剩余防御、可击杀标记
    resolve_error: str | None
```

`Branch` 必须可 JSON 序列化（用于固定局面断言与 Shadow Mode 回放）。

---

## 3. C1：单体攻击与响应消耗

```python
class ResponseBranchGenerator:
    def __init__(self, policy: ResponsePolicy | None = None): ...

    def branches(self, actor: str, action: dict, target: str,
                 belief: BeliefState) -> list[Branch]:
        """把一个攻击动作展开为「响应 / 不响应」两条分支（或多粒子联合分支）。"""
```

### 3.1 语义

| 步骤 | 处理 |
|---|---|
| 1 响应牌类型 | 由牌面规则决定：杀→闪、决斗→杀、火攻→展示、南蛮→杀、万箭→闪 |
| 2 是否持有 | `belief.availability(target, required)`；`0/1` 时直接确定，否则按粒子拆分 |
| 3 是否使用 | `ResponsePolicy.will_respond(...)`，默认「有则用」；可配置"保留闪"策略 |
| 4 结果构造 | 响应：`damage=0`、`consumed=(闪,)`、`hp_after=hp_before`；不响应：`damage=1`（含酒/武器修正由规则层给出）、`hp_after=hp−d` |
| 5 后续条件 | `next_context = {'target_defense': hand_after, 'killable': hp_after<=damage_next, 'branches': [...]}` |

### 3.2 关键约束

- 分支概率必须满足 `Σ weight == 1`；
- `available=False` 时不得生成 `will_respond=True` 的分支；
- 伤害数值由规则层提供（不在这里自算酒/武器），C1 只搬运；
- `next_context` 里只放"可用于后续生成的判定"，不放任何收益分值。

### 3.3 固定局面断言（C1）

| 编号 | 构造 | 断言 |
|---|---|---|
| C1-a | 目标 0 手牌 | 只有一条 `available=False` 分支，weight=1 |
| C1-b | 目标 3 手牌，粒子中 2/4 有闪 | 两条分支 weight≈0.5；`enemy_resources_consumed['闪']` 合计为 1 |
| C1-c | 连续两刀，第一刀走"响应"分支 | 第二刀的 `availability` 必须低于第一刀（同一粒子重算） |
| C1-d | 目标 1 血 0 手牌 | `next_context.killable == True` |

---

## 4. C5：群体锦囊与联合响应

```python
class AoeBranchGenerator:
    def branches(self, actor: str, card: str, targets: list[str],
                 belief: BeliefState) -> list[Branch]:
        """展开联合分支：同一粒子内同时判定所有目标，按可用性向量去重。"""
```

### 4.1 语义

1. 对每个粒子，求 `req = {seat: required_card}`，得到可用性向量；
2. 把相同的向量合并，`weight = 粒子占比`；
3. 每个向量生成一条 `Branch`，其中每个目标一个 `ResponseOption`；
4. 若策略允许"有牌但选择不出"，在同一向量内再拆子分支（`will_respond` 组合），
   默认策略为「有则用」，因此子分支仅 1 条；
5. `enemy_damage / ally_damage` 分别累计，**不合并**；
6. `state_delta` 按座位记录 `hp_after/hand_after`。

### 4.2 卡牌差异（不得混同）

| 牌 | 响应 | 主要战术作用 |
|---|---|---|
| 万箭齐发 | 闪 | 消耗闪，为后续杀创造窗口 |
| 南蛮入侵 | 杀 | 消耗杀，降低敌方反击 |
| 五谷丰登 / 无中生有 | 无响应 | 不属于 C5（走 T06） |
| 桃园结义 | 无响应 | 不属于 C5 |

### 4.3 固定局面断言（C5）

| 编号 | 构造 | 断言 |
|---|---|---|
| C5-a | 敌方 2 人各 1 闪、队友 0 手牌 | 联合分支只有一条"敌人响应"，`enemy_resources_consumed['闪']=2`、`enemy_damage=0`、`ally_damage=1` |
| C5-b | 敌方 2 人各 0 手牌、队友 1 闪 | 分支为"队友响应"、`ally_resources_consumed['闪']=1`、`enemy_damage=2` |
| C5-c | 粒子 1 敌人有闪、粒子 2 没有 | 两条联合分支 weight≈0.5，伤害分别为 1/2 |
| C5-d | 敌方 1 人 1 血、队友满血 | `next_context` 标记该敌人 `killable`，同时保留 `ally_damage=0` |

---

## 5. PlanGenerator（顺序 4–6 使用，先定签名）

```python
class PlanGenerator:
    def generate(self, actor: str, belief: BeliefState,
                 legal: list[dict]) -> list[Plan]: ...

@dataclass(frozen=True)
class Plan:
    plan_id: str
    steps: tuple[PlanStep, ...]      # PlanStep: action + 依赖的分支条件
    keeps: frozenset[str]            # 保留牌
    abort_when: tuple[str, ...]
    source: str                      # 'C2'|'C3'|'C4'|'C5'|'C6'
```

规则：`steps` 中的后续步骤只描述"条件依赖"，不预先固定具体牌；具体动作在
执行时用当时的合法动作解析。生成器只负责"有这条路线"，不做优劣排序。

---

## 6. Shadow Mode（顺序 8）

- `decide()` 内部运行 C1/C5/PlanGenerator，把结果写入 trace 的
  `tactics: {branches, plans}`；
- 返回值仍为原有 HTN/搜索/斩杀线的动作；
- 验收：与未接入时逐步比对 `(座位, 体力快照, 动作类型, 使用牌, 目标)`，
  差异必须为 0；同时断言 `plans` 非空的决策占比（覆盖率），用于后续评估。

---

## 7. 实现顺序与验收

| 顺序 | 交付 | 验收 |
|---|---|---|
| 1 | 数据结构 + JSON 序列化 | 字段完整、可回放 |
| 2 | C1 | C1-a..d 全过 |
| 3 | C5 | C5-a..d 全过 |
| 4 | C2 酒杀排序 | 连弩局面下酒在最后 |
| 5 | C3/C4 拆装备 | 拆防具/武器路线正确 |
| 6 | C6 击杀路线 | 多步组合合法 |
| 7 | V1–V8 | 全过 |
| 8 | Shadow Mode | 动作序列零差异 |

本轮禁止修改：评分权重、`tauAttack`、HTN 常量、ISMCTS 预算与门槛、World Model、
既有武将模型。

---

## 8. 实现补充（开工时确认的三条约束）

1. **分支合并保留粒子身份**：`Branch.particles = ((粒子 id, 全局权重), ...)`；
   合并只按可观察结果，不生成"平均世界"。第二刀通过 `apply_branch()` 取子集
   粒子重新判定，条件分布不丢失。
2. **`ResponsePolicy` 可替换**：默认 `USE_IF_AVAILABLE`；已提供
   `AlwaysTakeDamage`（测试用）。后续"按威胁决定""留闪防酒杀"作为子类接入，
   不需要改分支数据结构。
3. **`killable` 与 `dead` 分离**：
   - `dead`：本分支结算后体力 ≤ 0；
   - `killable`：目标仍存活，且**当前合法动作集合中存在伤害 ≥ 剩余体力**的
     攻击动作（已含距离、防具减免、伤害防止），由 `lethal_route_exists()` 判定；
   - 不允许用"1 血 0 手牌"直接推断可击杀。

