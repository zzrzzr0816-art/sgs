# STATE-003 语义等价绑定与标签审查修复（槽1）
VISION-003已交付释放槽，用户要求继续所有任务。按你自己的STATE-003-PREP合同实现独立屏幕桥接/semantic_state.py及测试/test_semantic_state.py，先交可核验SemanticBinding/RefreshProof/比较器，不改公共合同、原ObservedStateBuilder、scheduler或executor；刷新接线由总控随后分配。
保留原始revision/frame与完整digest，semantic digest只排除明确的证据定位/纯UI元数据，保留status/value/实体归属等价组/技能次数和挂起/事件前沿/规则world版本/actor/window/完整合法根/依赖。只有连续同流、无断帧、依赖在本帧重新确认且语义相同才能给出可刷新证明。未知/过期/新增游戏事件/数值或合法动作变化/上下文版本/布局换窗必须阻断；不可从区域未变保鲜旧值，不修改旧Decision或token。
函数/类按设计落地，输出明确reject reasons与真实最新raw快照引用。原始历史不可变、对旧revision的is_current仍失败；至少覆盖设计中的20类正反矩阵，证明不只比较HP/手牌计数而漏掉技能/事件/实体身份。
同时授予video_annotation.py与测试/test_video_annotation.py修复EXEC-002审查两项：单条HP_CHANGED两端HP相同且无中间事件证据必须拒绝，fact.frame_indices必须严格非bool整数，拒绝2055.0。不改原V01标签/证据。以最小测试证明变体拒绝、原3→2仍可导入。
只改上述4文件+本角色报告/证据，不改其他角色代码。offline_test明确文件，包含原状态/标签/Journal回归。完成READY_FOR_REVIEW写接口与尚未接scheduler/executor边界，释放槽。
