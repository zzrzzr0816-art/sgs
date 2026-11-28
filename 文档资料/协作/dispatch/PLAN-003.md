# PLAN-003 原子刷新已提交决策（槽1）
STATE-003已交付，相关总控集成183 tests+28 subtests通过；RULES-002仍占槽2。用户要求持续接续，立即接入scheduler刷新。
写权决策引擎/precompute_scheduler.py、新测试/test_semantic_refresh.py及本角色报告/证据。不改公共Decision、semantic_state、executor或旧policyadapter。默认无证明时行为保持旧严格revision保护。
增加显式refresh_evidence及可核验本实例refresh receipt API（名称自行明示）：必须是当前已提交/全根已评分Decision+活跃原token，旧原始快照匹配previous binding，最新context原始快照匹配current binding，SemanticStateAdapter.verify_refresh当场通过；核对actor/window/planner/rules、完整合法动作/条件/失效键、语义/事件/world/能力版本，缺一拒绝。不从调用者一个same=true布尔绕过。
在scheduler锁内CAS旧代次/当前commit/证明时效/新context，构造全新不可变Decision与新token代次，旧token取消且不可晚返回覆盖；不改原token.context/Decision。保留逻辑计划ID、原评分/覆盖与所选完整内容动作、原首窗起点/绝对deadline/执行预留，记录raw revision前后与proof lineage。新Decision绑定最新raw revision/context_digest与新task_generation。
这是已完成评分的等价证据刷新，可在规划截止后、最终动作deadline前用于在途执行；不能恢复未提交/未全根/取消/超时任务。normal commit/current_decision默认规划截止保护不放松；另给executor核验已登记refresh receipt的入口，最终deadline与最新context/代次/证明过期仍逐次检查。禁止重置window origin或续命旧证据。
至少覆盖真实SemanticStateAdapter合成两帧相同完整新鲜事实+UI变化可刷新；HP/手牌/技能/事件/unknown/stale/合法根变、伪造/过期/旧receipt、竞态/取消/旧线程晚结果、原deadline不变、原Decision对新revision仍失败。刷新后可在最终预算内取已提交新决定，新增动作评分仍遵循规划预算。
为execution列明确构造/核验API、证明和receipt参数。先不接真实输入。offline_test明确文件，带旧scheduler/deadline、localpolicy与semantic回归，READY_FOR_REVIEW后释放槽。
