# PLAN-001 正式开发
状态RUNNING，运行代码槽2；依赖RULES-001已集成复核。
读共同合同、CONTROL-001补充、rules报告与RuleCapabilities.query/report。写入决策引擎/deadline.py、precompute_scheduler.py、local_lineup.py、skill_chains.py（需要时可新增counter/opening模块，限本角色新文件）；测试/test_{precompute_scheduler,local_lineup,deadline}*.py及本角色test_skill_chains.py；报告/证据目录。不改现有搜索/provider/世界合法性/共同合同。
统一deadline从响应窗口首可证MONOTONIC帧起计，<=10秒，规划提前让出输入+确认预算。窗口前可缓存条件链，不伪造起点。取消协作式，迟到结果无论原因都丢弃。
绑定session/revision/ruleset/planner/actor/window/任务代次、合法动作完整内容摘要及结构化前提；ID不可只用列表序号。任何变化失效；提交重新核对当前全部合法动作及内容。保留全根候选和未评ID/停止原因，root_complete不等严格搜索完成/全局最优。
从当前可执行IR/card_needs构建选将起的结构化条件链框架/阵容条件分析及未知反制分支，禁止用NOT_INSTALLED档案证明执行收益，装备条件非必备，不命令递牌；保留时机/费用/次数/持续时间/分支，不转自由文字规则。纯算法、无provider/远端模型；调用者可传合法候选与本地评分器，明确何种收益尚未实现。
假时钟测试期限边界、取消后迟到、旧任务覆盖新任务、状态/手牌/规则/actor/window变更、同ID不同内容、全根未完成；加入真实GameWorld合法候选的有限离线示例。测试offline_test明确文件。
交付READY_FOR_REVIEW报告，列API和最小示例/已完成及缺口，完成即释放槽等总控。
