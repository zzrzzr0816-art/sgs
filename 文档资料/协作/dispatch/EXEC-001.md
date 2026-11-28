# EXEC-001 正式开发
状态RUNNING；运行代码槽2；STATE/PLAN离线集成已通过81 tests+70 subtests。VISION-002占槽1修复窗口和帧别名。
写入屏幕桥接/{touch_points,input_backend,action_executor}.py；测试/test_action_executor.py、test_pipeline_acceptance.py；本角色报告与对局记录/协作开发/execution/。不改共同合同、其他模块、查看器、依赖或任务/注册表。
实现仅模拟完整动作执行器，不实现真实OS输入。InputBackend协议与DryRunBackend明确回执含simulated；只允许dry_run运行。TouchPoint绑定session/window/layout/frame/object/bbox/像素坐标、确认/遮挡状态；使用当前帧位置，无租约或越界拒绝。
消费Decision与PlanningContext/动作完整内容ID、conditions_hold，开头与每步提交前核对版本/actor/窗口/状态/合法动作/前提/任务代次，拒绝重复动作，不自动重放。同一绝对deadline从首窗证据起<=10秒，含输入及确认；VIDEO_PTS不能当实机单调时间。
每步=选材料/等待选中证据/选目标/等待选中证据/确认/后帧效果证据。步骤schema由你局部定义，但要带对象、触点、输入时刻、回执、新确认帧引用。不能仅凭发送输入或材料消失就标成功；后帧须同流、同窗口、单调时域、晚于对应步骤且仍在期限内，效果须关联动作/决策。前述Execution仅同session不足以证明效果的问题由此层门禁覆盖。
dry-run成功最多SIMULATED，保留原始观测/合成证据，不声称真实生效；超时即TIMEOUT，取消/布局换窗/状态变化拒绝。未来帧、旧帧、无回执/无选中证据、无效应、输入失败、迟到确认均测试。测试真实新scheduler到dry-run链，合成假时钟，不操作游戏。
注意ObservedStateBuilder逐帧revision保守递增；不许为了继续点击忽略revision变化或自行改状态合同。本轮可用固定语义状态+新UI证据验证模拟序列；实际视频状态到多步执行是否频繁失效作为明确集成缺口。
交付READY_FOR_REVIEW，列API/最小dry-run例、测试/验收矩阵与实机缺口，完成释放槽。无需用户确认。
