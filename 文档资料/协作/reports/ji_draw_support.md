# 极何太后、极诸葛亮、极鲁肃执行接入

本分工仅修改 `世界模型/ji_draw_support.py`、`测试/test_ji_draw_support_runtime.py` 和本报告。共享内核、绑定、安装、Runtime Compiler、索引、策略与两局验收由总控负责。

## 原文与程序

直接读取 `武将原始信息/极/权/极何太后.txt`、`武将原始信息/极/智/极诸葛亮.txt`、`武将原始信息/极/智/极鲁肃.txt`。这三名六技能未发现缺原文，不以陈旧补充 IR 替代本次原文。

|模板|程序键|具体结算|
|---|---|---|
|极/权/极何太后|ji.he.fuyin|开局可选其他角色，公开持久覆胤标记；该角色每回合首摸牌阶段取消；本人正常摸牌数加2；从该次实际新摸牌中选2张交给存活标记者|
|同上|ji.he.qiangji|其他角色在自己回合外获得手牌后，可猜最多花色之一，平局任一最多者均正确；每回合接受发动至多2次；正确造成1伤害|
|极/智/极诸葛亮|ji.zhugeliang.sangu|跨回合累计真实 TARGET 指定事件，每第三张获得3谋略；私看牌堆顶至多3张，任意排列和分割至顶/底|
|同上|ji.zhugeliang.yanshi|出牌阶段初次可选顶/底摸1；仅在本阶段使用该实际 UID 时可弃置1手牌/装备，改从另一端摸1并记录新 UID；不将普通其他用牌冒充连锁|
|极/智/极鲁肃|ji.lusu.lvyuan|只检查角色当回合首次于本人摸牌阶段外获得手牌；本次接受技能每回合一次；若其手中无此前由本技能获得的具体 UID，可选杀/闪从牌堆获得；UID标签跨回合保留|
|同上|ji.lusu.hezong|两模式各限阶段一次；目标可用实体非转化杀（含属性杀）且无距离/次数/计次；或重铸其手中所有闪；确实失牌后由鲁肃可选令目标摸1|

所有角色数据与参数均在 PROGRAMS，不按模板名执行。导出 EXPRESSIONS、EFFECTS、active_options、choice_values、requirements；card_needs 为 advisory，不修改合法性、不自动命令递牌。

## 总控共享集成点

1. `ji_runtime_extensions` 显式收录本模块，并派发上述扩展接口。
2. 实体杀请求许可：`_active_skill_use_permission={owner, skill_id, uid, authorized_stage:'SKILL_REQUEST', ignore_distance:true, ignore_limit:true, count_exempt:true}`。必须保持实体卡、只允许该 UID/使用者，目标禁用规则仍生效。不能将实体杀改造成虚拟卡。
3. `support_reorder` 的请求有 `cards`，在 pending_options 中仅向 choice owner 添加 `private_view`。PRIVATE_VIEW 事件自身已有按 visible_to 过滤；请求答案不能送给其他角色。
4. 技能 active 的根序列会在 `SUPPORT_COMMAND_CARD` 后检查 pending_uses/resolution_stack，并将 `SUPPORT_OPTIONAL_LOSS_DRAW` 延迟至杀/濒死结算完成。target 自己决定是否用杀及其目标；鲁肃不读取敌人手牌替其决定。
5. **通用 DRAW 尚需逐牌挂起核对**：强忌在 AFTER_CARD_MOVE 可使摸牌者濒死；core.draw 在这一个 move 返回后不应直接再摸余下牌或进入 DRAW_END（覆胤交牌）。应保存剩余摸牌、完整 drawn UID 及后续 DRAW_END，救援/死亡后恢复，死者停止后续摸牌。演势扩展 draw 也遵循同一问题，若总控抽出通用 deck-edge draw helper，应复用该 helper。

推荐 OP_FLOWS（由总控加入共享 skill_branches）：

- SUPPORT_GIVE_NEW_DRAWN：DRAW_END → CHOICE_WINDOW_OPEN/CLOSE → AFTER_CARD_MOVE；TRANSACTION_RETRY_WITH_RECORDED_CHOICES；实际新摸 UID，不得旧手牌。
- SUPPORT_REORDER_TOP：PRIVATE_VIEW → CHOICE_WINDOW_OPEN/CLOSE；私有顶牌分割排列；TRANSACTION_RETRY_WITH_RECORDED_CHOICES。
- SUPPORT_DRAW_EDGE：BEFORE_DRAW → DRAW_MODIFY → AFTER_CARD_MOVE → DRAW_END；摸牌端点为 IR 请求状态；伤害/救援子结算结束后才能继续。
- SUPPORT_COMMAND_CARD：CHOICE_WINDOW_OPEN/CLOSE → CARD_USE_DECLARE → CARD_USE_END / CARD_RECAST → DRAW_END；AFTER_CHILD_RETURN_BEFORE_OPTIONAL_DRAW；实体卡授权不改变原卡属性。
- SUPPORT_GUESS_MAX_SUIT：CHOICE_WINDOW_OPEN/CLOSE → DAMAGE_CREATED → DYING_CHECK/RESOLVE；只公开猜测结果造成的伤害，不揭露对手手牌。
- SUPPORT_FIND_DEFENCE：CHOICE_WINDOW_OPEN/CLOSE → AFTER_CARD_MOVE；持久获得 UID 标签，隐藏牌堆不存在时不获取，不枚举剩余数量给 AI。

## 验证状态

三名安装后已运行 `python -X utf8 -m pytest 测试/test_ji_draw_support_runtime.py -q`，结果 **11 passed in 3.45s**。覆盖覆胤实际新摸历史交付/持久标记/首摸阶段/来源死亡后持久规则、强忌次数与最多花色、三顾三目标累计/私有视图、演势精确 UID/费用/交替端点、虑远首获牌与跨回合 UID、合纵全闪重铸与实体异己杀不计次。新补了强忌首张造成濒死时 draw3 的救援与死亡两个路径：救援前仅首张且无 DRAW_END；存活后余2张和恰好一次 DRAW_END；死亡不补余牌。He+LuSu 初始化同时获得牌触发按父 MATCH_START 顺序继承，初手4/4/4/5且 replay digest 相同。两局换阵容及算法观察由总控后续执行，本报告不宣称两局已通过。

初始化发牌是否作为“获得牌后”触发，不另造例外：本模块沿现有世界统一 CARD_MOVE 语义。实际对局初始发牌时可出现强忌/虑远选择，是否排除须由统一世界规则来源确认，不能为本角色单独隐去。

总控已确认的共享接口：覆胤跳过分支增加 `persistent_rule:true`，已落地标记不依赖来源后续生死/禁用；演势调用统一 `draw(player,count,reason='effect',edge='TOP'/'BOTTOM')`，不私建无挂起 DRAW 旁路。初始化强忌/虑远同事件 actor=None 的排序由总控统一处理，不在角色模块猜规则。
