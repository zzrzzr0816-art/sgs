# EXEC-003 在途接纳证明刷新（代码槽2）
RULES-002已交付释放槽2；PLAN-003在槽1，正在收尾。STATE-003已验收，用户要求持续推进。实现你已准备的约束，默认旧路径不放松。
写权屏幕桥接/action_executor.py、新测试/test_execution_refresh.py及本角色报告/证据。不改scheduler/semantic模块/共同合同/其他模块；原test_action_executor与acceptance只读回归。
总控冻结PLAN API：refresh_evidence(token,decision,current,adapter=...,proof=...,previous_binding=...,current_binding=...)→RefreshedDecision(token,decision,receipt)|None；verify_refresh_receipt(receipt,*,current,decision=None)；decision_for_execution(receipt,*,current)；公开with scheduler.execution_authority(token,decision,current,receipt=None)发送边界guard（建议receipt用关键字）。guard无授权ValueError，最终deadline到期DeadlineExpired('ACTION_DEADLINE')。PLAN正在实现guard，不猜私有字段或改对方接口；若暂未落盘可先写自有测试/结构。
增加显式accept_refresh（或同义），只接当前scheduler本实例已登记receipt、当前前驱决定与新active commit/代次/latest上下文及同一逻辑计划/完整action、原deadline与预留/租约；验证最新frame/布局/新鲜度，取消/超时/终态不复活。替换授权指针时不发送输入、不推进步骤、不重启execution_id或清去重；保留sequence/index/steps/pending/已消费帧/时钟。
每步记录发送当时decision_id/代次；pending确认必须继续匹配当时的decision_id，A发送后B/C刷新不能把A证据改签B/C。后续步骤才用新决定及当前帧触点。新旧决定/receipt/proof lineage可追溯，不向steps插额外伪输入而打乱索引。
将一次DryRunBackend.send包在公开execution_authority guard内；executor自身需要同步时用自己的锁，锁序executor→scheduler→adapter，不私读scheduler._lock。证明校验后、send前若取消或最新binding变化必须拒绝；guard仅一次本地调用线性化，不能宣称OS全局原子。发送前后deadline仍核验。
至少合成完整新鲜事实A→B→C连续刷新、PREPARED和pending刷新、A证据允许/B重签拒绝、旧/外部/伪造receipt与跳前驱、真实语义/事件/unknown变化、过期证明、原deadline不变/预留时间可用、取消/终态不能复活、发送数与去重保持、无刷新原行为和当前触点、发送边界并发矩阵。最多SIMULATED，禁OS输入。
测试offline_test明确文件含原executor/acceptance和PLAN/semantic相关回归。完成报告READY_FOR_REVIEW及证据，释放槽。
