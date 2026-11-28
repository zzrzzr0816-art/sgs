# STATE-003

状态：READY_FOR_REVIEW；2026-10-16；完成后释放代码槽1。

写入：新屏幕桥接/semantic_state.py、测试/test_semantic_state.py；修复video_annotation.py及其测试；本报告与对局记录/协作开发/state/STATE-003/。未改原builder、公共合同、scheduler/executor、原V01标签或其他角色代码。

API：SemanticStateAdapter(stream_epoch=...).bind(state,frame,actor/window_instance_id/planner_version/runtime_capability_digest/world_revision/legal_actions/event_frontier_complete/now_ns/events=...)；prove_refresh(previous,current,...原deadline/代次/logical_plan_id)；verify_refresh(...)。完整调用例及参数边界见本轮证据README。

绑定保留原不可变State/Frame和raw摘要，连续revision及同流；本帧重观测全部玩家/上下文依赖，未知/过期/旧source阻断。语义投影保留status/value、全部技能扩展、牌归属/等价组、规则/world/planner版本、完整合法根摘要及累计事件前沿；仅排除已验过的source定位、track.last_frame_id和独立UI元数据。新游戏事件即使末帧数值相同仍改变causal_epoch。STALE历史轨迹尚无退休放行逻辑，保守阻断。

RefreshProof明确SAME_GAME_FACTS/INVALIDATED/BLOCKED与原因；只接受登记的相邻最新绑定，限定原deadline与帧有效期，拒绝伪造/重放/代次变化/竞态。模块RLock确保同revision并发仅一方提交。不会绕过旧Decision.state_revision；旧Decision对新raw revision仍失败。不会改Decision/token，也未给scheduler/executor接刷新入口；真实执行仍维持旧严格拒绝，证明不是合法性或步骤成功证据。

EXEC-002两条标签变体已修：HP_CHANGED已确认3→3拒绝，fact.frame_indices浮点/布尔拒绝；原V01 3→2可导入，原标签/证据未改。

验证：offline_test明确执行semantic_state、video_annotation、observed_state、structured_journal、log_journal、pipeline_contracts六文件；130 passed，0.79秒，当前进程网络尝试/连接0，XML/log已保存。覆盖设计20类正反矩阵及真实V01最小变体；其余为合成合同证据，未新增帧、无API/OCR/输入，无实机10秒或策略收益证明。下一步需总控另派planner/execution刷新接线，并由可信规则适配器提供真实世界/能力/全根与完整事件前沿。
