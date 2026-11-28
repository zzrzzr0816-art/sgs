# CONTROL-001 共同合同冻结
版本screen-pipeline/1.0，文件屏幕桥接/pipeline_contracts.py，已通过11项合同测试。
使用frozen dataclass与kw_only构造；to_dict生成可修改副本；嵌套JSON递归冻结。
Frame录像pts_ns与LIVE capture_monotonic_ns二选一，均纳秒；图像像素由源模块持有，image_ref为证据引用。
Observation bbox为xyxy；候选分数不当概率。EvidenceRef带session/frame列表和独立时域区间。
ObservedEvent.rule_event_id仅标准EVENTS或null；不明原因HP变化不映射伤害。
ObservedState四人显式槽，具体字段使用{status,value,source...}；不以缺省值补事实。
Decision携带依据版本/窗口/合法根ID/覆盖/首窗单调时间及<=10秒绝对期限；Plan为同合同别名。is_current用于拒绝过时提交。
Execution dry-run仅SIMULATED，不可CONFIRMED；真实确认需证据。当前不开放真实输入。
新公共字段通过总控协调，不改共同合同。普通测试与合成输入不能证明录像识别或实机10秒。

## 合法动作引用补充
新主链合法动作ID须绑定完整结构化动作内容，建议SHA256(确定性JSON)，不能只用列表序号；状态revision/actor/window/规则与planner版本、任务代次、结构化conditions/invalidation_keys在调度和执行层逐项复核。is_current只提供基础版本/时限/合法ID核验，不替代这些门禁。root_complete只指全根已评，不表示严格树搜索或隐藏信息全局最优；coverage另记深度/样本/未评ID/停止原因。
