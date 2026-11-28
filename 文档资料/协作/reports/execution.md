# execution

状态PREPARED；2026-10-16；EXEC-003只读准备完成，未占代码槽。仅更新本报告与本角色独立说明；未改运行代码/共同合同/PLAN接口。

已读PLAN-003派单、STATE-003接口说明及当前scheduler/executor。当前尚无冻结的scheduler refresh receipt API，不猜方法名或结构。接纳约束和验收矩阵见对局记录/协作开发/execution/EXEC-003-准备约束.md。

核心门禁：只接受scheduler本实例登记且当下有效的receipt，前驱为本执行器当前决定，后继为本实例当前commit/代次/latest context，原首窗deadline/预留/逻辑计划与完整动作不变。裸proof或same=true不可授权。刷新只原子替换授权指针，不重启执行、不发送输入、不消费确认。

保留execution_id、动作去重、sequence/index、已发steps、pending回执、已消费帧/时钟及租约。pending确认始终关联发送当时decision_id；A→B→C刷新不能把A步骤改签C。后续步骤使用当前决定及当前帧触点。origin、每步发送代次及新旧决定lineage须可追溯，刷新日志不能破坏步骤索引。取消/超时/终态不复活；无证明仍按原全状态门禁拒绝。

待冻结API后测：PREPARED/pending/连续刷新、外部或伪造/旧/跳前驱receipt、latest context/代次竞争、过期证明、deadline不变、事实/事件/未知变化、A发送+B刷新时A确认允许而B重签拒绝、发送数与去重不变、后续新触点。刷新仅授权事实等价，仍需独立后帧选中/动作效果，最多SIMULATED。发送边界同步按PLAN实际API约定实现，不私读字段假装原子。

本轮仅设计说明，未新增测试运行或声称已接入刷新，等待总控冻结API及放行槽。

前轮：EXEC-002两项标签审查问题已由STATE-003修复（总控反馈183项集成验证，非本轮重跑）；原始V01标签未改。既有EXEC-002-REVIEW.md/json与49项审查日志保留。EXEC-001 dry-run三模块、显式UI映射、5步序列及90 tests+27 subtests证据保留在同目录。真实输入、OS后端/锁、实际映射/效果识别、复杂模态分支及实机10秒仍未验收。
