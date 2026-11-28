# 世界模型算法模拟器

桌面 `三国杀对局模拟器.lnk` 继续启动 `D:\sgs\simulator\sim_gui.py`。

1. 选择 P1–P4 的可执行角色，以及每人的出牌算法。
2. 点击“模拟整局”。世界模型枚举合法动作，算法从中选择，世界模型结算卡牌和技能，自动持续到终局（旧有4000步停滞保护仍保留，未结束会明确报告）。
3. 点击左侧任意记录，右侧显示其关联状态：四人的具体手牌（牌名、花色、点数、实体ID）、装备、判定、特殊区、体力、护甲、正反面、横置、酒、技能、禁用技能和标记，以及完整世界状态。
4. 动作记录可切换“动作前 / 动作后”。同一次动作内的伤害、体力、移动等事件记录关联该次动作结算后的状态，**不是每个嵌套事件的中间时刻**。界面明确说明这个粒度。
5. 模拟结束或手动停止后，自动在 `D:\sgs\模拟日志` 保存 Markdown、完整状态JSON及可点击的独立HTML回放；点击“打开完整回放”即可查看。全知观战回放会展示四人的手牌，未把这些快照回灌到算法观察接口。

## 导入

- “导入算法…”选择本地 `.py`，无需手动复制。模块提供 `NAME`（可选）、`build()`；返回对象提供 `name` 和 `choose(world, player, actions)`，返回 `(action, report)`。参考 `policies/my_algorithm_template.py`。只能选择世界模型提供的合法动作；非法选择会明确降级并统计。
- “导入角色…”选择 `character-template/1.0` 来源JSON或 `runtime-character/1.0` 运行IR。来源由现有 Runtime Compiler 编译，材料依赖推导为 `card_needs`，运行IR也重新推导材料依赖，并经世界模型实际安装验证。
- 导入件存于 `simulator/characters`，每次模拟创建独立运行索引，不覆盖 `模型/` 原始角色和索引。普通版、谋版等按完整 template_id 区分。
- 只支持世界模型已经实现的可执行技能/机制；纯文字、缺失体力或尚未实现的技能会显示具体错误，不会凭技能名称杜撰规则。
- 选择内置算法和模板算法运行完全本地，不需要 API。旧有LLM插件在此离线模拟通道不能联网，会失败/降级；它不是默认算法。

## 验证

`python -X utf8 scripts/offline_test.py tests/test_simulator_replay.py tests/test_runtime_compiler.py -q`

`python -X utf8 simulator/sim_gui.py --headless --a play_policy --b play_policy --seed 17 --output 模拟日志/一局.md`

2026-10-18 整局验收：786步、40回合、队伍B获胜，2240条记录、787帧；所有记录引用均有效。浏览器实际点击张飞响应闪，确认孙权仍是回合所属者、张飞手牌前4后3、闪离开手牌，四人具体牌面均可见。桌面程序启动无报错；Windows截图接口两次超时（`FrameArrived timed out` / `window capture timed out`），未据此声称桌面控件已逐个人工点验。
