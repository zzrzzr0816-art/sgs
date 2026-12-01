# 算法包结构说明

## 入口

| 场景 | 入口 |
|---|---|
| ltk / 影子对局 | `from 算法包 import suggest; suggest(client, seat)` |
| 世界模型插件 | `from 算法包 import build; policy = build(); policy.choose(world, player, actions)` |
| 只有观察快照 | `policy.decide(observation, actions)` |

## 模块职责（单向依赖）

```
config.py      全部数值参数（唯一来源，校准只改这里）
cards.py       卡牌建模 → CardProfile（类别/目标/响应/效果/延时/装备）
   ↑
triggers.py    技能 IR → 触发事件/收益（stage / when / effects）
dependence.py  技能 IR / card_needs → 对手依赖（靠什么牌、靠不靠出牌阶段、是否多目标）
archetypes.py  技能 IR → 标签 tags + 每类强度 quality
positions.py   座次价值（1 压制 / 2 反制 / 3 补刀 / 4 发育）
   ↑
ltk_policy.py  View（状态）→ 候选评分 → 选择（含与引擎 AI 的混合边界）
   ↑
agent.py       世界模型插件协议；skills.py 本局四将技能表；record.py 决策日志
```

`ltk_policy.View` 只读 `observe/legal_actions`，负责：

1. 座位/玩家 id 映射、队友与敌人划分；
2. 牌堆账本与 `P(有闪/桃/无懈)`；
3. 敌方触发索引（扣分）与队友触发索引（加分）；
4. 类型/质量、座次价值、出牌阶段价值；
5. 候选评分：按 `CardProfile` 分派（伤害/控制/回复/过牌/延时/装备/酒/群体/选牌），不按牌名写分支。

## 设计约束

- 合法性只来自 `legal_actions`，不构造动作；
- 不按武将名写规则，类型与触发都从 IR 推导；
- 参数集中在 `config.py`，`triggers/archetypes/positions` 内部不再散落权重；
- 混合边界：出牌阶段我们的期望 `≥ max(0.8, 引擎AI期望+0.4)` 才覆盖，其余窗口暂用引擎 AI；
- 未识别/未建模走 `INCOMPLETE`/`UNKNOWN`，不猜。

## 已知缺口

- IR 中大量自定义 effect op（`ZHAO_*`、`POJUN_*` 等），收益只能给通用先验；
- 主动技效果块尚未完全解析，`control` 类识别偏少；
- 响应/技能/弃牌窗口仍是引擎 AI 打底，等 A1/A2 完成后再替换。
