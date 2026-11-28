> 当前配置（2026-10-08）：WorldModelAgent 仅使用 fast 不思考模式；high/low 为历史实验记录。观察显式提供 identity、seat_layout、turn_order。详见《不思考与败移验收》。

# 统一世界的AI操作接口

本阶段为26个标包运行角色、41个技能及当前黄金牌库规则建立操作入口，不扩展其他325将，不训练Policy/Value，不调用模型API。旧decision_engine的LLM玩家尚未迁移到该入口。

```python
obs = world.observe('P1')
actions = world.legal_actions('P1')
if actions:
    action = agent.choose(obs, actions)
    result = world.step(action)
```

choose只接收两份可序列化数据，不接收GameWorld对象或snapshot。snapshot、commands、原始events是开发者的Ground Truth，不能直接送给玩家模型。

## Observable State

observe返回独立副本：自己手牌、按模式允许可见的队友手牌；敌方手牌数量；公共装备/判定牌、体力/上限/护甲、横置/翻面/酒状态；当前座次、队伍、四个角色纯运行模型、技能禁用/获得记录；公开数字标记、使用计数、公开数值修正；阶段/回合、响应窗口、濒死者、公开历史和当前事件。

队友手牌可见采用当前用户确认模式配置；不是所有模式的默认规则。敌方隐藏手牌、牌堆顺序、RNG/seed、响应窗口的valid_responses、原始事件payload/original、任意复合技能私有状态和未声明可见性的特殊区都不输出。明确公开的用牌/打出/弃牌/展示/判定记录保留相应牌信息；已经公开过的牌不再视为历史秘密。

公开历史采用字段白名单。遗计私有看牌仅进入技能持有者的观察；其他玩家不能看到牌ID或属性。拆顺、反馈、寒冰剑等选择敌方暗手牌只提供`hidden_hand: {owner, index}`，由服务端解析，Action里不附牌名、花色、点数或实体ID。

## Legal Action Generator

返回JSON友好的动作列表，每条包含actor、type、operation、parameters、revision、action_id。玩家提交列表中的完整对象即可。阶段不属于自己、尚未轮到自己的决策窗口、角色已死或对局结束时，通常没有动作；死亡者回合中的必要结算由存活控制者继续推进。

| 动作 | 执行范围 |
|---|---|
| USE_CARD | 当前可使用的实体牌；目标顺序/组合、铁索重铸、方天多目标、羽扇转火杀 |
| USE_SKILL_CARD / USE_WEAPON_CARD | 已声明转换技能与丈八：主动、响应、救援场景 |
| ACTIVATE_SKILL | 主动技能、全部当前成本牌集合及合法目标 |
| CHOOSE / PASS | 可选技能发动/拒绝、选花色、改判、分配牌、重复判定、装备选择、仁德虚拟基本牌奖励 |
| RESPOND / USE_EQUIPMENT | 响应牌、无懈反制、八卦判定 |
| SELECT_CARD / REVEAL_CARD / PAY_COST | 拆顺/五谷选牌、火攻展示和同花色成本 |
| FOLLOWUP_SLASH | 青龙类已有原目标追加杀权限 |
| RESCUE / PASS | 桃、自己酒、急救转化及明确放弃救援 |
| DISCARD | 弃牌阶段精确超额张数的全部候选集合 |
| END_PLAY_PHASE | 主动结束自己的出牌阶段 |
| START_MATCH / START_TURN / ADVANCE_PHASE / END_TURN / CONTINUE | 标准阶段推进及伤害/技能结算续接 |

使用引擎自身规则在隔离副本中校验候选；不会消耗正式RNG、移动正式牌或添加正式事件。成本牌集合规范化为集合组合；目标有顺序意义时枚举有序目标组合。群体锦囊采用空targets的规范表示，实际受影响目标仍由世界统一计算。不枚举效果相同的重复参数写法。

这里的“完整”范围是已编译角色与当前已实现规则的玩家操作，不是任意底层command参数。draw/damage/recover/change_character/pindian等世界Primitive不能由玩家自由调用；裸拼点没有标包技能授权入口。觉醒、额外回合调度及未编译角色的动作不因此实现。

当前生成器是以正确性为先的参考实现，成本集合穷举且用隔离副本校验。大手牌状态成本组合会快速增长；尚未进行训练吞吐量优化或大规模性能验收，不静默截断合法动作。

## step、响应到达与事务决策窗口

step只接受当前玩家动作列表中的完整对象。越权、改造参数、过期revision或未知动作会拒绝并保留原状态。无懈/救援按实际step到达先后处理，其他玩家的旧动作需在状态变化后重新枚举，不预设固定询问顺序。

已有内核在缺少可选技能答案时抛SkillChoiceRequired并回滚该命令。本接口保留这种事务机制：记录原命令和已选答案，保存确定性执行到精确节点的观察帧，向真正的决策者开放CHOOSE/PASS。补答案后从同一RNG状态重试；可能遇到下一个决策窗口，也可能完成提交。不同同名武将实例按skill_owner区分。

等待期间observe返回中途观察帧，而旧调试字段world.players仍可能处于事务开始前；玩家必须使用observe。中途观察帧仅作为该事务的决策状态，并不代表命令已全部提交。最终事件仍逐节点真实执行；不是补写时间点字符串。agent_action和所有选择进入统一命令日志，未完成决策窗口与完成对局都可回放验证。

仁德第2张给牌后会实际开放虚拟基本牌选择。选项经过同一世界校验：满血桃、超出杀/酒上限、非法目标不出现；选择PASS明确放弃本次奖励。第3/4张不重新开放。

## 虚拟牌属性政策

每个转换技能的运行IR声明attribute_policy，虚拟牌携带suit_policy、rank_policy、color_policy，由统一virtual_policy解析器计算，不由武将各写属性流程。

当前所有已审核转换保持既有规则：suit_policy=NONE；rank_policy=UNRESOLVED；color_policy=MATERIAL_COLOR_AGREEMENT。同黑为黑、同红为红、红黑混合无色；采用技能作用上下文下的有效材料颜色。颜色和花色是独立属性，黑色无花色是合法表示。

解析器支持明确声明的INHERIT_SINGLE，但现有转换没有擅自改成继承花色或点数。单张继承用于有具体规则依据的后续扩展；多张材料声明单张继承会被拒绝。UNRESOLVED表示未裁定，不表示点数0；未来涉及虚拟牌点数的技能仍需先核对规则。实体牌的印刷/有效点数、判定与拼点不受这项未决事项影响。

## 本地验收与示例

接口测试覆盖所有枚举动作可执行、非法/过期动作拒绝、隐藏手牌换序及换牌的不干扰性、队友可见性、私有遗计、仁德合法奖励、同将改判实例隔离、火攻、无懈链、装备暗选、转换属性及26将初始动作面。

```powershell
python -m unittest discover -s tests -p test_agent_api.py
python scripts/simulate_agent_match.py
```

AI接口闭环对局仅使用上述三方法推进：随机种子17，34回合、580步，队伍1（赵云＋孙权）胜，最终回放一致。外置示例选择器是固定规则，不是训练模型。日志为模拟日志/AI接口闭环对局.json；它不代替全部阵容或全部规则分支验收。

本次接口专项22项、全量507项测试通过；验收记录见AI接口验收.json，原始测试输出见模拟日志/AI接口全量测试.txt。
