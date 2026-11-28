# RULES-001 正式开发
状态RUNNING；运行代码写入槽2，最多与vision并行。先读CONTROL-001与共同合同。
写入世界模型/rule_capabilities.py及必要本角色新模块；测试/test_rule_capabilities*.py、test_skill_phase_contracts*.py；本角色报告与对局记录/协作开发/rules。
本轮不改core.py/standard_runtime.py/现有执行语义，不批量重生成或安装角色，不改共同合同/任务/注册表。
实现可查询的真实可执行技能与标准时机覆盖矩阵，按运行索引、真实program与编译输出核对，分别标来源/声明/执行代码/测试证据，注册词表不算执行证据。记录费用顺序、跨阶段计次作用域、挂起恢复、到期/死亡/跳阶段/技能失效保留语义及未核验项。
给planner提供结构化query/report，含技能IR/card_needs与缺失机制，不转自由文字规则，不把条件装备当必备。不修改44名NOT_INSTALLED状态。
运行明确offline_test文件；避开compile_all会写回原资产的测试，必要时临时副本核验。交付reports/rules.md为READY_FOR_REVIEW，列接口、文件、测试与限制。完成即释放槽待总控后续，不自行扩大范围。
