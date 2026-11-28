# RULES-002（G01）

状态：READY_FOR_REVIEW；已完成并释放代码槽2，等待总控审核。

改动：世界模型/program_registry.py、program_bindings.json、runtime_compiler.py、standard_runtime.py；rule_capabilities.py仅将注册表数据指纹纳入版本；新增测试/test_program_registry.py；本报告及rules独立证据。未改core/agent_api、共同合同、角色源/运行模型或索引。

实现：binding_for(skill_id)返回独立绑定；resolve_program(skill_id,name,template_id=...,general_id=...,executable_ir=...,source_text=...)逐项核对精确身份、来源文本哈希与双方程序哈希。PROGRAMS保留IR定义库；只允许已注册ID选择明确program_key，未知/谋版同名ID无名字或前缀回退。惰性导入避免循环依赖；解析缓存以实际文件字节为键，返回副本。

注册44条旧已评审技能：完整运行43条及部分司马师“败移”1条；后者不是完整安装角色。全运行覆盖仍27名/43技能、43份card_needs。未注册谋周瑜，不改变任何技能效果。

兼容：review=False也必须审查所有EXECUTABLE技能，非可执行档案仍可只读用于kernel；严格安装无豁免。运行模型保持原schema与字节，不加入原文/来源字段；编译器核对源文本，安装器通过精确注册源绑定及既有编译哈希链核验。原有本角色已安装技能的名称快捷调用保留，不能为未知ID兜底。新增注册表代码及数据变化均使ruleset_version失效。

验证：12文件相关离线回归84 passed、34 subtests（4.74秒）；标准武将建模/agent_api/世界模型另108 passed、27 subtests（12.40秒）。合计192项+61子项，网络尝试/成功均0。旧原目录compile_all写回测试排除1项，替以临时副本全27/43编译，逐字节比对运行文件及索引。488个原武将建模/索引/旧绑定文件before/after哈希完全一致。覆盖同名谋版/未知ID、改名、跨模板/身份移植、来源/IR/定义库篡改、review=False绕过、安装原子拒绝、observe/legal_actions/step/replay、card_needs及registry数据版本失效。

首次新增临时夹具缺“世界”审计目录导致1失败，已补齐临时目录后全部通过；失败XML保留，无生产编译器修补。

证据：对局记录/协作开发/rules/RULES-002-validation.json、assets-before/after.json、两份最终JUnit XML及capabilities.json。旧RULES-001版本矩阵不再代表当前规则版本。

限制：仅解决G01；Q01–Q05仍未定。谋周瑜继续NOT_INSTALLED，V01完整阵容门禁仍BLOCKED；不宣称录像技能执行、实机决策或10秒达标。下一项等待总控派单。
