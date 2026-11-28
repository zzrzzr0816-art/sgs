# ltk 2v2 离线裁判 vs 本项目世界模型：固定局面对拍报告

- 生成时间：2026-11-27T23:41:55
- ltk 服务启动：295 ms
- 局面数：10；无差异局面：8
- 差异分类计数：{"legal_targets": 3}

## 每个局面

| 局面 | 差异数 | 差异分类 | ltk 可用牌 | 我方可用牌 | End |
| --- | --- | --- | --- | --- | --- |
| W00 | 0 | — | 杀, 过河拆桥 | 杀, 过河拆桥 | True / True |
| W01 | 0 | — | 决斗, 杀 | 决斗, 杀 | True / True |
| W02 | 0 | — | 杀, 顺手牵羊 | 杀, 顺手牵羊 | True / True |
| W03 | 0 | — | 杀, 过河拆桥 | 杀, 过河拆桥 | True / True |
| W04 | 2 | legal_targets | 杀, 酒 | 杀, 酒 | True / True |
| W05 | 0 | — | 杀, 铁索连环 | 杀, 铁索连环 | True / True |
| W06 | 0 | — | 乐不思蜀, 杀 | 乐不思蜀, 杀 | True / True |
| W07 | 0 | — | 决斗, 杀 | 决斗, 杀 | True / True |
| W08 | 1 | legal_targets | 杀, 酒 | 杀, 酒 | True / True |
| W09 | 0 | — | 杀, 过河拆桥 | 杀, 过河拆桥 | True / True |

## 差异明细（rule_conflict 分类）

### W04（2 项）
- `legal_targets`：{"category": "legal_targets", "card": "杀", "only_ours": [3], "only_ltk": []}
- `legal_targets`：{"category": "legal_targets", "card": "酒", "only_ours": [1], "only_ltk": []}

### W08（1 项）
- `legal_targets`：{"category": "legal_targets", "card": "酒", "only_ours": [1], "only_ltk": []}

## 已知差异归因（本版 W00 对拍）

本轮 10 局面共 3 条差异，均集中在 `legal_targets`，已定位到两侧语义/建模差异（不是崩溃或注入错误）：

1. **【酒】的目标集合（W04、W08）**：我方 `GameWorld.legal_actions` 把【酒】的目标列为自己（seat 1）；ltk 的 PlayCard 场景把【酒】视为自动以自己为目标、不出现在“可选目标”列表里（其 targetFilter 对自身返回 false）。两边都允许使用【酒】，只是“是否把 self 列进 targets”的表征不同。
2. **W04【杀】多出 seat 3**：我方世界模型给 标/虎/关羽 建模了 `青龙`（虚拟青龙偃月刀，`standard_runtime.py` 中 `attack_range=3, if_no_weapon`），把攻击范围算成 3，因此距离 2 的 seat 3 也算合法目标；ltk 侧该关羽没有装备武器、【杀】攻击范围 1，距离 2 的 seat 3 不可选。属**世界模型侧规则建模差异**，需按 rule_conflict 流程裁定（FreeKill 行为与“无武器关羽范围 1”的官方规则一致）。

另外，早期版本 W03/W06 的 `hand_mismatch/state_import`（seat 4）已定位为小乔【红颜】锁定视为滤镜：`Fk:getCardById` 默认返回过滤视图（♠视为♥），旧 `export_state` 拿它当真实手牌导致误报。现已改为 `export_state` 导出**真实牌面**（`getCardById(id, true)`），注入本身无差异，相关误报已消除。

## 说明与限制

- ltk 侧合法动作来自其 RequestHandler 的 UI 模拟场景（可用牌/技能/目标/按钮），我方来自 `GameWorld.legal_actions`；两边语义不完全同构，技能名未做跨模型映射（只比数量/集合存在性）。
- 本 oracle v0 只做**开局 P1 出牌阶段**的状态注入：起手牌通过 `room:tableRandomPick` 发牌钩子注入，武将/体力在决策边界打补丁；中局的装备/判定区/牌堆剩余/当前阶段注入尚未实现（见 `ltk引擎/README.md` 限制与 file:line）。
- 差异不等于 FreeKill 正确或我方错误；需按项目证据优先级与 rule_conflict 流程人工裁定。
