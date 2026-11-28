# PLAN-002

状态：READY_FOR_REVIEW；完成派单，释放代码槽2。

修改：决策引擎/local_policy_adapter.py；测试/test_local_policy_adapter.py；本报告；对局记录/协作开发/planner/PLAN-002.xml、PLAN-002-接口示例.md。未改旧评分/搜索、世界语义、provider或共同合同。

API：LocalPolicyAdapter(capabilities,clock=...)；begin(world,session_id,actor,window_id,expected_templates,deadline)→PolicyTask；evaluate(task)→PolicyResult；commit/selected_action重新接收当前世界及绑定参数。完整示例见证据目录。选出仅返回当前canonical一步，不点击。

begin只接受现成严格可信GameWorld，不构造视觉默认世界。四人expected_templates必须明确且版本精确，逐项比对真实角色、安装记录及运行模板哈希；谋周瑜不替换普通周瑜。直接读取observe与全量legal_actions，前后revision/观测须一致。绑定世界revision、规则/planner版本、actor/window、完整观测摘要与canonical动作内容ID，提交全量重查。

evaluate在token检查内调用现有evaluate_play，保留原始terms/unknowns/UNASSESSED及每根canonical动作映射，复用原启发式和平分次序。缺根、重复、未评或未投影技能均拒绝整个选择，不从部分排名选赢家；主动PLAY以外明确UNSUPPORTED_WINDOW。快照准备、评分准备、逐行/逐根读取、提交及动作返回计入同一deadline，迟到packet仅审计。

测试：python -X utf8 脚本/offline_test.py 测试/test_local_policy_adapter.py 测试/test_deadline.py 测试/test_precompute_scheduler.py -q --junitxml=对局记录/协作开发/planner/PLAN-002.xml。33 passed、36 subtests，1.35秒；当前进程网络尝试/成功均0。两种真实GameWorld作者局面全根评分、一步执行/回放一致且原世界不变；还验未支持根、状态/版本/同ID内容变化、准备/逐行超时、旧提交隔离及错误武将版本拒绝。

限制：输入世界及预期武将事实依据由调用方提供，不证明UNKNOWN视觉适配。仅主动PLAY启发式，无概率、严格搜索、全局最优或策略收益保证；原评分不可强杀但晚结果拒绝。未接视频/真实点击，未验证实机全链10秒。PLAN-001条件链/换牌收益缺口仍在，后续总控派单。
