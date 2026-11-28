# RULES-002 精确技能ID到已评审程序绑定（代码槽2）
用户要求所有对话继续；PLAN-002已交付释放槽2，STATE-003在槽1。此任务只解决已确认G01版本冲突阻碍，不假定Q01–Q05已解决、不安装谋周瑜、不新增技能执行效果。
写权：世界模型/runtime_compiler.py、standard_runtime.py、新program_registry.py及必要新精确绑定JSON、rule_capabilities.py（仅纳入新增registry代码/数据到规则版本摘要）；测试/test_program_registry.py及本角色报告/证据。禁止改core/agent_api、角色源/运行武将建模/索引、共同合同或他人模块。
将已评审程序的编译/安装验证从仅按skill.name取PROGRAMS，改为精确skill_id+精确技能名+来源绑定+程序哈希的显式注册解析。现有全部已安装技能的绑定须从当前已核验source/bindings生成，保留普通周瑜身份，不按前缀猜系列；未知ID或同名错误ID/程序必须fail closed。注册表是执行能力绑定，不是合法动作或角色专用状态注入世界通则。
保留PROGRAMS作为既有IR定义库可读，禁止按名字为新skill_id兜底。处理循环导入；任何authoring/review=False例外须明确隔离于严格运行路径并写测试，不因测试便利弱化strict。新增注册表/数据必须进入RuleCapabilities.ruleset_version，变动使旧capability缓存失效。
不改变43技能行为或生成角色输出。tests覆盖普通/谋同名拒绝、未知id、改名/源hash/IR篡改拒绝、现有完整27/43全部编译输出与原runtime完全相同、安装/observe/legal_actions/step/replay与card_needs无回归。compile_all测试只在临时副本，禁止批量写回原模型。
先保存before源/运行索引及runtime哈希清单，完成验证未变。offline_test明确测试集合，至少runtime compiler的安全子集、timing、card_needs、rule_capabilities、标准技能相关回归；报告所有失败，不大范围调模型。source Q01–Q05仍列未定，不借此声称谋周瑜可执行。
交付READY_FOR_REVIEW，列API/精确binding字段、兼容边界、验证与未覆盖，释放槽。
