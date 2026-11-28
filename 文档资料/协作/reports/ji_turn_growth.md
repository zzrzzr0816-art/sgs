# 极曹植、极孙策执行接入

直接读取当前 `武将原始信息/极/才/极曹植.txt`、`武将原始信息/极/武/极孙策.txt` 并对照补充规则 IR。没有删去濒死自救、任意失血、回合末惩罚、平江败/无效分支。

仅修改 `世界模型/ji_turn_growth.py`、`测试/test_ji_turn_growth_runtime.py`、本报告。共享 Runtime/Compiler/注册/安装与最终两局由总控负责。

|模板|程序键|能力|
|---|---|---|
|极/才/极曹植|ji.caozhi.caiyi|因使用而失去最后一个手牌类别才触发；不是弃置或打出；每回合一次；先公开前X再选颜色获得，余牌弃置；本局计发动数量，含本次额外+1并封顶+3|
|同上|ji.caozhi.aoxiang|普通出牌阶段视为酒，亦可自己濒死自救酒；共享每TURN一次；均随机从牌堆获得手中缺少类别的一牌；当前TURN结束翻背面或禁才溢至本轮结束，已背面者不能靠翻正面支付|
|极/武/极孙策|ji.sunce.taoni|出牌阶段开始可选择任意正整数失血；候选1..HP不构成合法性上限；先处理濒死救援再摸等量牌；选择至多X其他角色各加讨逆标记，手限SET最大体力至本TURN结束|
|同上|ji.sunce.dingye|FINISH按当前TURN实际受过伤害的其他角色去重回复；不将直接失血/零伤害计入|
|同上|ji.sunce.pingjiang|每TURN一次，耗目标讨逆标记视为决斗；真实决斗赢后本TURN本人使用的决斗响应杀+1、伤害+1；输则失效至TURN结束；无懈/取消未产生胜负不伪造胜败|

平江伤害收益绑定 `card_use.source`，不要求 `damage.source` 是本人。本人使用的强化决斗若反而打输，自己同样承受提升后的伤害，避免把负面影响改成单向正面收益。已经生效的TURN伤害增益通过持久listener保留，不因随后来源临时禁技丢掉，而回合号变化自动结束。

## 共享集成与修正

- `enabled_when` 供标准Runtime查ROUND/TURN失效状态；`public_states` 显示累计发动、禁用轮/回合。
- `granted_use` 声明酒和DYING_RESPONSE；本模块导出 `rescue_options` 与 `activate_rescue`，由统一 `rescue_skill` 命令/候选接入；零材料虚拟酒保持普通酒自救结算，不伪装物理牌。
- 讨逆将选数、失血、摸牌、分配标记、手限设值拆为独立effects，失血至负数时不能提前摸牌/加标记。
- 才溢分揭示、选色获得、清剩余3步；`continue_after_owner_death` 确保获得牌时被反伤打死仍清PROCESSING。
- 总控为真实决斗结算补 `duel_winner/duel_loser`，不以是否造成伤害反推胜败；为响应窗口改用 `_numeric_rule('duel_response_count',1,player)`，同时包含角色查询和TURN modifier，避免加了buff窗口仍只要1杀。
- card_needs 从growth_reveal/granted_use/marked_duel派生，advisory，不增加合法性限制、不命令递牌。

## 实测

`python -X utf8 -m pytest 测试/test_ji_turn_growth_runtime.py -q` → **10 passed in 2.36s**。

覆盖：

1. 才溢公开3牌后选色、TURN额度、清PROCESSING、replay digest一致。
2. 弃置最后类别不触发；真实决斗打出最后杀不触发；未用光同类也不触发。
3. 连续4TURN实际揭示数量3/4/5/5，累计4次而额外数封顶3。
4. 遨想随机缺类别牌与跨TURN同轮禁才溢，下一轮恢复。
5. 回合末翻背面；已背面时惩罚域只有禁技能，不翻正面骗支付。
6. 真实濒死自救、共享TURN额度、仍欠本TURN末惩罚。
7. 当前2HP显式选择失3HP→-1，两个真实桃救到1后才摸3、分2标记、手限最大HP。
8. 鼎业同一其他角色两次伤害只算1，直接失血/0伤害不算。
9. 平江胜后下一张决斗真实窗口要2杀；对方打足2杀、本人打输遭2伤的反噬路径。
10. 平江实际败失效并下TURN恢复；被无懈不假造败/胜和增益。

正式换阵容两局及算法问题迭代尚由总控执行，不将本次单测冒称已完成正式对局验收。
