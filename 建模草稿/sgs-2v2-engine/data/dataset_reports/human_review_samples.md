# 真实 DecisionSample 人工抽检（§30-12）

- 样本总数：**150**（全部来自真实原生日志，未做任何伪造）
- 读取对局：11 场
  - `real_001_jisunshangxiang` ← `real_001_jisunshangxiang.txt`（窗口 19，未解析 0，阵容完整=False）
  - `tag_10matches__m01` ← `tag_10matches.txt`（窗口 11，未解析 0，阵容完整=True）
  - `tag_10matches__m02` ← `tag_10matches.txt`（窗口 13，未解析 0，阵容完整=True）
  - `tag_10matches__m03` ← `tag_10matches.txt`（窗口 12，未解析 0，阵容完整=True）
  - `tag_10matches__m04` ← `tag_10matches.txt`（窗口 17，未解析 0，阵容完整=True）
  - `tag_10matches__m05` ← `tag_10matches.txt`（窗口 12，未解析 0，阵容完整=True）
  - `tag_10matches__m06` ← `tag_10matches.txt`（窗口 18，未解析 0，阵容完整=True）
  - `tag_10matches__m07` ← `tag_10matches.txt`（窗口 12，未解析 0，阵容完整=True）
  - `tag_10matches__m08` ← `tag_10matches.txt`（窗口 8，未解析 0，阵容完整=True）
  - `tag_10matches__m09` ← `tag_10matches.txt`（窗口 11，未解析 0，阵容完整=True）
  - `tag_10matches__m10` ← `tag_10matches.txt`（窗口 17，未解析 0，阵容完整=True）

> 说明：本阶段 Level 3 策略标签（preferred_action / action_rank / action_quality / state_value）按 §6 全部置 null，禁止伪造。

## 1. `real_001_jisunshangxiang:w0001`

- 决策窗口：`PLAY_PHASE_ACTION`｜phase=`PLAY`｜round=1｜line=6
- 行动者：极孙尚香（极孙尚香 / g031）
- 实际动作（observed_log）：`USE_CARD`｜牌=雷杀｜目标=赵云
  - 原始日志行：`极孙尚香对赵云使用【雷杀♠4】`
- Legal Action 匹配：**NONE**｜候选完备度=PARTIAL_OBSERVABLE_ONLY
- 合法候选（2 条，observable-only）：
  - `w0001/a000` USE_CARD｜牌=闪电
  - `w0001/a001` END_PLAY_PHASE
- 可观察状态：回合=极孙尚香｜极孙尚香(HP=4/4,存活=True,装备=八卦阵♠2、大宛♠K)；赵云(HP=4/4,存活=True,装备=无)；魏延(HP=None/4,存活=True,装备=无)
- 判定结果：valid=False｜flags=['MISSING_CONTEXT']
  - 原因：roster：日志未声明完整阵容/阵营 → 无法确定敌我（2v2 关键信息）
  - failure_module=log_normalizer/event_parser（本场日志字段缺失）｜parser_gap=False｜skill_ir_gap=False｜log_info_insufficient=True
  - 建议修复：需要能声明完整阵容/阵营的日志来源（见 §33 建议修改位置）

## 2. `real_001_jisunshangxiang:w0002`

- 决策窗口：`RESPONSE_WINDOW`｜phase=`UNKNOWN`｜round=1｜line=7
- 行动者：赵云（赵云 / g019）
- 实际动作（observed_log）：`USE_CARD`｜牌=闪
  - 原始日志行：`赵云使用【闪♦10】`
- Legal Action 匹配：**NONE**｜候选完备度=PARTIAL_OBSERVABLE_ONLY
- 合法候选（2 条，observable-only）：
  - `w0002/a000` SKILL_ACTIVATE｜技能=龙胆
  - `w0002/a001` PASS_OR_DECLINE
- 可观察状态：回合=极孙尚香｜极孙尚香(HP=4/4,存活=True,装备=八卦阵♠2、大宛♠K)；赵云(HP=4/4,存活=True,装备=无)；魏延(HP=None/4,存活=True,装备=无)
- 判定结果：valid=False｜flags=['MISSING_CONTEXT']
  - 原因：roster：日志未声明完整阵容/阵营 → 无法确定敌我（2v2 关键信息）
  - failure_module=log_normalizer/event_parser（本场日志字段缺失）｜parser_gap=False｜skill_ir_gap=False｜log_info_insufficient=True
  - 建议修复：需要能声明完整阵容/阵营的日志来源（见 §33 建议修改位置）

## 3. `real_001_jisunshangxiang:w0003`

- 决策窗口：`PLAY_PHASE_ACTION`｜phase=`PLAY`｜round=1｜line=8
- 行动者：极孙尚香（极孙尚香 / g031）
- 实际动作（observed_log）：`USE_CARD`｜牌=闪电｜目标=极孙尚香
  - 原始日志行：`极孙尚香对极孙尚香使用【闪电♠A】`
- Legal Action 匹配：**LENIENT**｜候选完备度=PARTIAL_OBSERVABLE_ONLY
- 合法候选（2 条，observable-only）：
  - `w0003/a000` USE_CARD｜牌=闪电
  - `w0003/a001` END_PLAY_PHASE
- 可观察状态：回合=极孙尚香｜极孙尚香(HP=4/4,存活=True,装备=八卦阵♠2、大宛♠K)；赵云(HP=4/4,存活=True,装备=无)；魏延(HP=None/4,存活=True,装备=无)
- 判定结果：valid=False｜flags=['MISSING_CONTEXT']
  - 原因：roster：日志未声明完整阵容/阵营 → 无法确定敌我（2v2 关键信息）
  - failure_module=log_normalizer/event_parser（本场日志字段缺失）｜parser_gap=False｜skill_ir_gap=False｜log_info_insufficient=True
  - 建议修复：需要能声明完整阵容/阵营的日志来源（见 §33 建议修改位置）

## 4. `real_001_jisunshangxiang:w0004`

- 决策窗口：`SKILL_ACTIVATION`｜phase=`UNKNOWN`｜round=1｜line=9
- 行动者：极孙尚香（极孙尚香 / g031）
- 实际动作（observed_log）：`SKILL_ACTIVATE`｜技能=骄豪｜目标=魏延
  - 原始日志行：`极孙尚香对魏延发动“骄豪”`
- Legal Action 匹配：**UNSUPPORTED**｜候选完备度=UNAVAILABLE
- 合法候选（1 条，observable-only）：
  - `w0004/a000` UNSUPPORTED_RULE｜技能=骄豪
- 可观察状态：回合=极孙尚香｜极孙尚香(HP=4/4,存活=True,装备=八卦阵♠2、大宛♠K)；赵云(HP=4/4,存活=True,装备=无)；魏延(HP=None/4,存活=True,装备=无)
- 判定结果：valid=False｜flags=['MISSING_CONTEXT', 'UNSUPPORTED_RULE']
  - 原因：roster：日志未声明完整阵容/阵营 → 无法确定敌我（2v2 关键信息）
  - 原因：涉及未通过 Executable IR 的技能/虚拟牌：骄豪 → 该决策点不得进入训练集（§16/§17）
  - failure_module=log_normalizer/event_parser（本场日志字段缺失）｜parser_gap=False｜skill_ir_gap=True｜log_info_insufficient=True
  - 建议修复：需要能声明完整阵容/阵营的日志来源（见 §33 建议修改位置）

## 5. `real_001_jisunshangxiang:w0005`

- 决策窗口：`SKILL_ACTIVATION`｜phase=`UNKNOWN`｜round=1｜line=13
- 行动者：极孙尚香（极孙尚香 / g031）
- 实际动作（observed_log）：`SKILL_ACTIVATE`｜技能=骄豪｜目标=魏延
  - 原始日志行：`极孙尚香对魏延发动“骄豪”`
- Legal Action 匹配：**UNSUPPORTED**｜候选完备度=UNAVAILABLE
- 合法候选（1 条，observable-only）：
  - `w0005/a000` UNSUPPORTED_RULE｜技能=骄豪
- 可观察状态：回合=极孙尚香｜极孙尚香(HP=4/4,存活=True,装备=八卦阵♠2、大宛♠K)；赵云(HP=4/4,存活=True,装备=无)；魏延(HP=None/4,存活=True,装备=无)
- 判定结果：valid=False｜flags=['MISSING_CONTEXT', 'UNSUPPORTED_RULE']
  - 原因：roster：日志未声明完整阵容/阵营 → 无法确定敌我（2v2 关键信息）
  - 原因：涉及未通过 Executable IR 的技能/虚拟牌：骄豪 → 该决策点不得进入训练集（§16/§17）
  - failure_module=log_normalizer/event_parser（本场日志字段缺失）｜parser_gap=False｜skill_ir_gap=True｜log_info_insufficient=True
  - 建议修复：需要能声明完整阵容/阵营的日志来源（见 §33 建议修改位置）

## 6. `real_001_jisunshangxiang:w0006`

- 决策窗口：`CARD_SELECTION`｜phase=`UNKNOWN`｜round=1｜line=14
- 行动者：魏延（魏延 / g239）
- 实际动作（observed_log）：`DISCARD_CARD`｜牌=仁王盾,雷杀,无懈可击
  - 原始日志行：`魏延弃置手牌【仁王盾♣2】、【雷杀♠8】、【无懈可击♣K】`
- Legal Action 匹配：**NONE**｜候选完备度=PARTIAL_OBSERVABLE_ONLY
- 合法候选（1 条，observable-only）：
  - `w0006/a000` SELECT_CARD｜牌=诸葛连弩
- 可观察状态：回合=极孙尚香｜极孙尚香(HP=4/4,存活=True,装备=八卦阵♠2、大宛♠K)；赵云(HP=4/4,存活=True,装备=无)；魏延(HP=None/4,存活=True,装备=无)
- 判定结果：valid=False｜flags=['MISSING_CONTEXT']
  - 原因：roster：日志未声明完整阵容/阵营 → 无法确定敌我（2v2 关键信息）
  - failure_module=log_normalizer/event_parser（本场日志字段缺失）｜parser_gap=False｜skill_ir_gap=False｜log_info_insufficient=True
  - 建议修复：需要能声明完整阵容/阵营的日志来源（见 §33 建议修改位置）

## 7. `real_001_jisunshangxiang:w0007`

- 决策窗口：`SKILL_ACTIVATION`｜phase=`UNKNOWN`｜round=1｜line=15
- 行动者：极孙尚香（极孙尚香 / g031）
- 实际动作（observed_log）：`SKILL_ACTIVATE`｜技能=骄豪
  - 原始日志行：`极孙尚香发动“骄豪”`
- Legal Action 匹配：**UNSUPPORTED**｜候选完备度=UNAVAILABLE
- 合法候选（1 条，observable-only）：
  - `w0007/a000` UNSUPPORTED_RULE｜技能=骄豪
- 可观察状态：回合=极孙尚香｜极孙尚香(HP=4/4,存活=True,装备=八卦阵♠2、大宛♠K)；赵云(HP=4/4,存活=True,装备=无)；魏延(HP=None/4,存活=True,装备=无)
- 判定结果：valid=False｜flags=['MISSING_CONTEXT', 'UNSUPPORTED_RULE']
  - 原因：roster：日志未声明完整阵容/阵营 → 无法确定敌我（2v2 关键信息）
  - 原因：涉及未通过 Executable IR 的技能/虚拟牌：骄豪 → 该决策点不得进入训练集（§16/§17）
  - failure_module=log_normalizer/event_parser（本场日志字段缺失）｜parser_gap=False｜skill_ir_gap=True｜log_info_insufficient=True
  - 建议修复：需要能声明完整阵容/阵营的日志来源（见 §33 建议修改位置）

## 8. `real_001_jisunshangxiang:w0008`

- 决策窗口：`CARD_SELECTION`｜phase=`UNKNOWN`｜round=1｜line=17
- 行动者：极孙尚香（极孙尚香 / g031）
- 实际动作（observed_log）：`DISCARD_CARD`｜牌=八卦阵
  - 原始日志行：`极孙尚香弃置装备【八卦阵♠2】`
- Legal Action 匹配：**NONE**｜候选完备度=PARTIAL_OBSERVABLE_ONLY
- 合法候选（4 条，observable-only）：
  - `w0008/a000` SELECT_CARD｜牌=闪电
  - `w0008/a001` SELECT_CARD｜牌=杀
  - `w0008/a002` SELECT_CARD｜牌=仁王盾
  - `w0008/a003` SELECT_CARD｜牌=无懈可击
- 可观察状态：回合=极孙尚香｜极孙尚香(HP=4/4,存活=True,装备=八卦阵♠2、大宛♠K)；赵云(HP=4/4,存活=True,装备=无)；魏延(HP=None/4,存活=True,装备=无)
- 判定结果：valid=False｜flags=['MISSING_CONTEXT']
  - 原因：roster：日志未声明完整阵容/阵营 → 无法确定敌我（2v2 关键信息）
  - failure_module=log_normalizer/event_parser（本场日志字段缺失）｜parser_gap=False｜skill_ir_gap=False｜log_info_insufficient=True
  - 建议修复：需要能声明完整阵容/阵营的日志来源（见 §33 建议修改位置）

## 9. `real_001_jisunshangxiang:w0009`

- 决策窗口：`SKILL_ACTIVATION`｜phase=`UNKNOWN`｜round=1｜line=18
- 行动者：极孙尚香（极孙尚香 / g031）
- 实际动作（observed_log）：`SKILL_ACTIVATE`｜技能=枭捷
  - 原始日志行：`极孙尚香发动“枭捷”`
- Legal Action 匹配：**UNSUPPORTED**｜候选完备度=UNAVAILABLE
- 合法候选（1 条，observable-only）：
  - `w0009/a000` UNSUPPORTED_RULE｜技能=枭捷
- 可观察状态：回合=极孙尚香｜极孙尚香(HP=4/4,存活=True,装备=大宛♠K)；赵云(HP=4/4,存活=True,装备=无)；魏延(HP=None/4,存活=True,装备=无)
- 判定结果：valid=False｜flags=['MISSING_CONTEXT', 'UNSUPPORTED_RULE']
  - 原因：roster：日志未声明完整阵容/阵营 → 无法确定敌我（2v2 关键信息）
  - 原因：涉及未通过 Executable IR 的技能/虚拟牌：枭捷 → 该决策点不得进入训练集（§16/§17）
  - failure_module=log_normalizer/event_parser（本场日志字段缺失）｜parser_gap=False｜skill_ir_gap=True｜log_info_insufficient=True
  - 建议修复：需要能声明完整阵容/阵营的日志来源（见 §33 建议修改位置）

## 10. `real_001_jisunshangxiang:w0010`

- 决策窗口：`SKILL_ACTIVATION`｜phase=`UNKNOWN`｜round=1｜line=19
- 行动者：极孙尚香（极孙尚香 / g031）
- 实际动作（observed_log）：`SKILL_ACTIVATE`｜技能=枭捷｜目标=魏延
  - 原始日志行：`极孙尚香对魏延发动“枭捷”`
- Legal Action 匹配：**UNSUPPORTED**｜候选完备度=UNAVAILABLE
- 合法候选（1 条，observable-only）：
  - `w0010/a000` UNSUPPORTED_RULE｜技能=枭捷
- 可观察状态：回合=极孙尚香｜极孙尚香(HP=4/4,存活=True,装备=大宛♠K)；赵云(HP=4/4,存活=True,装备=无)；魏延(HP=None/4,存活=True,装备=无)
- 判定结果：valid=False｜flags=['MISSING_CONTEXT', 'UNSUPPORTED_RULE']
  - 原因：roster：日志未声明完整阵容/阵营 → 无法确定敌我（2v2 关键信息）
  - 原因：涉及未通过 Executable IR 的技能/虚拟牌：枭捷 → 该决策点不得进入训练集（§16/§17）
  - failure_module=log_normalizer/event_parser（本场日志字段缺失）｜parser_gap=False｜skill_ir_gap=True｜log_info_insufficient=True
  - 建议修复：需要能声明完整阵容/阵营的日志来源（见 §33 建议修改位置）

## 11. `real_001_jisunshangxiang:w0011`

- 决策窗口：`PLAY_PHASE_ACTION`｜phase=`PLAY`｜round=1｜line=20
- 行动者：极孙尚香（极孙尚香 / g031）
- 实际动作（observed_log）：`USE_CARD`｜牌=杀｜目标=魏延
  - 原始日志行：`极孙尚香对魏延使用【杀-虚拟】`
- Legal Action 匹配：**NONE**｜候选完备度=PARTIAL_OBSERVABLE_ONLY
- 合法候选（5 条，observable-only）：
  - `w0011/a000` USE_CARD｜牌=闪电
  - `w0011/a001` USE_CARD｜牌=杀｜目标=赵云
  - `w0011/a002` USE_CARD｜牌=仁王盾
  - `w0011/a003` USE_CARD｜牌=无懈可击
  - `w0011/a004` END_PLAY_PHASE
- 可观察状态：回合=极孙尚香｜极孙尚香(HP=4/4,存活=True,装备=大宛♠K)；赵云(HP=4/4,存活=True,装备=无)；魏延(HP=None/4,存活=True,装备=无)
- 判定结果：valid=False｜flags=['MISSING_CONTEXT', 'UNSUPPORTED_RULE']
  - 原因：roster：日志未声明完整阵容/阵营 → 无法确定敌我（2v2 关键信息）
  - 原因：涉及未通过 Executable IR 的技能/虚拟牌：虚拟牌（由未覆盖技能/转化产生） → 该决策点不得进入训练集（§16/§17）
  - failure_module=log_normalizer/event_parser（本场日志字段缺失）｜parser_gap=False｜skill_ir_gap=True｜log_info_insufficient=True
  - 建议修复：需要能声明完整阵容/阵营的日志来源（见 §33 建议修改位置）

## 12. `real_001_jisunshangxiang:w0012`

- 决策窗口：`CARD_SELECTION`｜phase=`UNKNOWN`｜round=1｜line=23
- 行动者：极孙尚香（极孙尚香 / g031）
- 实际动作（observed_log）：`DISCARD_CARD`｜牌=仁王盾
  - 原始日志行：`极孙尚香弃置手牌【仁王盾♣2】`
- Legal Action 匹配：**STRICT**｜候选完备度=PARTIAL_OBSERVABLE_ONLY
- 合法候选（4 条，observable-only）：
  - `w0012/a000` SELECT_CARD｜牌=闪电
  - `w0012/a001` SELECT_CARD｜牌=杀
  - `w0012/a002` SELECT_CARD｜牌=仁王盾
  - `w0012/a003` SELECT_CARD｜牌=无懈可击
- 可观察状态：回合=极孙尚香｜极孙尚香(HP=4/4,存活=True,装备=大宛♠K)；赵云(HP=4/4,存活=True,装备=无)；魏延(HP=3/4,存活=True,装备=无)
- 判定结果：valid=False｜flags=['MISSING_CONTEXT']
  - 原因：roster：日志未声明完整阵容/阵营 → 无法确定敌我（2v2 关键信息）
  - failure_module=log_normalizer/event_parser（本场日志字段缺失）｜parser_gap=False｜skill_ir_gap=False｜log_info_insufficient=True
  - 建议修复：需要能声明完整阵容/阵营的日志来源（见 §33 建议修改位置）

## 13. `real_001_jisunshangxiang:w0013`

- 决策窗口：`SKILL_ACTIVATION`｜phase=`UNKNOWN`｜round=1｜line=24
- 行动者：极孙尚香（极孙尚香 / g031）
- 实际动作（observed_log）：`SKILL_ACTIVATE`｜技能=枭捷
  - 原始日志行：`极孙尚香发动“枭捷”`
- Legal Action 匹配：**UNSUPPORTED**｜候选完备度=UNAVAILABLE
- 合法候选（1 条，observable-only）：
  - `w0013/a000` UNSUPPORTED_RULE｜技能=枭捷
- 可观察状态：回合=极孙尚香｜极孙尚香(HP=4/4,存活=True,装备=大宛♠K)；赵云(HP=4/4,存活=True,装备=无)；魏延(HP=3/4,存活=True,装备=无)
- 判定结果：valid=False｜flags=['MISSING_CONTEXT', 'UNSUPPORTED_RULE']
  - 原因：roster：日志未声明完整阵容/阵营 → 无法确定敌我（2v2 关键信息）
  - 原因：涉及未通过 Executable IR 的技能/虚拟牌：枭捷 → 该决策点不得进入训练集（§16/§17）
  - failure_module=log_normalizer/event_parser（本场日志字段缺失）｜parser_gap=False｜skill_ir_gap=True｜log_info_insufficient=True
  - 建议修复：需要能声明完整阵容/阵营的日志来源（见 §33 建议修改位置）

## 14. `real_001_jisunshangxiang:w0014`

- 决策窗口：`SKILL_ACTIVATION`｜phase=`UNKNOWN`｜round=1｜line=25
- 行动者：极孙尚香（极孙尚香 / g031）
- 实际动作（observed_log）：`SKILL_ACTIVATE`｜技能=枭捷｜目标=魏延
  - 原始日志行：`极孙尚香对魏延发动“枭捷”`
- Legal Action 匹配：**UNSUPPORTED**｜候选完备度=UNAVAILABLE
- 合法候选（1 条，observable-only）：
  - `w0014/a000` UNSUPPORTED_RULE｜技能=枭捷
- 可观察状态：回合=极孙尚香｜极孙尚香(HP=4/4,存活=True,装备=大宛♠K)；赵云(HP=4/4,存活=True,装备=无)；魏延(HP=3/4,存活=True,装备=无)
- 判定结果：valid=False｜flags=['MISSING_CONTEXT', 'UNSUPPORTED_RULE']
  - 原因：roster：日志未声明完整阵容/阵营 → 无法确定敌我（2v2 关键信息）
  - 原因：涉及未通过 Executable IR 的技能/虚拟牌：枭捷 → 该决策点不得进入训练集（§16/§17）
  - failure_module=log_normalizer/event_parser（本场日志字段缺失）｜parser_gap=False｜skill_ir_gap=True｜log_info_insufficient=True
  - 建议修复：需要能声明完整阵容/阵营的日志来源（见 §33 建议修改位置）

## 15. `real_001_jisunshangxiang:w0015`

- 决策窗口：`PLAY_PHASE_ACTION`｜phase=`PLAY`｜round=1｜line=26
- 行动者：极孙尚香（极孙尚香 / g031）
- 实际动作（observed_log）：`USE_CARD`｜牌=杀｜目标=魏延
  - 原始日志行：`极孙尚香对魏延使用【杀-虚拟】`
- Legal Action 匹配：**STRICT**｜候选完备度=PARTIAL_OBSERVABLE_ONLY
- 合法候选（4 条，observable-only）：
  - `w0015/a000` USE_CARD｜牌=闪电
  - `w0015/a001` USE_CARD｜牌=杀｜目标=赵云,魏延
  - `w0015/a002` USE_CARD｜牌=无懈可击
  - `w0015/a003` END_PLAY_PHASE
- 可观察状态：回合=极孙尚香｜极孙尚香(HP=4/4,存活=True,装备=大宛♠K)；赵云(HP=4/4,存活=True,装备=无)；魏延(HP=3/4,存活=True,装备=无)
- 判定结果：valid=False｜flags=['MISSING_CONTEXT', 'UNSUPPORTED_RULE']
  - 原因：roster：日志未声明完整阵容/阵营 → 无法确定敌我（2v2 关键信息）
  - 原因：涉及未通过 Executable IR 的技能/虚拟牌：虚拟牌（由未覆盖技能/转化产生） → 该决策点不得进入训练集（§16/§17）
  - failure_module=log_normalizer/event_parser（本场日志字段缺失）｜parser_gap=False｜skill_ir_gap=True｜log_info_insufficient=True
  - 建议修复：需要能声明完整阵容/阵营的日志来源（见 §33 建议修改位置）

## 16. `real_001_jisunshangxiang:w0016`

- 决策窗口：`CARD_SELECTION`｜phase=`UNKNOWN`｜round=1｜line=28
- 行动者：极孙尚香（极孙尚香 / g031）
- 实际动作（observed_log）：`DISCARD_CARD`｜牌=大宛
  - 原始日志行：`极孙尚香弃置装备【大宛♠K】`
- Legal Action 匹配：**NONE**｜候选完备度=PARTIAL_OBSERVABLE_ONLY
- 合法候选（3 条，observable-only）：
  - `w0016/a000` SELECT_CARD｜牌=闪电
  - `w0016/a001` SELECT_CARD｜牌=杀
  - `w0016/a002` SELECT_CARD｜牌=无懈可击
- 可观察状态：回合=极孙尚香｜极孙尚香(HP=4/4,存活=True,装备=大宛♠K)；赵云(HP=4/4,存活=True,装备=无)；魏延(HP=1/4,存活=True,装备=无)
- 判定结果：valid=False｜flags=['MISSING_CONTEXT']
  - 原因：roster：日志未声明完整阵容/阵营 → 无法确定敌我（2v2 关键信息）
  - failure_module=log_normalizer/event_parser（本场日志字段缺失）｜parser_gap=False｜skill_ir_gap=False｜log_info_insufficient=True
  - 建议修复：需要能声明完整阵容/阵营的日志来源（见 §33 建议修改位置）

## 17. `real_001_jisunshangxiang:w0017`

- 决策窗口：`SKILL_ACTIVATION`｜phase=`UNKNOWN`｜round=1｜line=29
- 行动者：极孙尚香（极孙尚香 / g031）
- 实际动作（observed_log）：`SKILL_ACTIVATE`｜技能=枭捷
  - 原始日志行：`极孙尚香发动“枭捷”`
- Legal Action 匹配：**UNSUPPORTED**｜候选完备度=UNAVAILABLE
- 合法候选（1 条，observable-only）：
  - `w0017/a000` UNSUPPORTED_RULE｜技能=枭捷
- 可观察状态：回合=极孙尚香｜极孙尚香(HP=4/4,存活=True,装备=无)；赵云(HP=4/4,存活=True,装备=无)；魏延(HP=1/4,存活=True,装备=无)
- 判定结果：valid=False｜flags=['MISSING_CONTEXT', 'UNSUPPORTED_RULE']
  - 原因：roster：日志未声明完整阵容/阵营 → 无法确定敌我（2v2 关键信息）
  - 原因：涉及未通过 Executable IR 的技能/虚拟牌：枭捷 → 该决策点不得进入训练集（§16/§17）
  - failure_module=log_normalizer/event_parser（本场日志字段缺失）｜parser_gap=False｜skill_ir_gap=True｜log_info_insufficient=True
  - 建议修复：需要能声明完整阵容/阵营的日志来源（见 §33 建议修改位置）

## 18. `real_001_jisunshangxiang:w0018`

- 决策窗口：`SKILL_ACTIVATION`｜phase=`UNKNOWN`｜round=1｜line=30
- 行动者：极孙尚香（极孙尚香 / g031）
- 实际动作（observed_log）：`SKILL_ACTIVATE`｜技能=枭捷｜目标=魏延
  - 原始日志行：`极孙尚香对魏延发动“枭捷”`
- Legal Action 匹配：**UNSUPPORTED**｜候选完备度=UNAVAILABLE
- 合法候选（1 条，observable-only）：
  - `w0018/a000` UNSUPPORTED_RULE｜技能=枭捷
- 可观察状态：回合=极孙尚香｜极孙尚香(HP=4/4,存活=True,装备=无)；赵云(HP=4/4,存活=True,装备=无)；魏延(HP=1/4,存活=True,装备=无)
- 判定结果：valid=False｜flags=['MISSING_CONTEXT', 'UNSUPPORTED_RULE']
  - 原因：roster：日志未声明完整阵容/阵营 → 无法确定敌我（2v2 关键信息）
  - 原因：涉及未通过 Executable IR 的技能/虚拟牌：枭捷 → 该决策点不得进入训练集（§16/§17）
  - failure_module=log_normalizer/event_parser（本场日志字段缺失）｜parser_gap=False｜skill_ir_gap=True｜log_info_insufficient=True
  - 建议修复：需要能声明完整阵容/阵营的日志来源（见 §33 建议修改位置）

## 19. `real_001_jisunshangxiang:w0019`

- 决策窗口：`PLAY_PHASE_ACTION`｜phase=`PLAY`｜round=1｜line=31
- 行动者：极孙尚香（极孙尚香 / g031）
- 实际动作（observed_log）：`USE_CARD`｜牌=杀｜目标=魏延
  - 原始日志行：`极孙尚香对魏延使用【杀-虚拟】`
- Legal Action 匹配：**STRICT**｜候选完备度=PARTIAL_OBSERVABLE_ONLY
- 合法候选（4 条，observable-only）：
  - `w0019/a000` USE_CARD｜牌=闪电
  - `w0019/a001` USE_CARD｜牌=杀｜目标=赵云,魏延
  - `w0019/a002` USE_CARD｜牌=无懈可击
  - `w0019/a003` END_PLAY_PHASE
- 可观察状态：回合=极孙尚香｜极孙尚香(HP=4/4,存活=True,装备=无)；赵云(HP=4/4,存活=True,装备=无)；魏延(HP=1/4,存活=True,装备=无)
- 判定结果：valid=False｜flags=['MISSING_CONTEXT', 'UNSUPPORTED_RULE']
  - 原因：roster：日志未声明完整阵容/阵营 → 无法确定敌我（2v2 关键信息）
  - 原因：涉及未通过 Executable IR 的技能/虚拟牌：虚拟牌（由未覆盖技能/转化产生） → 该决策点不得进入训练集（§16/§17）
  - failure_module=log_normalizer/event_parser（本场日志字段缺失）｜parser_gap=False｜skill_ir_gap=True｜log_info_insufficient=True
  - 建议修复：需要能声明完整阵容/阵营的日志来源（见 §33 建议修改位置）

## 20. `tag_10matches__m01:w0001`

- 决策窗口：`PLAY_PHASE_ACTION`｜phase=`PLAY`｜round=1｜line=5
- 行动者：孙权（孙权 / g002）
- 实际动作（observed_log）：`USE_CARD`｜牌=杀｜目标=张飞
  - 原始日志行：`[MATCH 01][第一轮][EVENT 003] 孙权杀张飞，被闪抵消。`
- Legal Action 匹配：**NONE**｜候选完备度=PARTIAL_OBSERVABLE_ONLY
- 合法候选（2 条，observable-only）：
  - `w0001/a000` SKILL_ACTIVATE｜技能=制衡
  - `w0001/a001` END_PLAY_PHASE
- 可观察状态：回合=None｜孙权(HP=4/4,存活=True,装备=无)；张飞(HP=4/4,存活=True,装备=无)；黄盖(HP=4/4,存活=True,装备=无)；黄忠(HP=4/4,存活=True,装备=无)
- 判定结果：valid=True｜flags=['OK']
  - failure_module=None｜parser_gap=False｜skill_ir_gap=False｜log_info_insufficient=False

## 21. `tag_10matches__m01:w0002`

- 决策窗口：`PLAY_PHASE_ACTION`｜phase=`PLAY`｜round=1｜line=6
- 行动者：张飞（张飞 / g018）
- 实际动作（observed_log）：`USE_CARD`｜牌=杀｜目标=孙权
  - 原始日志行：`[MATCH 01][第一轮][EVENT 004] 张飞连续杀孙权：第一张被闪抵消，第二张造成1伤，孙权4→3。`
- Legal Action 匹配：**NONE**｜候选完备度=PARTIAL_OBSERVABLE_ONLY
- 合法候选（2 条，observable-only）：
  - `w0002/a000` SKILL_ACTIVATE｜技能=咆哮
  - `w0002/a001` END_PLAY_PHASE
- 可观察状态：回合=孙权｜孙权(HP=4/4,存活=True,装备=无)；张飞(HP=4/4,存活=True,装备=无)；黄盖(HP=4/4,存活=True,装备=无)；黄忠(HP=4/4,存活=True,装备=无)
- 判定结果：valid=True｜flags=['OK']
  - failure_module=None｜parser_gap=False｜skill_ir_gap=False｜log_info_insufficient=False

## 22. `tag_10matches__m01:w0003`

- 决策窗口：`PLAY_PHASE_ACTION`｜phase=`PLAY`｜round=1｜line=7
- 行动者：黄盖（黄盖 / g016）
- 实际动作（observed_log）：`USE_CARD`｜牌=杀｜目标=黄忠
  - 原始日志行：`[MATCH 01][第一轮][EVENT 005] 黄盖苦肉一次，4→3，摸两张；随后杀黄忠，被闪抵消。`
- Legal Action 匹配：**NONE**｜候选完备度=PARTIAL_OBSERVABLE_ONLY
- 合法候选（1 条，observable-only）：
  - `w0003/a000` END_PLAY_PHASE
- 可观察状态：回合=张飞｜孙权(HP=3/4,存活=True,装备=无)；张飞(HP=4/4,存活=True,装备=无)；黄盖(HP=4/4,存活=True,装备=无)；黄忠(HP=4/4,存活=True,装备=无)
- 判定结果：valid=True｜flags=['OK']
  - failure_module=None｜parser_gap=False｜skill_ir_gap=False｜log_info_insufficient=False

## 23. `tag_10matches__m01:w0004`

- 决策窗口：`PLAY_PHASE_ACTION`｜phase=`PLAY`｜round=1｜line=8
- 行动者：黄忠（黄忠 / g021）
- 实际动作（observed_log）：`USE_CARD`｜牌=杀｜目标=黄盖
  - 原始日志行：`[MATCH 01][第一轮][EVENT 006] 黄忠杀黄盖，指定后检查手牌数满足烈弓，黄盖不能闪，3→2。`
- Legal Action 匹配：**NONE**｜候选完备度=PARTIAL_OBSERVABLE_ONLY
- 合法候选（1 条，observable-only）：
  - `w0004/a000` END_PLAY_PHASE
- 可观察状态：回合=黄盖｜孙权(HP=3/4,存活=True,装备=无)；张飞(HP=4/4,存活=True,装备=无)；黄盖(HP=3/4,存活=True,装备=无)；黄忠(HP=4/4,存活=True,装备=无)
- 判定结果：valid=True｜flags=['OK']
  - failure_module=None｜parser_gap=False｜skill_ir_gap=False｜log_info_insufficient=False

## 24. `tag_10matches__m01:w0005`

- 决策窗口：`PLAY_PHASE_ACTION`｜phase=`PLAY`｜round=2｜line=10
- 行动者：张飞（张飞 / g018）
- 实际动作（observed_log）：`USE_CARD`｜牌=杀｜目标=孙权
  - 原始日志行：`[MATCH 01][第二轮][EVENT 008] 张飞杀孙权造成1伤，3→2，随后停止进攻并留防御。`
- Legal Action 匹配：**NONE**｜候选完备度=PARTIAL_OBSERVABLE_ONLY
- 合法候选（2 条，observable-only）：
  - `w0005/a000` SKILL_ACTIVATE｜技能=咆哮
  - `w0005/a001` END_PLAY_PHASE
- 可观察状态：回合=黄忠｜孙权(HP=3/4,存活=True,装备=无)；张飞(HP=3/4,存活=True,装备=无)；黄盖(HP=2/4,存活=True,装备=无)；黄忠(HP=4/4,存活=True,装备=无)
- 判定结果：valid=True｜flags=['OK']
  - failure_module=None｜parser_gap=False｜skill_ir_gap=False｜log_info_insufficient=False

## 25. `tag_10matches__m01:w0006`

- 决策窗口：`PLAY_PHASE_ACTION`｜phase=`PLAY`｜round=2｜line=11
- 行动者：黄盖（黄盖 / g016）
- 实际动作（observed_log）：`USE_CARD`｜牌=杀｜目标=黄忠
  - 原始日志行：`[MATCH 01][第二轮][EVENT 009] 黄盖2血时不再苦肉，杀黄忠造成1伤，4→3。`
- Legal Action 匹配：**NONE**｜候选完备度=PARTIAL_OBSERVABLE_ONLY
- 合法候选（1 条，observable-only）：
  - `w0006/a000` END_PLAY_PHASE
- 可观察状态：回合=张飞｜孙权(HP=2/4,存活=True,装备=无)；张飞(HP=3/4,存活=True,装备=无)；黄盖(HP=2/4,存活=True,装备=无)；黄忠(HP=4/4,存活=True,装备=无)
- 判定结果：valid=True｜flags=['OK']
  - failure_module=None｜parser_gap=False｜skill_ir_gap=False｜log_info_insufficient=False

## 26. `tag_10matches__m01:w0007`

- 决策窗口：`PLAY_PHASE_ACTION`｜phase=`PLAY`｜round=2｜line=12
- 行动者：黄忠（黄忠 / g021）
- 实际动作（observed_log）：`USE_CARD`｜牌=杀｜目标=黄盖
  - 原始日志行：`[MATCH 01][第二轮][EVENT 010] 黄忠手牌数仍满足烈弓，对黄盖酒杀造成2伤，黄盖2→0；无人救援，黄盖死亡，张飞按本样例死亡队友规则摸三张。`
- Legal Action 匹配：**NONE**｜候选完备度=PARTIAL_OBSERVABLE_ONLY
- 合法候选（1 条，observable-only）：
  - `w0007/a000` END_PLAY_PHASE
- 可观察状态：回合=黄盖｜孙权(HP=2/4,存活=True,装备=无)；张飞(HP=3/4,存活=True,装备=无)；黄盖(HP=2/4,存活=True,装备=无)；黄忠(HP=3/4,存活=True,装备=无)
- 判定结果：valid=True｜flags=['OK']
  - failure_module=None｜parser_gap=False｜skill_ir_gap=False｜log_info_insufficient=False

## 27. `tag_10matches__m01:w0008`

- 决策窗口：`PLAY_PHASE_ACTION`｜phase=`PLAY`｜round=3｜line=13
- 行动者：孙权（孙权 / g002）
- 实际动作（observed_log）：`USE_CARD`｜牌=杀｜目标=张飞
  - 原始日志行：`[MATCH 01][第三轮][EVENT 011] 孙权先用过河拆桥拆掉张飞一张闪，再杀张飞，3→2。`
- Legal Action 匹配：**NONE**｜候选完备度=PARTIAL_OBSERVABLE_ONLY
- 合法候选（2 条，observable-only）：
  - `w0008/a000` SKILL_ACTIVATE｜技能=制衡
  - `w0008/a001` END_PLAY_PHASE
- 可观察状态：回合=黄忠｜孙权(HP=2/4,存活=True,装备=无)；张飞(HP=3/4,存活=True,装备=无)；黄盖(HP=0/4,存活=False,装备=无)；黄忠(HP=3/4,存活=True,装备=无)
- 判定结果：valid=True｜flags=['OK']
  - failure_module=None｜parser_gap=False｜skill_ir_gap=False｜log_info_insufficient=False

## 28. `tag_10matches__m01:w0009`

- 决策窗口：`PLAY_PHASE_ACTION`｜phase=`PLAY`｜round=3｜line=14
- 行动者：张飞（张飞 / g018）
- 实际动作（observed_log）：`USE_CARD`｜牌=杀｜目标=孙权
  - 原始日志行：`[MATCH 01][第三轮][EVENT 012] 张飞杀孙权，孙权闪掉；张飞蛇矛转化第二次杀，孙权再闪掉。`
- Legal Action 匹配：**NONE**｜候选完备度=PARTIAL_OBSERVABLE_ONLY
- 合法候选（2 条，observable-only）：
  - `w0009/a000` SKILL_ACTIVATE｜技能=咆哮
  - `w0009/a001` END_PLAY_PHASE
- 可观察状态：回合=孙权｜孙权(HP=2/4,存活=True,装备=无)；张飞(HP=2/4,存活=True,装备=无)；黄盖(HP=0/4,存活=False,装备=无)；黄忠(HP=3/4,存活=True,装备=无)
- 判定结果：valid=True｜flags=['OK']
  - failure_module=None｜parser_gap=False｜skill_ir_gap=False｜log_info_insufficient=False

## 29. `tag_10matches__m01:w0010`

- 决策窗口：`PLAY_PHASE_ACTION`｜phase=`PLAY`｜round=3｜line=15
- 行动者：黄忠（黄忠 / g021）
- 实际动作（observed_log）：`USE_CARD`｜牌=杀｜目标=张飞
  - 原始日志行：`[MATCH 01][第三轮][EVENT 013] 黄忠杀张飞，满足烈弓，2→1。`
- Legal Action 匹配：**NONE**｜候选完备度=PARTIAL_OBSERVABLE_ONLY
- 合法候选（1 条，observable-only）：
  - `w0010/a000` END_PLAY_PHASE
- 可观察状态：回合=张飞｜孙权(HP=2/4,存活=True,装备=无)；张飞(HP=2/4,存活=True,装备=无)；黄盖(HP=0/4,存活=False,装备=无)；黄忠(HP=3/4,存活=True,装备=无)
- 判定结果：valid=True｜flags=['OK']
  - failure_module=None｜parser_gap=False｜skill_ir_gap=False｜log_info_insufficient=False

## 30. `tag_10matches__m01:w0011`

- 决策窗口：`PLAY_PHASE_ACTION`｜phase=`PLAY`｜round=4｜line=16
- 行动者：孙权（孙权 / g002）
- 实际动作（observed_log）：`USE_CARD`｜牌=杀｜目标=张飞
  - 原始日志行：`[MATCH 01][第四轮][EVENT 014] 孙权杀张飞；张飞没有闪、桃或可用救援，1→0死亡，A队获胜，立即停止后续行动。`
- Legal Action 匹配：**NONE**｜候选完备度=PARTIAL_OBSERVABLE_ONLY
- 合法候选（2 条，observable-only）：
  - `w0011/a000` SKILL_ACTIVATE｜技能=制衡
  - `w0011/a001` END_PLAY_PHASE
- 可观察状态：回合=黄忠｜孙权(HP=2/4,存活=True,装备=无)；张飞(HP=1/4,存活=True,装备=无)；黄盖(HP=0/4,存活=False,装备=无)；黄忠(HP=3/4,存活=True,装备=无)
- 判定结果：valid=True｜flags=['OK']
  - failure_module=None｜parser_gap=False｜skill_ir_gap=False｜log_info_insufficient=False

## 31. `tag_10matches__m02:w0001`

- 决策窗口：`PLAY_PHASE_ACTION`｜phase=`PLAY`｜round=1｜line=5
- 行动者：赵云（赵云 / g019）
- 实际动作（observed_log）：`USE_CARD`｜牌=杀｜目标=吕布
  - 原始日志行：`[MATCH 02][第一轮][EVENT 003] 刘备仁德给赵云两张牌，满血时不增加体力，再杀吕布造成1伤，4→3。`
- Legal Action 匹配：**NONE**｜候选完备度=PARTIAL_OBSERVABLE_ONLY
- 合法候选（2 条，observable-only）：
  - `w0001/a000` SKILL_ACTIVATE｜技能=龙胆
  - `w0001/a001` END_PLAY_PHASE
- 可观察状态：回合=None｜刘备(HP=4/4,存活=True,装备=无)；吕布(HP=4/4,存活=True,装备=无)；马超(HP=4/4,存活=True,装备=无)；赵云(HP=4/4,存活=True,装备=无)
- 判定结果：valid=True｜flags=['OK']
  - failure_module=None｜parser_gap=False｜skill_ir_gap=False｜log_info_insufficient=False

## 32. `tag_10matches__m02:w0002`

- 决策窗口：`PLAY_PHASE_ACTION`｜phase=`PLAY`｜round=1｜line=6
- 行动者：吕布（吕布 / g011）
- 实际动作（observed_log）：`USE_CARD`｜牌=杀｜目标=赵云
  - 原始日志行：`[MATCH 02][第一轮][EVENT 004] 吕布杀赵云，赵云用杀经龙胆转化为闪，再补一张闪，满足无双的两闪要求。`
- Legal Action 匹配：**NONE**｜候选完备度=PARTIAL_OBSERVABLE_ONLY
- 合法候选（1 条，observable-only）：
  - `w0002/a000` END_PLAY_PHASE
- 可观察状态：回合=赵云｜刘备(HP=4/4,存活=True,装备=无)；吕布(HP=3/4,存活=True,装备=无)；马超(HP=4/4,存活=True,装备=无)；赵云(HP=4/4,存活=True,装备=无)
- 判定结果：valid=True｜flags=['OK']
  - failure_module=None｜parser_gap=False｜skill_ir_gap=False｜log_info_insufficient=False

## 33. `tag_10matches__m02:w0003`

- 决策窗口：`PLAY_PHASE_ACTION`｜phase=`PLAY`｜round=1｜line=7
- 行动者：马超（马超 / g020）
- 实际动作（observed_log）：`USE_CARD`｜牌=杀｜目标=赵云
  - 原始日志行：`[MATCH 02][第一轮][EVENT 005] 马超杀赵云，铁骑红色判定使其不可闪，4→3。`
- Legal Action 匹配：**NONE**｜候选完备度=PARTIAL_OBSERVABLE_ONLY
- 合法候选（2 条，observable-only）：
  - `w0003/a000` SKILL_ACTIVATE｜技能=马术
  - `w0003/a001` END_PLAY_PHASE
- 可观察状态：回合=吕布｜刘备(HP=4/4,存活=True,装备=无)；吕布(HP=3/4,存活=True,装备=无)；马超(HP=4/4,存活=True,装备=无)；赵云(HP=4/4,存活=True,装备=无)
- 判定结果：valid=True｜flags=['OK']
  - failure_module=None｜parser_gap=False｜skill_ir_gap=False｜log_info_insufficient=False

## 34. `tag_10matches__m02:w0004`

- 决策窗口：`PLAY_PHASE_ACTION`｜phase=`PLAY`｜round=2｜line=9
- 行动者：赵云（赵云 / g019）
- 实际动作（observed_log）：`USE_CARD`｜牌=杀｜目标=吕布
  - 原始日志行：`[MATCH 02][第二轮][EVENT 007] 刘备仁德补给赵云，再杀吕布；吕布闪掉。`
- Legal Action 匹配：**NONE**｜候选完备度=PARTIAL_OBSERVABLE_ONLY
- 合法候选（2 条，observable-only）：
  - `w0004/a000` SKILL_ACTIVATE｜技能=龙胆
  - `w0004/a001` END_PLAY_PHASE
- 可观察状态：回合=马超｜刘备(HP=4/4,存活=True,装备=无)；吕布(HP=2/4,存活=True,装备=无)；马超(HP=4/4,存活=True,装备=无)；赵云(HP=3/4,存活=True,装备=无)
- 判定结果：valid=True｜flags=['OK']
  - failure_module=None｜parser_gap=False｜skill_ir_gap=False｜log_info_insufficient=False

## 35. `tag_10matches__m02:w0005`

- 决策窗口：`PLAY_PHASE_ACTION`｜phase=`PLAY`｜round=2｜line=10
- 行动者：吕布（吕布 / g011）
- 实际动作（observed_log）：`USE_CARD`｜牌=决斗｜目标=刘备
  - 原始日志行：`[MATCH 02][第二轮][EVENT 008] 吕布决斗刘备，刘备一轮需打出两杀而只有一杀，受到1伤，4→3。`
- Legal Action 匹配：**NONE**｜候选完备度=PARTIAL_OBSERVABLE_ONLY
- 合法候选（1 条，observable-only）：
  - `w0005/a000` END_PLAY_PHASE
- 可观察状态：回合=赵云｜刘备(HP=4/4,存活=True,装备=无)；吕布(HP=2/4,存活=True,装备=无)；马超(HP=4/4,存活=True,装备=无)；赵云(HP=3/4,存活=True,装备=无)
- 判定结果：valid=True｜flags=['OK']
  - failure_module=None｜parser_gap=False｜skill_ir_gap=False｜log_info_insufficient=False

## 36. `tag_10matches__m02:w0006`

- 决策窗口：`PLAY_PHASE_ACTION`｜phase=`PLAY`｜round=2｜line=11
- 行动者：马超（马超 / g020）
- 实际动作（observed_log）：`USE_CARD`｜牌=杀｜目标=刘备
  - 原始日志行：`[MATCH 02][第二轮][EVENT 009] 马超杀刘备，黑色铁骑判定后获得判定牌，刘备闪掉。`
- Legal Action 匹配：**NONE**｜候选完备度=PARTIAL_OBSERVABLE_ONLY
- 合法候选（2 条，observable-only）：
  - `w0006/a000` SKILL_ACTIVATE｜技能=马术
  - `w0006/a001` END_PLAY_PHASE
- 可观察状态：回合=吕布｜刘备(HP=3/4,存活=True,装备=无)；吕布(HP=2/4,存活=True,装备=无)；马超(HP=4/4,存活=True,装备=无)；赵云(HP=3/4,存活=True,装备=无)
- 判定结果：valid=True｜flags=['OK']
  - failure_module=None｜parser_gap=False｜skill_ir_gap=False｜log_info_insufficient=False

## 37. `tag_10matches__m02:w0007`

- 决策窗口：`PLAY_PHASE_ACTION`｜phase=`PLAY`｜round=2｜line=12
- 行动者：赵云（赵云 / g019）
- 实际动作（observed_log）：`USE_CARD`｜牌=酒杀｜目标=吕布
  - 原始日志行：`[MATCH 02][第二轮][EVENT 010] 赵云酒杀吕布，吕布使用一张闪抵消；无双不会提高吕布自己响应别人杀时所需的闪数，因此未受伤。`
- Legal Action 匹配：**NONE**｜候选完备度=PARTIAL_OBSERVABLE_ONLY
- 合法候选（2 条，observable-only）：
  - `w0007/a000` SKILL_ACTIVATE｜技能=龙胆
  - `w0007/a001` END_PLAY_PHASE
- 可观察状态：回合=马超｜刘备(HP=3/4,存活=True,装备=无)；吕布(HP=2/4,存活=True,装备=无)；马超(HP=4/4,存活=True,装备=无)；赵云(HP=3/4,存活=True,装备=无)
- 判定结果：valid=True｜flags=['OK']
  - failure_module=None｜parser_gap=False｜skill_ir_gap=False｜log_info_insufficient=False

## 38. `tag_10matches__m02:w0008`

- 决策窗口：`PLAY_PHASE_ACTION`｜phase=`PLAY`｜round=3｜line=14
- 行动者：吕布（吕布 / g011）
- 实际动作（observed_log）：`USE_CARD`｜牌=杀｜目标=刘备
  - 原始日志行：`[MATCH 02][第三轮][EVENT 012] 吕布杀刘备，刘备无法凑两闪，4→3。`
- Legal Action 匹配：**NONE**｜候选完备度=PARTIAL_OBSERVABLE_ONLY
- 合法候选（1 条，observable-only）：
  - `w0008/a000` END_PLAY_PHASE
- 可观察状态：回合=赵云｜刘备(HP=4/4,存活=True,装备=无)；吕布(HP=2/4,存活=True,装备=无)；马超(HP=4/4,存活=True,装备=无)；赵云(HP=3/4,存活=True,装备=无)
- 判定结果：valid=True｜flags=['OK']
  - failure_module=None｜parser_gap=False｜skill_ir_gap=False｜log_info_insufficient=False

## 39. `tag_10matches__m02:w0009`

- 决策窗口：`PLAY_PHASE_ACTION`｜phase=`PLAY`｜round=3｜line=15
- 行动者：马超（马超 / g020）
- 实际动作（observed_log）：`USE_CARD`｜牌=杀｜目标=赵云
  - 原始日志行：`[MATCH 02][第三轮][EVENT 013] 马超杀赵云，被龙胆闪抵消。`
- Legal Action 匹配：**NONE**｜候选完备度=PARTIAL_OBSERVABLE_ONLY
- 合法候选（2 条，observable-only）：
  - `w0009/a000` SKILL_ACTIVATE｜技能=马术
  - `w0009/a001` END_PLAY_PHASE
- 可观察状态：回合=吕布｜刘备(HP=3/4,存活=True,装备=无)；吕布(HP=2/4,存活=True,装备=无)；马超(HP=4/4,存活=True,装备=无)；赵云(HP=3/4,存活=True,装备=无)
- 判定结果：valid=True｜flags=['OK']
  - failure_module=None｜parser_gap=False｜skill_ir_gap=False｜log_info_insufficient=False

## 40. `tag_10matches__m02:w0010`

- 决策窗口：`PLAY_PHASE_ACTION`｜phase=`PLAY`｜round=3｜line=16
- 行动者：赵云（赵云 / g019）
- 实际动作（observed_log）：`USE_CARD`｜牌=杀｜目标=吕布
  - 原始日志行：`[MATCH 02][第三轮][EVENT 014] 赵云杀吕布，吕布无闪，2→1。`
- Legal Action 匹配：**NONE**｜候选完备度=PARTIAL_OBSERVABLE_ONLY
- 合法候选（2 条，observable-only）：
  - `w0010/a000` SKILL_ACTIVATE｜技能=龙胆
  - `w0010/a001` END_PLAY_PHASE
- 可观察状态：回合=马超｜刘备(HP=3/4,存活=True,装备=无)；吕布(HP=2/4,存活=True,装备=无)；马超(HP=4/4,存活=True,装备=无)；赵云(HP=3/4,存活=True,装备=无)
- 判定结果：valid=True｜flags=['OK']
  - failure_module=None｜parser_gap=False｜skill_ir_gap=False｜log_info_insufficient=False

## 41. `tag_10matches__m02:w0011`

- 决策窗口：`PLAY_PHASE_ACTION`｜phase=`PLAY`｜round=4｜line=17
- 行动者：刘备（刘备 / g001）
- 实际动作（observed_log）：`USE_CARD`｜牌=杀｜目标=吕布
  - 原始日志行：`[MATCH 02][第四轮][EVENT 015] 刘备杀吕布，1→0且救援失败，吕布死亡，马超摸三张。`
- Legal Action 匹配：**NONE**｜候选完备度=PARTIAL_OBSERVABLE_ONLY
- 合法候选（1 条，observable-only）：
  - `w0011/a000` END_PLAY_PHASE
- 可观察状态：回合=赵云｜刘备(HP=3/4,存活=True,装备=无)；吕布(HP=1/4,存活=True,装备=无)；马超(HP=4/4,存活=True,装备=无)；赵云(HP=3/4,存活=True,装备=无)
- 判定结果：valid=True｜flags=['OK']
  - failure_module=None｜parser_gap=False｜skill_ir_gap=False｜log_info_insufficient=False

## 42. `tag_10matches__m02:w0012`

- 决策窗口：`PLAY_PHASE_ACTION`｜phase=`PLAY`｜round=4｜line=18
- 行动者：马超（马超 / g020）
- 实际动作（observed_log）：`USE_CARD`｜牌=酒杀｜目标=刘备
  - 原始日志行：`[MATCH 02][第四轮][EVENT 016] 马超酒杀刘备造成2伤，3→1。`
- Legal Action 匹配：**NONE**｜候选完备度=PARTIAL_OBSERVABLE_ONLY
- 合法候选（2 条，observable-only）：
  - `w0012/a000` SKILL_ACTIVATE｜技能=马术
  - `w0012/a001` END_PLAY_PHASE
- 可观察状态：回合=刘备｜刘备(HP=3/4,存活=True,装备=无)；吕布(HP=0/4,存活=False,装备=无)；马超(HP=4/4,存活=True,装备=无)；赵云(HP=3/4,存活=True,装备=无)
- 判定结果：valid=True｜flags=['OK']
  - failure_module=None｜parser_gap=False｜skill_ir_gap=False｜log_info_insufficient=False

## 43. `tag_10matches__m02:w0013`

- 决策窗口：`PLAY_PHASE_ACTION`｜phase=`PLAY`｜round=4｜line=19
- 行动者：赵云（赵云 / g019）
- 实际动作（observed_log）：`USE_CARD`｜牌=杀｜目标=马超
  - 原始日志行：`[MATCH 02][第四轮][EVENT 017] 赵云杀马超，4→3。`
- Legal Action 匹配：**NONE**｜候选完备度=PARTIAL_OBSERVABLE_ONLY
- 合法候选（2 条，observable-only）：
  - `w0013/a000` SKILL_ACTIVATE｜技能=龙胆
  - `w0013/a001` END_PLAY_PHASE
- 可观察状态：回合=马超｜刘备(HP=1/4,存活=True,装备=无)；吕布(HP=0/4,存活=False,装备=无)；马超(HP=4/4,存活=True,装备=无)；赵云(HP=3/4,存活=True,装备=无)
- 判定结果：valid=True｜flags=['OK']
  - failure_module=None｜parser_gap=False｜skill_ir_gap=False｜log_info_insufficient=False

## 44. `tag_10matches__m03:w0001`

- 决策窗口：`PLAY_PHASE_ACTION`｜phase=`PLAY`｜round=1｜line=4
- 行动者：甘宁（甘宁 / g014）
- 实际动作（observed_log）：`USE_CARD`｜牌=杀｜目标=大乔
  - 原始日志行：`[MATCH 03][第一轮][EVENT 002] 甘宁奇袭拆掉大乔一张方块手牌，再杀大乔；大乔弃牌流离，将杀转给其攻击范围内的黄月英，黄月英闪掉。`
- Legal Action 匹配：**NONE**｜候选完备度=PARTIAL_OBSERVABLE_ONLY
- 合法候选（2 条，observable-only）：
  - `w0001/a000` SKILL_ACTIVATE｜技能=奇袭
  - `w0001/a001` END_PLAY_PHASE
- 可观察状态：回合=None｜甘宁(HP=4/4,存活=True,装备=无)；大乔(HP=4/4,存活=True,装备=无)；甄姬(HP=4/4,存活=True,装备=无)；黄月英(HP=4/4,存活=True,装备=无)
- 判定结果：valid=True｜flags=['OK']
  - failure_module=None｜parser_gap=False｜skill_ir_gap=False｜log_info_insufficient=False

## 45. `tag_10matches__m03:w0002`

- 决策窗口：`PLAY_PHASE_ACTION`｜phase=`PLAY`｜round=1｜line=6
- 行动者：甄姬（甄姬 / g007）
- 实际动作（observed_log）：`USE_CARD`｜牌=杀｜目标=黄月英
  - 原始日志行：`[MATCH 03][第一轮][EVENT 004] 甄姬洛神获得两张黑牌后遇红牌停止，杀黄月英，被闪抵消。`
- Legal Action 匹配：**NONE**｜候选完备度=PARTIAL_OBSERVABLE_ONLY
- 合法候选（2 条，observable-only）：
  - `w0002/a000` SKILL_ACTIVATE｜技能=倾国
  - `w0002/a001` END_PLAY_PHASE
- 可观察状态：回合=甘宁｜甘宁(HP=4/4,存活=True,装备=无)；大乔(HP=4/4,存活=True,装备=无)；甄姬(HP=4/4,存活=True,装备=无)；黄月英(HP=4/4,存活=True,装备=无)
- 判定结果：valid=True｜flags=['OK']
  - failure_module=None｜parser_gap=False｜skill_ir_gap=False｜log_info_insufficient=False

## 46. `tag_10matches__m03:w0003`

- 决策窗口：`SKILL_ACTIVATION`｜phase=`UNKNOWN`｜round=1｜line=7
- 行动者：甘宁（甘宁 / g014）
- 实际动作（observed_log）：`SKILL_ACTIVATE`｜技能=集智
  - 原始日志行：`[MATCH 03][第一轮][EVENT 005] 黄月英用过河拆桥弃掉甘宁判定区的乐不思蜀，发动集智摸一张；再杀大乔，大乔无牌发动流离且无闪，4→3。`
- Legal Action 匹配：**UNSUPPORTED**｜候选完备度=UNAVAILABLE
- 合法候选（1 条，observable-only）：
  - `w0003/a000` UNSUPPORTED_RULE｜技能=集智
- 可观察状态：回合=甄姬｜甘宁(HP=4/4,存活=True,装备=无)；大乔(HP=4/4,存活=True,装备=无)；甄姬(HP=4/4,存活=True,装备=无)；黄月英(HP=4/4,存活=True,装备=无)
- 判定结果：valid=False｜flags=['UNSUPPORTED_RULE']
  - 原因：涉及未通过 Executable IR 的技能/虚拟牌：集智 → 该决策点不得进入训练集（§16/§17）
  - failure_module=skill_ir（Executable IR 覆盖不足）｜parser_gap=False｜skill_ir_gap=True｜log_info_insufficient=False
  - 建议修复：补写对应技能的解析模式使其产出 Executable IR（§17 真实日志驱动补规则）

## 47. `tag_10matches__m03:w0004`

- 决策窗口：`PLAY_PHASE_ACTION`｜phase=`PLAY`｜round=1｜line=7
- 行动者：甘宁（甘宁 / g014）
- 实际动作（observed_log）：`USE_CARD`｜牌=杀｜目标=大乔
  - 原始日志行：`[MATCH 03][第一轮][EVENT 005] 黄月英用过河拆桥弃掉甘宁判定区的乐不思蜀，发动集智摸一张；再杀大乔，大乔无牌发动流离且无闪，4→3。`
- Legal Action 匹配：**NONE**｜候选完备度=PARTIAL_OBSERVABLE_ONLY
- 合法候选（2 条，observable-only）：
  - `w0004/a000` SKILL_ACTIVATE｜技能=奇袭
  - `w0004/a001` END_PLAY_PHASE
- 可观察状态：回合=甄姬｜甘宁(HP=4/4,存活=True,装备=无)；大乔(HP=4/4,存活=True,装备=无)；甄姬(HP=4/4,存活=True,装备=无)；黄月英(HP=4/4,存活=True,装备=无)
- 判定结果：valid=True｜flags=['OK']
  - failure_module=None｜parser_gap=False｜skill_ir_gap=False｜log_info_insufficient=False

## 48. `tag_10matches__m03:w0005`

- 决策窗口：`SKILL_ACTIVATION`｜phase=`UNKNOWN`｜round=1｜line=7
- 行动者：大乔（大乔 / g004）
- 实际动作（observed_log）：`SKILL_ACTIVATE`｜技能=流离
  - 原始日志行：`[MATCH 03][第一轮][EVENT 005] 黄月英用过河拆桥弃掉甘宁判定区的乐不思蜀，发动集智摸一张；再杀大乔，大乔无牌发动流离且无闪，4→3。`
- Legal Action 匹配：**UNSUPPORTED**｜候选完备度=UNAVAILABLE
- 合法候选（1 条，observable-only）：
  - `w0005/a000` UNSUPPORTED_RULE｜技能=流离
- 可观察状态：回合=甄姬｜甘宁(HP=4/4,存活=True,装备=无)；大乔(HP=4/4,存活=True,装备=无)；甄姬(HP=4/4,存活=True,装备=无)；黄月英(HP=4/4,存活=True,装备=无)
- 判定结果：valid=False｜flags=['UNSUPPORTED_RULE']
  - 原因：涉及未通过 Executable IR 的技能/虚拟牌：流离 → 该决策点不得进入训练集（§16/§17）
  - failure_module=skill_ir（Executable IR 覆盖不足）｜parser_gap=False｜skill_ir_gap=True｜log_info_insufficient=False
  - 建议修复：补写对应技能的解析模式使其产出 Executable IR（§17 真实日志驱动补规则）

## 49. `tag_10matches__m03:w0006`

- 决策窗口：`PLAY_PHASE_ACTION`｜phase=`PLAY`｜round=2｜line=8
- 行动者：甘宁（甘宁 / g014）
- 实际动作（observed_log）：`USE_CARD`｜牌=杀｜目标=大乔
  - 原始日志行：`[MATCH 03][第二轮][EVENT 006] 甘宁奇袭拆大乔防御，再杀大乔，3→2。`
- Legal Action 匹配：**NONE**｜候选完备度=PARTIAL_OBSERVABLE_ONLY
- 合法候选（2 条，observable-only）：
  - `w0006/a000` SKILL_ACTIVATE｜技能=奇袭
  - `w0006/a001` END_PLAY_PHASE
- 可观察状态：回合=大乔｜甘宁(HP=4/4,存活=True,装备=无)；大乔(HP=3/4,存活=True,装备=无)；甄姬(HP=4/4,存活=True,装备=无)；黄月英(HP=4/4,存活=True,装备=无)
- 判定结果：valid=True｜flags=['OK']
  - failure_module=None｜parser_gap=False｜skill_ir_gap=False｜log_info_insufficient=False

## 50. `tag_10matches__m03:w0007`

- 决策窗口：`PLAY_PHASE_ACTION`｜phase=`PLAY`｜round=2｜line=9
- 行动者：大乔（大乔 / g004）
- 实际动作（observed_log）：`USE_CARD`｜牌=杀｜目标=甘宁
  - 原始日志行：`[MATCH 03][第二轮][EVENT 007] 大乔杀甘宁，4→3；甄姬杀黄月英，4→3。`
- Legal Action 匹配：**NONE**｜候选完备度=PARTIAL_OBSERVABLE_ONLY
- 合法候选（2 条，observable-only）：
  - `w0007/a000` SKILL_ACTIVATE｜技能=国色
  - `w0007/a001` END_PLAY_PHASE
- 可观察状态：回合=甘宁｜甘宁(HP=4/4,存活=True,装备=无)；大乔(HP=2/4,存活=True,装备=无)；甄姬(HP=4/4,存活=True,装备=无)；黄月英(HP=4/4,存活=True,装备=无)
- 判定结果：valid=True｜flags=['OK']
  - failure_module=None｜parser_gap=False｜skill_ir_gap=False｜log_info_insufficient=False

## 51. `tag_10matches__m03:w0008`

- 决策窗口：`PLAY_PHASE_ACTION`｜phase=`PLAY`｜round=2｜line=9
- 行动者：甄姬（甄姬 / g007）
- 实际动作（observed_log）：`USE_CARD`｜牌=杀｜目标=黄月英
  - 原始日志行：`[MATCH 03][第二轮][EVENT 007] 大乔杀甘宁，4→3；甄姬杀黄月英，4→3。`
- Legal Action 匹配：**NONE**｜候选完备度=PARTIAL_OBSERVABLE_ONLY
- 合法候选（2 条，observable-only）：
  - `w0008/a000` SKILL_ACTIVATE｜技能=倾国
  - `w0008/a001` END_PLAY_PHASE
- 可观察状态：回合=甘宁｜甘宁(HP=4/4,存活=True,装备=无)；大乔(HP=2/4,存活=True,装备=无)；甄姬(HP=4/4,存活=True,装备=无)；黄月英(HP=4/4,存活=True,装备=无)
- 判定结果：valid=True｜flags=['OK']
  - failure_module=None｜parser_gap=False｜skill_ir_gap=False｜log_info_insufficient=False

## 52. `tag_10matches__m03:w0009`

- 决策窗口：`PLAY_PHASE_ACTION`｜phase=`PLAY`｜round=2｜line=10
- 行动者：黄月英（黄月英 / g008）
- 实际动作（observed_log）：`USE_CARD`｜牌=杀｜目标=大乔
  - 原始日志行：`[MATCH 03][第二轮][EVENT 008] 黄月英用普通锦囊过牌，每张使用时各发动一次集智；随后杀大乔，2→1。`
- Legal Action 匹配：**NONE**｜候选完备度=PARTIAL_OBSERVABLE_ONLY
- 合法候选（2 条，observable-only）：
  - `w0009/a000` SKILL_ACTIVATE｜技能=奇才
  - `w0009/a001` END_PLAY_PHASE
- 可观察状态：回合=甄姬｜甘宁(HP=3/4,存活=True,装备=无)；大乔(HP=2/4,存活=True,装备=无)；甄姬(HP=4/4,存活=True,装备=无)；黄月英(HP=3/4,存活=True,装备=无)
- 判定结果：valid=True｜flags=['OK']
  - failure_module=None｜parser_gap=False｜skill_ir_gap=False｜log_info_insufficient=False

## 53. `tag_10matches__m03:w0010`

- 决策窗口：`PLAY_PHASE_ACTION`｜phase=`PLAY`｜round=3｜line=11
- 行动者：甘宁（甘宁 / g014）
- 实际动作（observed_log）：`USE_CARD`｜牌=杀｜目标=大乔
  - 原始日志行：`[MATCH 03][第三轮][EVENT 009] 甘宁杀大乔，大乔没有可弃牌、闪或救援，1→0死亡，甄姬摸三张。`
- Legal Action 匹配：**NONE**｜候选完备度=PARTIAL_OBSERVABLE_ONLY
- 合法候选（2 条，observable-only）：
  - `w0010/a000` SKILL_ACTIVATE｜技能=奇袭
  - `w0010/a001` END_PLAY_PHASE
- 可观察状态：回合=黄月英｜甘宁(HP=3/4,存活=True,装备=无)；大乔(HP=1/4,存活=True,装备=无)；甄姬(HP=4/4,存活=True,装备=无)；黄月英(HP=3/4,存活=True,装备=无)
- 判定结果：valid=True｜flags=['OK']
  - failure_module=None｜parser_gap=False｜skill_ir_gap=False｜log_info_insufficient=False

## 54. `tag_10matches__m03:w0011`

- 决策窗口：`PLAY_PHASE_ACTION`｜phase=`PLAY`｜round=3｜line=12
- 行动者：甄姬（甄姬 / g007）
- 实际动作（observed_log）：`USE_CARD`｜牌=杀｜目标=甘宁
  - 原始日志行：`[MATCH 03][第三轮][EVENT 010] 甄姬杀甘宁，被闪抵消。`
- Legal Action 匹配：**NONE**｜候选完备度=PARTIAL_OBSERVABLE_ONLY
- 合法候选（2 条，observable-only）：
  - `w0011/a000` SKILL_ACTIVATE｜技能=倾国
  - `w0011/a001` END_PLAY_PHASE
- 可观察状态：回合=甘宁｜甘宁(HP=3/4,存活=True,装备=无)；大乔(HP=0/4,存活=False,装备=无)；甄姬(HP=4/4,存活=True,装备=无)；黄月英(HP=3/4,存活=True,装备=无)
- 判定结果：valid=True｜flags=['OK']
  - failure_module=None｜parser_gap=False｜skill_ir_gap=False｜log_info_insufficient=False

## 55. `tag_10matches__m03:w0012`

- 决策窗口：`PLAY_PHASE_ACTION`｜phase=`PLAY`｜round=3｜line=13
- 行动者：黄月英（黄月英 / g008）
- 实际动作（observed_log）：`USE_CARD`｜牌=杀｜目标=甄姬
  - 原始日志行：`[MATCH 03][第三轮][EVENT 011] 黄月英杀甄姬，甄姬倾国以黑色手牌当闪抵消。`
- Legal Action 匹配：**NONE**｜候选完备度=PARTIAL_OBSERVABLE_ONLY
- 合法候选（2 条，observable-only）：
  - `w0012/a000` SKILL_ACTIVATE｜技能=奇才
  - `w0012/a001` END_PLAY_PHASE
- 可观察状态：回合=甄姬｜甘宁(HP=3/4,存活=True,装备=无)；大乔(HP=0/4,存活=False,装备=无)；甄姬(HP=4/4,存活=True,装备=无)；黄月英(HP=3/4,存活=True,装备=无)
- 判定结果：valid=True｜flags=['OK']
  - failure_module=None｜parser_gap=False｜skill_ir_gap=False｜log_info_insufficient=False

## 56. `tag_10matches__m04:w0001`

- 决策窗口：`PLAY_PHASE_ACTION`｜phase=`PLAY`｜round=1｜line=4
- 行动者：郭嘉（郭嘉 / g025）
- 实际动作（observed_log）：`USE_CARD`｜牌=杀｜目标=许褚
  - 原始日志行：`[MATCH 04][第一轮][EVENT 002] 郭嘉杀许褚，4→3。`
- Legal Action 匹配：**NONE**｜候选完备度=PARTIAL_OBSERVABLE_ONLY
- 合法候选（1 条，observable-only）：
  - `w0001/a000` END_PLAY_PHASE
- 可观察状态：回合=None｜郭嘉(HP=4/4,存活=True,装备=无)；夏侯惇(HP=4/4,存活=True,装备=无)；许褚(HP=4/4,存活=True,装备=无)；华佗(HP=4/4,存活=True,装备=无)
- 判定结果：valid=True｜flags=['OK']
  - failure_module=None｜parser_gap=False｜skill_ir_gap=False｜log_info_insufficient=False

## 57. `tag_10matches__m04:w0002`

- 决策窗口：`PLAY_PHASE_ACTION`｜phase=`PLAY`｜round=1｜line=5
- 行动者：夏侯惇（夏侯惇 / g013）
- 实际动作（observed_log）：`USE_CARD`｜牌=杀｜目标=郭嘉
  - 原始日志行：`[MATCH 04][第一轮][EVENT 003] 夏侯惇杀郭嘉，郭嘉不出闪受1伤，4→3，遗计看两张并交给华佗。`
- Legal Action 匹配：**NONE**｜候选完备度=PARTIAL_OBSERVABLE_ONLY
- 合法候选（1 条，observable-only）：
  - `w0002/a000` END_PLAY_PHASE
- 可观察状态：回合=郭嘉｜郭嘉(HP=4/4,存活=True,装备=无)；夏侯惇(HP=4/4,存活=True,装备=无)；许褚(HP=3/4,存活=True,装备=无)；华佗(HP=4/4,存活=True,装备=无)
- 判定结果：valid=True｜flags=['OK']
  - failure_module=None｜parser_gap=False｜skill_ir_gap=False｜log_info_insufficient=False

## 58. `tag_10matches__m04:w0003`

- 决策窗口：`PLAY_PHASE_ACTION`｜phase=`PLAY`｜round=1｜line=6
- 行动者：许褚（许褚 / g015）
- 实际动作（observed_log）：`USE_CARD`｜牌=杀｜目标=郭嘉
  - 原始日志行：`[MATCH 04][第一轮][EVENT 004] 许褚杀郭嘉，命中时弃牌发动裸衣，造成2伤，3→1；郭嘉按每1伤处理两次遗计。`
- Legal Action 匹配：**NONE**｜候选完备度=PARTIAL_OBSERVABLE_ONLY
- 合法候选（1 条，observable-only）：
  - `w0003/a000` END_PLAY_PHASE
- 可观察状态：回合=夏侯惇｜郭嘉(HP=3/4,存活=True,装备=无)；夏侯惇(HP=4/4,存活=True,装备=无)；许褚(HP=3/4,存活=True,装备=无)；华佗(HP=4/4,存活=True,装备=无)
- 判定结果：valid=True｜flags=['OK']
  - failure_module=None｜parser_gap=False｜skill_ir_gap=False｜log_info_insufficient=False

## 59. `tag_10matches__m04:w0004`

- 决策窗口：`SKILL_ACTIVATION`｜phase=`UNKNOWN`｜round=1｜line=6
- 行动者：郭嘉（郭嘉 / g025）
- 实际动作（observed_log）：`SKILL_ACTIVATE`｜技能=裸衣
  - 原始日志行：`[MATCH 04][第一轮][EVENT 004] 许褚杀郭嘉，命中时弃牌发动裸衣，造成2伤，3→1；郭嘉按每1伤处理两次遗计。`
- Legal Action 匹配：**UNSUPPORTED**｜候选完备度=UNAVAILABLE
- 合法候选（1 条，observable-only）：
  - `w0004/a000` UNSUPPORTED_RULE｜技能=裸衣
- 可观察状态：回合=夏侯惇｜郭嘉(HP=3/4,存活=True,装备=无)；夏侯惇(HP=4/4,存活=True,装备=无)；许褚(HP=3/4,存活=True,装备=无)；华佗(HP=4/4,存活=True,装备=无)
- 判定结果：valid=False｜flags=['UNSUPPORTED_RULE']
  - 原因：涉及未通过 Executable IR 的技能/虚拟牌：裸衣 → 该决策点不得进入训练集（§16/§17）
  - failure_module=skill_ir（Executable IR 覆盖不足）｜parser_gap=False｜skill_ir_gap=True｜log_info_insufficient=False
  - 建议修复：补写对应技能的解析模式使其产出 Executable IR（§17 真实日志驱动补规则）

## 60. `tag_10matches__m04:w0005`

- 决策窗口：`PLAY_PHASE_ACTION`｜phase=`PLAY`｜round=1｜line=7
- 行动者：郭嘉（郭嘉 / g025）
- 实际动作（observed_log）：`USE_CARD`｜牌=杀｜目标=许褚
  - 原始日志行：`[MATCH 04][第一轮][EVENT 005] 华佗青囊弃一手牌令郭嘉1→2，再杀许褚，3→2。`
- Legal Action 匹配：**NONE**｜候选完备度=PARTIAL_OBSERVABLE_ONLY
- 合法候选（1 条，observable-only）：
  - `w0005/a000` END_PLAY_PHASE
- 可观察状态：回合=郭嘉｜郭嘉(HP=1/4,存活=True,装备=无)；夏侯惇(HP=4/4,存活=True,装备=无)；许褚(HP=3/4,存活=True,装备=无)；华佗(HP=4/4,存活=True,装备=无)
- 判定结果：valid=True｜flags=['OK']
  - failure_module=None｜parser_gap=False｜skill_ir_gap=False｜log_info_insufficient=False

## 61. `tag_10matches__m04:w0006`

- 决策窗口：`PLAY_PHASE_ACTION`｜phase=`PLAY`｜round=2｜line=8
- 行动者：郭嘉（郭嘉 / g025）
- 实际动作（observed_log）：`USE_CARD`｜牌=杀｜目标=许褚
  - 原始日志行：`[MATCH 04][第二轮][EVENT 006] 郭嘉用桃，2→3，杀许褚，被闪抵消。`
- Legal Action 匹配：**NONE**｜候选完备度=PARTIAL_OBSERVABLE_ONLY
- 合法候选（1 条，observable-only）：
  - `w0006/a000` END_PLAY_PHASE
- 可观察状态：回合=郭嘉｜郭嘉(HP=2/4,存活=True,装备=无)；夏侯惇(HP=4/4,存活=True,装备=无)；许褚(HP=2/4,存活=True,装备=无)；华佗(HP=4/4,存活=True,装备=无)
- 判定结果：valid=True｜flags=['OK']
  - failure_module=None｜parser_gap=False｜skill_ir_gap=False｜log_info_insufficient=False

## 62. `tag_10matches__m04:w0007`

- 决策窗口：`PLAY_PHASE_ACTION`｜phase=`PLAY`｜round=2｜line=9
- 行动者：夏侯惇（夏侯惇 / g013）
- 实际动作（observed_log）：`USE_CARD`｜牌=杀｜目标=郭嘉
  - 原始日志行：`[MATCH 04][第二轮][EVENT 007] 夏侯惇杀郭嘉，被闪抵消。`
- Legal Action 匹配：**NONE**｜候选完备度=PARTIAL_OBSERVABLE_ONLY
- 合法候选（1 条，observable-only）：
  - `w0007/a000` END_PLAY_PHASE
- 可观察状态：回合=郭嘉｜郭嘉(HP=3/4,存活=True,装备=无)；夏侯惇(HP=4/4,存活=True,装备=无)；许褚(HP=2/4,存活=True,装备=无)；华佗(HP=4/4,存活=True,装备=无)
- 判定结果：valid=True｜flags=['OK']
  - failure_module=None｜parser_gap=False｜skill_ir_gap=False｜log_info_insufficient=False

## 63. `tag_10matches__m04:w0008`

- 决策窗口：`PLAY_PHASE_ACTION`｜phase=`PLAY`｜round=2｜line=10
- 行动者：许褚（许褚 / g015）
- 实际动作（observed_log）：`USE_CARD`｜牌=酒杀｜目标=郭嘉
  - 原始日志行：`[MATCH 04][第二轮][EVENT 008] 许褚酒杀郭嘉，再弃一牌裸衣，总计3伤，郭嘉3→0进入濒死；华佗回合外急救红牌当桃，使其0→1，郭嘉存活并处理受伤后的遗计。`
- Legal Action 匹配：**NONE**｜候选完备度=PARTIAL_OBSERVABLE_ONLY
- 合法候选（1 条，observable-only）：
  - `w0008/a000` END_PLAY_PHASE
- 可观察状态：回合=夏侯惇｜郭嘉(HP=3/4,存活=True,装备=无)；夏侯惇(HP=4/4,存活=True,装备=无)；许褚(HP=2/4,存活=True,装备=无)；华佗(HP=4/4,存活=True,装备=无)
- 判定结果：valid=True｜flags=['OK']
  - failure_module=None｜parser_gap=False｜skill_ir_gap=False｜log_info_insufficient=False

## 64. `tag_10matches__m04:w0009`

- 决策窗口：`PLAY_PHASE_ACTION`｜phase=`PLAY`｜round=2｜line=11
- 行动者：郭嘉（郭嘉 / g025）
- 实际动作（observed_log）：`USE_CARD`｜牌=杀｜目标=许褚
  - 原始日志行：`[MATCH 04][第二轮][EVENT 009] 华佗青囊令郭嘉1→2，再杀许褚，2→1。`
- Legal Action 匹配：**NONE**｜候选完备度=PARTIAL_OBSERVABLE_ONLY
- 合法候选（1 条，observable-only）：
  - `w0009/a000` END_PLAY_PHASE
- 可观察状态：回合=许褚｜郭嘉(HP=0/4,存活=True,装备=无)；夏侯惇(HP=4/4,存活=True,装备=无)；许褚(HP=2/4,存活=True,装备=无)；华佗(HP=1/4,存活=True,装备=无)
- 判定结果：valid=True｜flags=['OK']
  - failure_module=None｜parser_gap=False｜skill_ir_gap=False｜log_info_insufficient=False

## 65. `tag_10matches__m04:w0010`

- 决策窗口：`PLAY_PHASE_ACTION`｜phase=`PLAY`｜round=3｜line=12
- 行动者：郭嘉（郭嘉 / g025）
- 实际动作（observed_log）：`USE_CARD`｜牌=杀｜目标=许褚
  - 原始日志行：`[MATCH 04][第三轮][EVENT 010] 郭嘉杀许褚，1→0，救援失败，许褚死亡，夏侯惇摸三张。`
- Legal Action 匹配：**NONE**｜候选完备度=PARTIAL_OBSERVABLE_ONLY
- 合法候选（1 条，observable-only）：
  - `w0010/a000` END_PLAY_PHASE
- 可观察状态：回合=郭嘉｜郭嘉(HP=2/4,存活=True,装备=无)；夏侯惇(HP=4/4,存活=True,装备=无)；许褚(HP=1/4,存活=True,装备=无)；华佗(HP=1/4,存活=True,装备=无)
- 判定结果：valid=True｜flags=['OK']
  - failure_module=None｜parser_gap=False｜skill_ir_gap=False｜log_info_insufficient=False

## 66. `tag_10matches__m04:w0011`

- 决策窗口：`PLAY_PHASE_ACTION`｜phase=`PLAY`｜round=3｜line=13
- 行动者：夏侯惇（夏侯惇 / g013）
- 实际动作（observed_log）：`USE_CARD`｜牌=杀｜目标=华佗
  - 原始日志行：`[MATCH 04][第三轮][EVENT 011] 夏侯惇杀华佗，华佗闪掉。`
- Legal Action 匹配：**NONE**｜候选完备度=PARTIAL_OBSERVABLE_ONLY
- 合法候选（1 条，observable-only）：
  - `w0011/a000` END_PLAY_PHASE
- 可观察状态：回合=郭嘉｜郭嘉(HP=2/4,存活=True,装备=无)；夏侯惇(HP=4/4,存活=True,装备=无)；许褚(HP=0/4,存活=False,装备=无)；华佗(HP=1/4,存活=True,装备=无)
- 判定结果：valid=True｜flags=['OK']
  - failure_module=None｜parser_gap=False｜skill_ir_gap=False｜log_info_insufficient=False

## 67. `tag_10matches__m04:w0012`

- 决策窗口：`PLAY_PHASE_ACTION`｜phase=`PLAY`｜round=3｜line=14
- 行动者：郭嘉（郭嘉 / g025）
- 实际动作（observed_log）：`USE_CARD`｜牌=杀｜目标=夏侯惇
  - 原始日志行：`[MATCH 04][第三轮][EVENT 012] 华佗青囊令郭嘉2→3，再杀夏侯惇，4→3；刚烈判定红桃，不产生后续惩罚。`
- Legal Action 匹配：**NONE**｜候选完备度=PARTIAL_OBSERVABLE_ONLY
- 合法候选（1 条，observable-only）：
  - `w0012/a000` END_PLAY_PHASE
- 可观察状态：回合=夏侯惇｜郭嘉(HP=2/4,存活=True,装备=无)；夏侯惇(HP=4/4,存活=True,装备=无)；许褚(HP=0/4,存活=False,装备=无)；华佗(HP=1/4,存活=True,装备=无)
- 判定结果：valid=True｜flags=['OK']
  - failure_module=None｜parser_gap=False｜skill_ir_gap=False｜log_info_insufficient=False

## 68. `tag_10matches__m04:w0013`

- 决策窗口：`PLAY_PHASE_ACTION`｜phase=`PLAY`｜round=4｜line=15
- 行动者：郭嘉（郭嘉 / g025）
- 实际动作（observed_log）：`USE_CARD`｜牌=杀｜目标=夏侯惇
  - 原始日志行：`[MATCH 04][第四轮][EVENT 013] 郭嘉杀夏侯惇，3→2；刚烈判定非红桃，郭嘉选择弃两张手牌。`
- Legal Action 匹配：**NONE**｜候选完备度=PARTIAL_OBSERVABLE_ONLY
- 合法候选（1 条，observable-only）：
  - `w0013/a000` END_PLAY_PHASE
- 可观察状态：回合=郭嘉｜郭嘉(HP=3/4,存活=True,装备=无)；夏侯惇(HP=3/4,存活=True,装备=无)；许褚(HP=0/4,存活=False,装备=无)；华佗(HP=1/4,存活=True,装备=无)
- 判定结果：valid=True｜flags=['OK']
  - failure_module=None｜parser_gap=False｜skill_ir_gap=False｜log_info_insufficient=False

## 69. `tag_10matches__m04:w0014`

- 决策窗口：`PLAY_PHASE_ACTION`｜phase=`PLAY`｜round=4｜line=16
- 行动者：夏侯惇（夏侯惇 / g013）
- 实际动作（observed_log）：`USE_CARD`｜牌=杀｜目标=郭嘉
  - 原始日志行：`[MATCH 04][第四轮][EVENT 014] 夏侯惇杀郭嘉，3→2并发动遗计。`
- Legal Action 匹配：**NONE**｜候选完备度=PARTIAL_OBSERVABLE_ONLY
- 合法候选（1 条，observable-only）：
  - `w0014/a000` END_PLAY_PHASE
- 可观察状态：回合=郭嘉｜郭嘉(HP=3/4,存活=True,装备=无)；夏侯惇(HP=2/4,存活=True,装备=无)；许褚(HP=0/4,存活=False,装备=无)；华佗(HP=1/4,存活=True,装备=无)
- 判定结果：valid=True｜flags=['OK']
  - failure_module=None｜parser_gap=False｜skill_ir_gap=False｜log_info_insufficient=False

## 70. `tag_10matches__m04:w0015`

- 决策窗口：`SKILL_ACTIVATION`｜phase=`UNKNOWN`｜round=4｜line=16
- 行动者：郭嘉（郭嘉 / g025）
- 实际动作（observed_log）：`SKILL_ACTIVATE`｜技能=遗计
  - 原始日志行：`[MATCH 04][第四轮][EVENT 014] 夏侯惇杀郭嘉，3→2并发动遗计。`
- Legal Action 匹配：**UNSUPPORTED**｜候选完备度=UNAVAILABLE
- 合法候选（1 条，observable-only）：
  - `w0015/a000` UNSUPPORTED_RULE｜技能=遗计
- 可观察状态：回合=郭嘉｜郭嘉(HP=3/4,存活=True,装备=无)；夏侯惇(HP=2/4,存活=True,装备=无)；许褚(HP=0/4,存活=False,装备=无)；华佗(HP=1/4,存活=True,装备=无)
- 判定结果：valid=False｜flags=['UNSUPPORTED_RULE']
  - 原因：涉及未通过 Executable IR 的技能/虚拟牌：遗计 → 该决策点不得进入训练集（§16/§17）
  - failure_module=skill_ir（Executable IR 覆盖不足）｜parser_gap=False｜skill_ir_gap=True｜log_info_insufficient=False
  - 建议修复：补写对应技能的解析模式使其产出 Executable IR（§17 真实日志驱动补规则）

## 71. `tag_10matches__m04:w0016`

- 决策窗口：`PLAY_PHASE_ACTION`｜phase=`PLAY`｜round=4｜line=17
- 行动者：郭嘉（郭嘉 / g025）
- 实际动作（observed_log）：`USE_CARD`｜牌=杀｜目标=夏侯惇
  - 原始日志行：`[MATCH 04][第四轮][EVENT 015] 华佗青囊令郭嘉2→3，杀夏侯惇，2→1；刚烈非红桃，华佗弃两张手牌。`
- Legal Action 匹配：**NONE**｜候选完备度=PARTIAL_OBSERVABLE_ONLY
- 合法候选（1 条，observable-only）：
  - `w0016/a000` END_PLAY_PHASE
- 可观察状态：回合=郭嘉｜郭嘉(HP=2/4,存活=True,装备=无)；夏侯惇(HP=2/4,存活=True,装备=无)；许褚(HP=0/4,存活=False,装备=无)；华佗(HP=1/4,存活=True,装备=无)
- 判定结果：valid=True｜flags=['OK']
  - failure_module=None｜parser_gap=False｜skill_ir_gap=False｜log_info_insufficient=False

## 72. `tag_10matches__m04:w0017`

- 决策窗口：`PLAY_PHASE_ACTION`｜phase=`PLAY`｜round=5｜line=18
- 行动者：郭嘉（郭嘉 / g025）
- 实际动作（observed_log）：`USE_CARD`｜牌=杀｜目标=夏侯惇
  - 原始日志行：`[MATCH 04][第五轮][EVENT 016] 郭嘉杀夏侯惇，1→0，救援失败死亡。`
- Legal Action 匹配：**NONE**｜候选完备度=PARTIAL_OBSERVABLE_ONLY
- 合法候选（1 条，observable-only）：
  - `w0017/a000` END_PLAY_PHASE
- 可观察状态：回合=郭嘉｜郭嘉(HP=3/4,存活=True,装备=无)；夏侯惇(HP=1/4,存活=True,装备=无)；许褚(HP=0/4,存活=False,装备=无)；华佗(HP=1/4,存活=True,装备=无)
- 判定结果：valid=True｜flags=['OK']
  - failure_module=None｜parser_gap=False｜skill_ir_gap=False｜log_info_insufficient=False

## 73. `tag_10matches__m05:w0001`

- 决策窗口：`PLAY_PHASE_ACTION`｜phase=`PLAY`｜round=1｜line=5
- 行动者：司马懿（司马懿 / g022）
- 实际动作（observed_log）：`USE_CARD`｜牌=杀｜目标=华雄
  - 原始日志行：`[MATCH 05][第一轮][EVENT 003] 司马懿对华雄使用红色杀，耀武令华雄不可响应，4→3。`
- Legal Action 匹配：**NONE**｜候选完备度=PARTIAL_OBSERVABLE_ONLY
- 合法候选（1 条，observable-only）：
  - `w0001/a000` END_PLAY_PHASE
- 可观察状态：回合=None｜司马懿(HP=4/4,存活=True,装备=无)；周瑜(HP=4/4,存活=True,装备=无)；华雄(HP=4/4,存活=True,装备=无)；孙尚香(HP=4/4,存活=True,装备=无)
- 判定结果：valid=True｜flags=['OK']
  - failure_module=None｜parser_gap=False｜skill_ir_gap=False｜log_info_insufficient=False

## 74. `tag_10matches__m05:w0002`

- 决策窗口：`PLAY_PHASE_ACTION`｜phase=`PLAY`｜round=1｜line=7
- 行动者：华雄（华雄 / g010）
- 实际动作（observed_log）：`USE_CARD`｜牌=杀｜目标=孙尚香
  - 原始日志行：`[MATCH 05][第一轮][EVENT 005] 华雄杀孙尚香，被闪抵消。`
- Legal Action 匹配：**NONE**｜候选完备度=PARTIAL_OBSERVABLE_ONLY
- 合法候选（1 条，observable-only）：
  - `w0002/a000` END_PLAY_PHASE
- 可观察状态：回合=司马懿｜司马懿(HP=3/4,存活=True,装备=无)；周瑜(HP=4/4,存活=True,装备=无)；华雄(HP=3/4,存活=True,装备=无)；孙尚香(HP=4/4,存活=True,装备=无)
- 判定结果：valid=True｜flags=['OK']
  - failure_module=None｜parser_gap=False｜skill_ir_gap=False｜log_info_insufficient=False

## 75. `tag_10matches__m05:w0003`

- 决策窗口：`PLAY_PHASE_ACTION`｜phase=`PLAY`｜round=1｜line=8
- 行动者：司马懿（司马懿 / g022）
- 实际动作（observed_log）：`USE_CARD`｜牌=杀｜目标=华雄
  - 原始日志行：`[MATCH 05][第一轮][EVENT 006] 孙尚香先装备一把武器，再使用另一把武器替换，旧武器离开装备区触发枭姬摸两张；结姻弃一牌选男性队友司马懿，各摸一张；随后红色杀华雄，3→2且其不可响应。`
- Legal Action 匹配：**NONE**｜候选完备度=PARTIAL_OBSERVABLE_ONLY
- 合法候选（1 条，observable-only）：
  - `w0003/a000` END_PLAY_PHASE
- 可观察状态：回合=华雄｜司马懿(HP=3/4,存活=True,装备=无)；周瑜(HP=4/4,存活=True,装备=无)；华雄(HP=3/4,存活=True,装备=无)；孙尚香(HP=4/4,存活=True,装备=无)
- 判定结果：valid=True｜flags=['OK']
  - failure_module=None｜parser_gap=False｜skill_ir_gap=False｜log_info_insufficient=False

## 76. `tag_10matches__m05:w0004`

- 决策窗口：`PLAY_PHASE_ACTION`｜phase=`PLAY`｜round=2｜line=9
- 行动者：司马懿（司马懿 / g022）
- 实际动作（observed_log）：`USE_CARD`｜牌=杀｜目标=华雄
  - 原始日志行：`[MATCH 05][第二轮][EVENT 007] 司马懿红色杀华雄，2→1。`
- Legal Action 匹配：**NONE**｜候选完备度=PARTIAL_OBSERVABLE_ONLY
- 合法候选（1 条，observable-only）：
  - `w0004/a000` END_PLAY_PHASE
- 可观察状态：回合=司马懿｜司马懿(HP=3/4,存活=True,装备=无)；周瑜(HP=4/4,存活=True,装备=无)；华雄(HP=2/4,存活=True,装备=无)；孙尚香(HP=4/4,存活=True,装备=一把武器、区触发枭姬摸两张)
- 判定结果：valid=True｜flags=['OK']
  - failure_module=None｜parser_gap=False｜skill_ir_gap=False｜log_info_insufficient=False

## 77. `tag_10matches__m05:w0005`

- 决策窗口：`PLAY_PHASE_ACTION`｜phase=`PLAY`｜round=2｜line=10
- 行动者：周瑜（周瑜 / g024）
- 实际动作（observed_log）：`USE_CARD`｜牌=杀｜目标=司马懿
  - 原始日志行：`[MATCH 05][第二轮][EVENT 008] 周瑜杀司马懿，被闪抵消；本轮反间猜对，不造成伤害。`
- Legal Action 匹配：**NONE**｜候选完备度=PARTIAL_OBSERVABLE_ONLY
- 合法候选（2 条，observable-only）：
  - `w0005/a000` SKILL_ACTIVATE｜技能=英姿
  - `w0005/a001` END_PLAY_PHASE
- 可观察状态：回合=司马懿｜司马懿(HP=3/4,存活=True,装备=无)；周瑜(HP=4/4,存活=True,装备=无)；华雄(HP=1/4,存活=True,装备=无)；孙尚香(HP=4/4,存活=True,装备=一把武器、区触发枭姬摸两张)
- 判定结果：valid=True｜flags=['OK']
  - failure_module=None｜parser_gap=False｜skill_ir_gap=False｜log_info_insufficient=False

## 78. `tag_10matches__m05:w0006`

- 决策窗口：`PLAY_PHASE_ACTION`｜phase=`PLAY`｜round=2｜line=11
- 行动者：华雄（华雄 / g010）
- 实际动作（observed_log）：`USE_CARD`｜牌=杀｜目标=孙尚香
  - 原始日志行：`[MATCH 05][第二轮][EVENT 009] 华雄杀孙尚香，4→3。`
- Legal Action 匹配：**NONE**｜候选完备度=PARTIAL_OBSERVABLE_ONLY
- 合法候选（1 条，observable-only）：
  - `w0006/a000` END_PLAY_PHASE
- 可观察状态：回合=周瑜｜司马懿(HP=3/4,存活=True,装备=无)；周瑜(HP=4/4,存活=True,装备=无)；华雄(HP=1/4,存活=True,装备=无)；孙尚香(HP=4/4,存活=True,装备=一把武器、区触发枭姬摸两张)
- 判定结果：valid=True｜flags=['OK']
  - failure_module=None｜parser_gap=False｜skill_ir_gap=False｜log_info_insufficient=False

## 79. `tag_10matches__m05:w0007`

- 决策窗口：`PLAY_PHASE_ACTION`｜phase=`PLAY`｜round=2｜line=12
- 行动者：孙尚香（孙尚香 / g005）
- 实际动作（observed_log）：`USE_CARD`｜牌=杀｜目标=华雄
  - 原始日志行：`[MATCH 05][第二轮][EVENT 010] 孙尚香结姻补牌，再红色杀华雄，1→0，救援失败，周瑜摸三张。`
- Legal Action 匹配：**NONE**｜候选完备度=PARTIAL_OBSERVABLE_ONLY
- 合法候选（1 条，observable-only）：
  - `w0007/a000` END_PLAY_PHASE
- 可观察状态：回合=华雄｜司马懿(HP=3/4,存活=True,装备=无)；周瑜(HP=4/4,存活=True,装备=无)；华雄(HP=1/4,存活=True,装备=无)；孙尚香(HP=3/4,存活=True,装备=一把武器、区触发枭姬摸两张)
- 判定结果：valid=True｜flags=['OK']
  - failure_module=None｜parser_gap=False｜skill_ir_gap=False｜log_info_insufficient=False

## 80. `tag_10matches__m05:w0008`

- 决策窗口：`PLAY_PHASE_ACTION`｜phase=`PLAY`｜round=3｜line=13
- 行动者：司马懿（司马懿 / g022）
- 实际动作（observed_log）：`USE_CARD`｜牌=杀｜目标=周瑜
  - 原始日志行：`[MATCH 05][第三轮][EVENT 011] 司马懿杀周瑜，4→3。`
- Legal Action 匹配：**NONE**｜候选完备度=PARTIAL_OBSERVABLE_ONLY
- 合法候选（1 条，observable-only）：
  - `w0008/a000` END_PLAY_PHASE
- 可观察状态：回合=孙尚香｜司马懿(HP=3/4,存活=True,装备=无)；周瑜(HP=4/4,存活=True,装备=无)；华雄(HP=0/4,存活=True,装备=无)；孙尚香(HP=3/4,存活=True,装备=一把武器、区触发枭姬摸两张)
- 判定结果：valid=True｜flags=['OK']
  - failure_module=None｜parser_gap=False｜skill_ir_gap=False｜log_info_insufficient=False

## 81. `tag_10matches__m05:w0009`

- 决策窗口：`PLAY_PHASE_ACTION`｜phase=`PLAY`｜round=3｜line=14
- 行动者：孙尚香（孙尚香 / g005）
- 实际动作（observed_log）：`USE_CARD`｜牌=杀｜目标=司马懿
  - 原始日志行：`[MATCH 05][第三轮][EVENT 012] 周瑜反间孙尚香，猜错，3→2；再杀司马懿，3→2，司马懿反馈取得周瑜一张牌。`
- Legal Action 匹配：**NONE**｜候选完备度=PARTIAL_OBSERVABLE_ONLY
- 合法候选（1 条，observable-only）：
  - `w0009/a000` END_PLAY_PHASE
- 可观察状态：回合=司马懿｜司马懿(HP=3/4,存活=True,装备=无)；周瑜(HP=3/4,存活=True,装备=无)；华雄(HP=0/4,存活=True,装备=无)；孙尚香(HP=3/4,存活=True,装备=一把武器、区触发枭姬摸两张)
- 判定结果：valid=True｜flags=['OK']
  - failure_module=None｜parser_gap=False｜skill_ir_gap=False｜log_info_insufficient=False

## 82. `tag_10matches__m05:w0010`

- 决策窗口：`PLAY_PHASE_ACTION`｜phase=`PLAY`｜round=3｜line=15
- 行动者：孙尚香（孙尚香 / g005）
- 实际动作（observed_log）：`USE_CARD`｜牌=杀｜目标=周瑜
  - 原始日志行：`[MATCH 05][第三轮][EVENT 013] 孙尚香杀周瑜，3→2。`
- Legal Action 匹配：**NONE**｜候选完备度=PARTIAL_OBSERVABLE_ONLY
- 合法候选（1 条，observable-only）：
  - `w0010/a000` END_PLAY_PHASE
- 可观察状态：回合=孙尚香｜司马懿(HP=2/4,存活=True,装备=无)；周瑜(HP=3/4,存活=True,装备=无)；华雄(HP=0/4,存活=True,装备=无)；孙尚香(HP=2/4,存活=True,装备=一把武器、区触发枭姬摸两张)
- 判定结果：valid=True｜flags=['OK']
  - failure_module=None｜parser_gap=False｜skill_ir_gap=False｜log_info_insufficient=False

## 83. `tag_10matches__m05:w0011`

- 决策窗口：`PLAY_PHASE_ACTION`｜phase=`PLAY`｜round=4｜line=16
- 行动者：司马懿（司马懿 / g022）
- 实际动作（observed_log）：`USE_CARD`｜牌=杀｜目标=周瑜
  - 原始日志行：`[MATCH 05][第四轮][EVENT 014] 司马懿杀周瑜，2→1。`
- Legal Action 匹配：**NONE**｜候选完备度=PARTIAL_OBSERVABLE_ONLY
- 合法候选（1 条，observable-only）：
  - `w0011/a000` END_PLAY_PHASE
- 可观察状态：回合=孙尚香｜司马懿(HP=2/4,存活=True,装备=无)；周瑜(HP=2/4,存活=True,装备=无)；华雄(HP=0/4,存活=True,装备=无)；孙尚香(HP=2/4,存活=True,装备=一把武器、区触发枭姬摸两张)
- 判定结果：valid=True｜flags=['OK']
  - failure_module=None｜parser_gap=False｜skill_ir_gap=False｜log_info_insufficient=False

## 84. `tag_10matches__m05:w0012`

- 决策窗口：`PLAY_PHASE_ACTION`｜phase=`PLAY`｜round=4｜line=18
- 行动者：孙尚香（孙尚香 / g005）
- 实际动作（observed_log）：`USE_CARD`｜牌=杀｜目标=周瑜
  - 原始日志行：`[MATCH 05][第四轮][EVENT 016] 孙尚香杀周瑜，1→0；无人救援，A队获胜。`
- Legal Action 匹配：**NONE**｜候选完备度=PARTIAL_OBSERVABLE_ONLY
- 合法候选（1 条，observable-only）：
  - `w0012/a000` END_PLAY_PHASE
- 可观察状态：回合=司马懿｜司马懿(HP=2/4,存活=True,装备=无)；周瑜(HP=1/4,存活=True,装备=无)；华雄(HP=0/4,存活=True,装备=无)；孙尚香(HP=2/4,存活=True,装备=一把武器、区触发枭姬摸两张)
- 判定结果：valid=True｜flags=['OK']
  - failure_module=None｜parser_gap=False｜skill_ir_gap=False｜log_info_insufficient=False

## 85. `tag_10matches__m06:w0001`

- 决策窗口：`PLAY_PHASE_ACTION`｜phase=`PLAY`｜round=1｜line=5
- 行动者：陆逊（陆逊 / g026）
- 实际动作（observed_log）：`USE_CARD`｜牌=杀｜目标=吕蒙
  - 原始日志行：`[MATCH 06][第一轮][EVENT 003] 陆逊杀吕蒙，被闪抵消；失去最后手牌时发动连营摸一张。`
- Legal Action 匹配：**NONE**｜候选完备度=PARTIAL_OBSERVABLE_ONLY
- 合法候选（2 条，observable-only）：
  - `w0001/a000` SKILL_ACTIVATE｜技能=谦逊
  - `w0001/a001` END_PLAY_PHASE
- 可观察状态：回合=None｜陆逊(HP=4/4,存活=True,装备=无)；吕蒙(HP=4/4,存活=True,装备=无)；袁术(HP=4/4,存活=True,装备=无)；小乔(HP=4/4,存活=True,装备=无)
- 判定结果：valid=True｜flags=['OK']
  - failure_module=None｜parser_gap=False｜skill_ir_gap=False｜log_info_insufficient=False

## 86. `tag_10matches__m06:w0002`

- 决策窗口：`SKILL_ACTIVATION`｜phase=`UNKNOWN`｜round=1｜line=5
- 行动者：吕蒙（吕蒙 / g023）
- 实际动作（observed_log）：`SKILL_ACTIVATE`｜技能=连营
  - 原始日志行：`[MATCH 06][第一轮][EVENT 003] 陆逊杀吕蒙，被闪抵消；失去最后手牌时发动连营摸一张。`
- Legal Action 匹配：**UNSUPPORTED**｜候选完备度=UNAVAILABLE
- 合法候选（1 条，observable-only）：
  - `w0002/a000` UNSUPPORTED_RULE｜技能=连营
- 可观察状态：回合=None｜陆逊(HP=4/4,存活=True,装备=无)；吕蒙(HP=4/4,存活=True,装备=无)；袁术(HP=4/4,存活=True,装备=无)；小乔(HP=4/4,存活=True,装备=无)
- 判定结果：valid=False｜flags=['UNSUPPORTED_RULE']
  - 原因：涉及未通过 Executable IR 的技能/虚拟牌：连营 → 该决策点不得进入训练集（§16/§17）
  - failure_module=skill_ir（Executable IR 覆盖不足）｜parser_gap=False｜skill_ir_gap=True｜log_info_insufficient=False
  - 建议修复：补写对应技能的解析模式使其产出 Executable IR（§17 真实日志驱动补规则）

## 87. `tag_10matches__m06:w0003`

- 决策窗口：`PLAY_PHASE_ACTION`｜phase=`PLAY`｜round=1｜line=6
- 行动者：吕蒙（吕蒙 / g023）
- 实际动作（observed_log）：`USE_CARD`｜牌=杀｜目标=陆逊
  - 原始日志行：`[MATCH 06][第一轮][EVENT 004] 吕蒙杀陆逊，克己摸一张且本回合手牌上限加一；陆逊无闪，4→3。`
- Legal Action 匹配：**NONE**｜候选完备度=PARTIAL_OBSERVABLE_ONLY
- 合法候选（1 条，observable-only）：
  - `w0003/a000` END_PLAY_PHASE
- 可观察状态：回合=吕蒙｜陆逊(HP=4/4,存活=True,装备=无)；吕蒙(HP=4/4,存活=True,装备=无)；袁术(HP=4/4,存活=True,装备=无)；小乔(HP=4/4,存活=True,装备=无)
- 判定结果：valid=True｜flags=['OK']
  - failure_module=None｜parser_gap=False｜skill_ir_gap=False｜log_info_insufficient=False

## 88. `tag_10matches__m06:w0004`

- 决策窗口：`PLAY_PHASE_ACTION`｜phase=`PLAY`｜round=1｜line=7
- 行动者：袁术（袁术 / g012）
- 实际动作（observed_log）：`USE_CARD`｜牌=杀｜目标=小乔
  - 原始日志行：`[MATCH 06][第一轮][EVENT 005] 袁术杀小乔，小乔弃红桃发动天香转给吕蒙，吕蒙4→3并按已损失1血摸一张。`
- Legal Action 匹配：**NONE**｜候选完备度=PARTIAL_OBSERVABLE_ONLY
- 合法候选（1 条，observable-only）：
  - `w0004/a000` END_PLAY_PHASE
- 可观察状态：回合=吕蒙｜陆逊(HP=3/4,存活=True,装备=无)；吕蒙(HP=4/4,存活=True,装备=无)；袁术(HP=4/4,存活=True,装备=无)；小乔(HP=4/4,存活=True,装备=无)
- 判定结果：valid=True｜flags=['OK']
  - failure_module=None｜parser_gap=False｜skill_ir_gap=False｜log_info_insufficient=False

## 89. `tag_10matches__m06:w0005`

- 决策窗口：`SKILL_ACTIVATION`｜phase=`UNKNOWN`｜round=1｜line=7
- 行动者：小乔（小乔 / g006）
- 实际动作（observed_log）：`SKILL_ACTIVATE`｜技能=天香
  - 原始日志行：`[MATCH 06][第一轮][EVENT 005] 袁术杀小乔，小乔弃红桃发动天香转给吕蒙，吕蒙4→3并按已损失1血摸一张。`
- Legal Action 匹配：**UNSUPPORTED**｜候选完备度=UNAVAILABLE
- 合法候选（1 条，observable-only）：
  - `w0005/a000` UNSUPPORTED_RULE｜技能=天香
- 可观察状态：回合=吕蒙｜陆逊(HP=3/4,存活=True,装备=无)；吕蒙(HP=4/4,存活=True,装备=无)；袁术(HP=4/4,存活=True,装备=无)；小乔(HP=4/4,存活=True,装备=无)
- 判定结果：valid=False｜flags=['UNSUPPORTED_RULE']
  - 原因：涉及未通过 Executable IR 的技能/虚拟牌：天香 → 该决策点不得进入训练集（§16/§17）
  - failure_module=skill_ir（Executable IR 覆盖不足）｜parser_gap=False｜skill_ir_gap=True｜log_info_insufficient=False
  - 建议修复：补写对应技能的解析模式使其产出 Executable IR（§17 真实日志驱动补规则）

## 90. `tag_10matches__m06:w0006`

- 决策窗口：`PLAY_PHASE_ACTION`｜phase=`PLAY`｜round=1｜line=8
- 行动者：小乔（小乔 / g006）
- 实际动作（observed_log）：`USE_CARD`｜牌=杀｜目标=袁术
  - 原始日志行：`[MATCH 06][第一轮][EVENT 006] 小乔杀袁术，4→3。`
- Legal Action 匹配：**NONE**｜候选完备度=PARTIAL_OBSERVABLE_ONLY
- 合法候选（1 条，observable-only）：
  - `w0006/a000` END_PLAY_PHASE
- 可观察状态：回合=小乔｜陆逊(HP=3/4,存活=True,装备=无)；吕蒙(HP=3/4,存活=True,装备=无)；袁术(HP=4/4,存活=True,装备=无)；小乔(HP=4/4,存活=True,装备=无)
- 判定结果：valid=True｜flags=['OK']
  - failure_module=None｜parser_gap=False｜skill_ir_gap=False｜log_info_insufficient=False

## 91. `tag_10matches__m06:w0007`

- 决策窗口：`PLAY_PHASE_ACTION`｜phase=`PLAY`｜round=2｜line=9
- 行动者：陆逊（陆逊 / g026）
- 实际动作（observed_log）：`USE_CARD`｜牌=杀｜目标=吕蒙
  - 原始日志行：`[MATCH 06][第二轮][EVENT 007] 陆逊杀吕蒙，3→2。`
- Legal Action 匹配：**NONE**｜候选完备度=PARTIAL_OBSERVABLE_ONLY
- 合法候选（2 条，observable-only）：
  - `w0007/a000` SKILL_ACTIVATE｜技能=谦逊
  - `w0007/a001` END_PLAY_PHASE
- 可观察状态：回合=小乔｜陆逊(HP=3/4,存活=True,装备=无)；吕蒙(HP=3/4,存活=True,装备=无)；袁术(HP=3/4,存活=True,装备=无)；小乔(HP=4/4,存活=True,装备=无)
- 判定结果：valid=True｜flags=['OK']
  - failure_module=None｜parser_gap=False｜skill_ir_gap=False｜log_info_insufficient=False

## 92. `tag_10matches__m06:w0008`

- 决策窗口：`PLAY_PHASE_ACTION`｜phase=`PLAY`｜round=2｜line=10
- 行动者：吕蒙（吕蒙 / g023）
- 实际动作（observed_log）：`USE_CARD`｜牌=杀｜目标=小乔
  - 原始日志行：`[MATCH 06][第二轮][EVENT 008] 吕蒙杀小乔，克己过牌；小乔无红桃不能天香，4→3。`
- Legal Action 匹配：**NONE**｜候选完备度=PARTIAL_OBSERVABLE_ONLY
- 合法候选（1 条，observable-only）：
  - `w0008/a000` END_PLAY_PHASE
- 可观察状态：回合=陆逊｜陆逊(HP=3/4,存活=True,装备=无)；吕蒙(HP=2/4,存活=True,装备=无)；袁术(HP=3/4,存活=True,装备=无)；小乔(HP=4/4,存活=True,装备=无)
- 判定结果：valid=True｜flags=['OK']
  - failure_module=None｜parser_gap=False｜skill_ir_gap=False｜log_info_insufficient=False

## 93. `tag_10matches__m06:w0009`

- 决策窗口：`PLAY_PHASE_ACTION`｜phase=`PLAY`｜round=2｜line=11
- 行动者：袁术（袁术 / g012）
- 实际动作（observed_log）：`USE_CARD`｜牌=杀｜目标=陆逊
  - 原始日志行：`[MATCH 06][第二轮][EVENT 009] 袁术准备阶段后进入出牌，杀陆逊，3→2。`
- Legal Action 匹配：**NONE**｜候选完备度=PARTIAL_OBSERVABLE_ONLY
- 合法候选（1 条，observable-only）：
  - `w0009/a000` END_PLAY_PHASE
- 可观察状态：回合=吕蒙｜陆逊(HP=3/4,存活=True,装备=无)；吕蒙(HP=2/4,存活=True,装备=无)；袁术(HP=3/4,存活=True,装备=无)；小乔(HP=3/4,存活=True,装备=无)
- 判定结果：valid=True｜flags=['OK']
  - failure_module=None｜parser_gap=False｜skill_ir_gap=False｜log_info_insufficient=False

## 94. `tag_10matches__m06:w0010`

- 决策窗口：`PLAY_PHASE_ACTION`｜phase=`PLAY`｜round=2｜line=12
- 行动者：小乔（小乔 / g006）
- 实际动作（observed_log）：`USE_CARD`｜牌=杀｜目标=袁术
  - 原始日志行：`[MATCH 06][第二轮][EVENT 010] 小乔杀袁术，被闪抵消。`
- Legal Action 匹配：**NONE**｜候选完备度=PARTIAL_OBSERVABLE_ONLY
- 合法候选（1 条，observable-only）：
  - `w0010/a000` END_PLAY_PHASE
- 可观察状态：回合=袁术｜陆逊(HP=2/4,存活=True,装备=无)；吕蒙(HP=2/4,存活=True,装备=无)；袁术(HP=3/4,存活=True,装备=无)；小乔(HP=3/4,存活=True,装备=无)
- 判定结果：valid=True｜flags=['OK']
  - failure_module=None｜parser_gap=False｜skill_ir_gap=False｜log_info_insufficient=False

## 95. `tag_10matches__m06:w0011`

- 决策窗口：`PLAY_PHASE_ACTION`｜phase=`PLAY`｜round=3｜line=13
- 行动者：陆逊（陆逊 / g026）
- 实际动作（observed_log）：`USE_CARD`｜牌=杀｜目标=袁术
  - 原始日志行：`[MATCH 06][第三轮][EVENT 011] 陆逊杀袁术，3→2。`
- Legal Action 匹配：**NONE**｜候选完备度=PARTIAL_OBSERVABLE_ONLY
- 合法候选（2 条，observable-only）：
  - `w0011/a000` SKILL_ACTIVATE｜技能=谦逊
  - `w0011/a001` END_PLAY_PHASE
- 可观察状态：回合=小乔｜陆逊(HP=2/4,存活=True,装备=无)；吕蒙(HP=2/4,存活=True,装备=无)；袁术(HP=3/4,存活=True,装备=无)；小乔(HP=3/4,存活=True,装备=无)
- 判定结果：valid=True｜flags=['OK']
  - failure_module=None｜parser_gap=False｜skill_ir_gap=False｜log_info_insufficient=False

## 96. `tag_10matches__m06:w0012`

- 决策窗口：`PLAY_PHASE_ACTION`｜phase=`PLAY`｜round=3｜line=14
- 行动者：吕蒙（吕蒙 / g023）
- 实际动作（observed_log）：`USE_CARD`｜牌=杀｜目标=陆逊
  - 原始日志行：`[MATCH 06][第三轮][EVENT 012] 吕蒙杀陆逊，克己过牌，陆逊2→1。`
- Legal Action 匹配：**NONE**｜候选完备度=PARTIAL_OBSERVABLE_ONLY
- 合法候选（1 条，observable-only）：
  - `w0012/a000` END_PLAY_PHASE
- 可观察状态：回合=陆逊｜陆逊(HP=2/4,存活=True,装备=无)；吕蒙(HP=2/4,存活=True,装备=无)；袁术(HP=2/4,存活=True,装备=无)；小乔(HP=3/4,存活=True,装备=无)
- 判定结果：valid=True｜flags=['OK']
  - failure_module=None｜parser_gap=False｜skill_ir_gap=False｜log_info_insufficient=False

## 97. `tag_10matches__m06:w0013`

- 决策窗口：`PLAY_PHASE_ACTION`｜phase=`PLAY`｜round=3｜line=15
- 行动者：袁术（袁术 / g012）
- 实际动作（observed_log）：`USE_CARD`｜牌=杀｜目标=陆逊
  - 原始日志行：`[MATCH 06][第三轮][EVENT 013] 袁术杀陆逊，陆逊无闪、桃及救援，1→0死亡，小乔摸三张。`
- Legal Action 匹配：**NONE**｜候选完备度=PARTIAL_OBSERVABLE_ONLY
- 合法候选（1 条，observable-only）：
  - `w0013/a000` END_PLAY_PHASE
- 可观察状态：回合=吕蒙｜陆逊(HP=1/4,存活=True,装备=无)；吕蒙(HP=2/4,存活=True,装备=无)；袁术(HP=2/4,存活=True,装备=无)；小乔(HP=3/4,存活=True,装备=无)
- 判定结果：valid=True｜flags=['OK']
  - failure_module=None｜parser_gap=False｜skill_ir_gap=False｜log_info_insufficient=False

## 98. `tag_10matches__m06:w0014`

- 决策窗口：`PLAY_PHASE_ACTION`｜phase=`PLAY`｜round=3｜line=16
- 行动者：小乔（小乔 / g006）
- 实际动作（observed_log）：`USE_CARD`｜牌=杀｜目标=袁术
  - 原始日志行：`[MATCH 06][第三轮][EVENT 014] 小乔杀袁术，2→1；本轮无人选择同疾转移。`
- Legal Action 匹配：**NONE**｜候选完备度=PARTIAL_OBSERVABLE_ONLY
- 合法候选（1 条，observable-only）：
  - `w0014/a000` END_PLAY_PHASE
- 可观察状态：回合=袁术｜陆逊(HP=0/4,存活=False,装备=无)；吕蒙(HP=2/4,存活=True,装备=无)；袁术(HP=2/4,存活=True,装备=无)；小乔(HP=3/4,存活=True,装备=无)
- 判定结果：valid=True｜flags=['OK']
  - failure_module=None｜parser_gap=False｜skill_ir_gap=False｜log_info_insufficient=False

## 99. `tag_10matches__m06:w0015`

- 决策窗口：`PLAY_PHASE_ACTION`｜phase=`PLAY`｜round=4｜line=17
- 行动者：吕蒙（吕蒙 / g023）
- 实际动作（observed_log）：`USE_CARD`｜牌=杀｜目标=小乔
  - 原始日志行：`[MATCH 06][第四轮][EVENT 015] 吕蒙杀小乔，小乔弃红桃天香给袁术；袁术1→0进入濒死，自己用桃0→1，随后按本样例先救援后天香摸牌的裁定摸三张。`
- Legal Action 匹配：**NONE**｜候选完备度=PARTIAL_OBSERVABLE_ONLY
- 合法候选（1 条，observable-only）：
  - `w0015/a000` END_PLAY_PHASE
- 可观察状态：回合=小乔｜陆逊(HP=0/4,存活=False,装备=无)；吕蒙(HP=2/4,存活=True,装备=无)；袁术(HP=1/4,存活=True,装备=无)；小乔(HP=3/4,存活=True,装备=无)
- 判定结果：valid=True｜flags=['OK']
  - failure_module=None｜parser_gap=False｜skill_ir_gap=False｜log_info_insufficient=False

## 100. `tag_10matches__m06:w0016`

- 决策窗口：`PLAY_PHASE_ACTION`｜phase=`PLAY`｜round=4｜line=18
- 行动者：袁术（袁术 / g012）
- 实际动作（observed_log）：`USE_CARD`｜牌=杀｜目标=小乔
  - 原始日志行：`[MATCH 06][第四轮][EVENT 016] 袁术杀小乔，3→2。`
- Legal Action 匹配：**NONE**｜候选完备度=PARTIAL_OBSERVABLE_ONLY
- 合法候选（1 条，observable-only）：
  - `w0016/a000` END_PLAY_PHASE
- 可观察状态：回合=吕蒙｜陆逊(HP=0/4,存活=False,装备=无)；吕蒙(HP=2/4,存活=True,装备=无)；袁术(HP=1/4,存活=True,装备=无)；小乔(HP=3/4,存活=True,装备=无)
- 判定结果：valid=True｜flags=['OK']
  - failure_module=None｜parser_gap=False｜skill_ir_gap=False｜log_info_insufficient=False

## 101. `tag_10matches__m06:w0017`

- 决策窗口：`PLAY_PHASE_ACTION`｜phase=`PLAY`｜round=4｜line=19
- 行动者：小乔（小乔 / g006）
- 实际动作（observed_log）：`USE_CARD`｜牌=杀｜目标=袁术
  - 原始日志行：`[MATCH 06][第四轮][EVENT 017] 小乔杀袁术，被闪抵消。`
- Legal Action 匹配：**NONE**｜候选完备度=PARTIAL_OBSERVABLE_ONLY
- 合法候选（1 条，observable-only）：
  - `w0017/a000` END_PLAY_PHASE
- 可观察状态：回合=袁术｜陆逊(HP=0/4,存活=False,装备=无)；吕蒙(HP=2/4,存活=True,装备=无)；袁术(HP=1/4,存活=True,装备=无)；小乔(HP=2/4,存活=True,装备=无)
- 判定结果：valid=True｜flags=['OK']
  - failure_module=None｜parser_gap=False｜skill_ir_gap=False｜log_info_insufficient=False

## 102. `tag_10matches__m06:w0018`

- 决策窗口：`PLAY_PHASE_ACTION`｜phase=`PLAY`｜round=5｜line=20
- 行动者：吕蒙（吕蒙 / g023）
- 实际动作（observed_log）：`USE_CARD`｜牌=酒杀｜目标=小乔
  - 原始日志行：`[MATCH 06][第五轮][EVENT 018] 吕蒙酒杀小乔，造成2伤；小乔无红桃不能天香，2→0且救援失败，B队获胜。`
- Legal Action 匹配：**NONE**｜候选完备度=PARTIAL_OBSERVABLE_ONLY
- 合法候选（1 条，observable-only）：
  - `w0018/a000` END_PLAY_PHASE
- 可观察状态：回合=小乔｜陆逊(HP=0/4,存活=False,装备=无)；吕蒙(HP=2/4,存活=True,装备=无)；袁术(HP=1/4,存活=True,装备=无)；小乔(HP=2/4,存活=True,装备=无)
- 判定结果：valid=True｜flags=['OK']
  - failure_module=None｜parser_gap=False｜skill_ir_gap=False｜log_info_insufficient=False

## 103. `tag_10matches__m07:w0001`

- 决策窗口：`PLAY_PHASE_ACTION`｜phase=`PLAY`｜round=1｜line=4
- 行动者：关羽（关羽 / g017）
- 实际动作（observed_log）：`USE_CARD`｜牌=杀｜目标=曹仁
  - 原始日志行：`[MATCH 07][第一轮][EVENT 002] 关羽无武器时按青龙效果杀曹仁，被闪抵消后继续用武圣红牌当杀，曹仁无第二闪，4→3。`
- Legal Action 匹配：**NONE**｜候选完备度=PARTIAL_OBSERVABLE_ONLY
- 合法候选（2 条，observable-only）：
  - `w0001/a000` SKILL_ACTIVATE｜技能=武圣
  - `w0001/a001` END_PLAY_PHASE
- 可观察状态：回合=None｜关羽(HP=4/4,存活=True,装备=无)；曹仁(HP=4/4,存活=True,装备=无)；庞德(HP=4/4,存活=True,装备=无)；魏延(HP=4/4,存活=True,装备=无)
- 判定结果：valid=True｜flags=['OK']
  - failure_module=None｜parser_gap=False｜skill_ir_gap=False｜log_info_insufficient=False

## 104. `tag_10matches__m07:w0002`

- 决策窗口：`PLAY_PHASE_ACTION`｜phase=`PLAY`｜round=1｜line=6
- 行动者：庞德（庞德 / g245）
- 实际动作（observed_log）：`USE_CARD`｜牌=杀｜目标=魏延
  - 原始日志行：`[MATCH 07][第一轮][EVENT 004] 庞德杀魏延，猛进先弃其一张防御牌，再造成1伤，4→3。`
- Legal Action 匹配：**NONE**｜候选完备度=PARTIAL_OBSERVABLE_ONLY
- 合法候选（2 条，observable-only）：
  - `w0002/a000` SKILL_ACTIVATE｜技能=马术
  - `w0002/a001` END_PLAY_PHASE
- 可观察状态：回合=关羽｜关羽(HP=4/4,存活=True,装备=无)；曹仁(HP=3/4,存活=True,装备=无)；庞德(HP=4/4,存活=True,装备=无)；魏延(HP=4/4,存活=True,装备=无)
- 判定结果：valid=True｜flags=['OK']
  - failure_module=None｜parser_gap=False｜skill_ir_gap=False｜log_info_insufficient=False

## 105. `tag_10matches__m07:w0003`

- 决策窗口：`PLAY_PHASE_ACTION`｜phase=`PLAY`｜round=1｜line=7
- 行动者：魏延（魏延 / g239）
- 实际动作（observed_log）：`USE_CARD`｜牌=杀｜目标=庞德
  - 原始日志行：`[MATCH 07][第一轮][EVENT 005] 魏延杀庞德造成1伤，庞德4→3；距离1，狂骨回复魏延3→4并摸一张。`
- Legal Action 匹配：**NONE**｜候选完备度=PARTIAL_OBSERVABLE_ONLY
- 合法候选（1 条，observable-only）：
  - `w0003/a000` END_PLAY_PHASE
- 可观察状态：回合=庞德｜关羽(HP=4/4,存活=True,装备=无)；曹仁(HP=3/4,存活=True,装备=无)；庞德(HP=4/4,存活=True,装备=无)；魏延(HP=3/4,存活=True,装备=无)
- 判定结果：valid=True｜flags=['OK']
  - failure_module=None｜parser_gap=False｜skill_ir_gap=False｜log_info_insufficient=False

## 106. `tag_10matches__m07:w0004`

- 决策窗口：`PLAY_PHASE_ACTION`｜phase=`PLAY`｜round=2｜line=8
- 行动者：关羽（关羽 / g017）
- 实际动作（observed_log）：`USE_CARD`｜牌=杀｜目标=曹仁
  - 原始日志行：`[MATCH 07][第二轮][EVENT 006] 关羽杀曹仁，被闪抵消后继续杀，曹仁3→2。`
- Legal Action 匹配：**NONE**｜候选完备度=PARTIAL_OBSERVABLE_ONLY
- 合法候选（2 条，observable-only）：
  - `w0004/a000` SKILL_ACTIVATE｜技能=武圣
  - `w0004/a001` END_PLAY_PHASE
- 可观察状态：回合=魏延｜关羽(HP=4/4,存活=True,装备=无)；曹仁(HP=3/4,存活=True,装备=无)；庞德(HP=3/4,存活=True,装备=无)；魏延(HP=4/4,存活=True,装备=无)
- 判定结果：valid=True｜flags=['OK']
  - failure_module=None｜parser_gap=False｜skill_ir_gap=False｜log_info_insufficient=False

## 107. `tag_10matches__m07:w0005`

- 决策窗口：`PLAY_PHASE_ACTION`｜phase=`PLAY`｜round=2｜line=9
- 行动者：曹仁（曹仁 / g238）
- 实际动作（observed_log）：`USE_CARD`｜牌=杀｜目标=关羽
  - 原始日志行：`[MATCH 07][第二轮][EVENT 007] 曹仁杀关羽，4→3，本回合造成过伤害，不发动据守。`
- Legal Action 匹配：**NONE**｜候选完备度=PARTIAL_OBSERVABLE_ONLY
- 合法候选（1 条，observable-only）：
  - `w0005/a000` END_PLAY_PHASE
- 可观察状态：回合=关羽｜关羽(HP=4/4,存活=True,装备=无)；曹仁(HP=2/4,存活=True,装备=无)；庞德(HP=3/4,存活=True,装备=无)；魏延(HP=4/4,存活=True,装备=无)
- 判定结果：valid=True｜flags=['OK']
  - failure_module=None｜parser_gap=False｜skill_ir_gap=False｜log_info_insufficient=False

## 108. `tag_10matches__m07:w0006`

- 决策窗口：`SKILL_ACTIVATION`｜phase=`UNKNOWN`｜round=2｜line=9
- 行动者：关羽（关羽 / g017）
- 实际动作（observed_log）：`SKILL_ACTIVATE`｜技能=据守
  - 原始日志行：`[MATCH 07][第二轮][EVENT 007] 曹仁杀关羽，4→3，本回合造成过伤害，不发动据守。`
- Legal Action 匹配：**UNSUPPORTED**｜候选完备度=UNAVAILABLE
- 合法候选（1 条，observable-only）：
  - `w0006/a000` UNSUPPORTED_RULE｜技能=据守
- 可观察状态：回合=关羽｜关羽(HP=4/4,存活=True,装备=无)；曹仁(HP=2/4,存活=True,装备=无)；庞德(HP=3/4,存活=True,装备=无)；魏延(HP=4/4,存活=True,装备=无)
- 判定结果：valid=False｜flags=['UNSUPPORTED_RULE']
  - 原因：涉及未通过 Executable IR 的技能/虚拟牌：据守 → 该决策点不得进入训练集（§16/§17）
  - failure_module=skill_ir（Executable IR 覆盖不足）｜parser_gap=False｜skill_ir_gap=True｜log_info_insufficient=False
  - 建议修复：补写对应技能的解析模式使其产出 Executable IR（§17 真实日志驱动补规则）

## 109. `tag_10matches__m07:w0007`

- 决策窗口：`PLAY_PHASE_ACTION`｜phase=`PLAY`｜round=2｜line=10
- 行动者：庞德（庞德 / g245）
- 实际动作（observed_log）：`USE_CARD`｜牌=杀｜目标=关羽
  - 原始日志行：`[MATCH 07][第二轮][EVENT 008] 庞德杀关羽，猛进弃牌后命中，3→2。`
- Legal Action 匹配：**NONE**｜候选完备度=PARTIAL_OBSERVABLE_ONLY
- 合法候选（2 条，observable-only）：
  - `w0007/a000` SKILL_ACTIVATE｜技能=马术
  - `w0007/a001` END_PLAY_PHASE
- 可观察状态：回合=关羽｜关羽(HP=3/4,存活=True,装备=无)；曹仁(HP=2/4,存活=True,装备=无)；庞德(HP=3/4,存活=True,装备=无)；魏延(HP=4/4,存活=True,装备=无)
- 判定结果：valid=True｜flags=['OK']
  - failure_module=None｜parser_gap=False｜skill_ir_gap=False｜log_info_insufficient=False

## 110. `tag_10matches__m07:w0008`

- 决策窗口：`PLAY_PHASE_ACTION`｜phase=`PLAY`｜round=2｜line=11
- 行动者：魏延（魏延 / g239）
- 实际动作（observed_log）：`USE_CARD`｜牌=杀｜目标=庞德
  - 原始日志行：`[MATCH 07][第二轮][EVENT 009] 魏延杀庞德，3→2；自身满血，狂骨回复不增加体力，仍摸一张。`
- Legal Action 匹配：**NONE**｜候选完备度=PARTIAL_OBSERVABLE_ONLY
- 合法候选（1 条，observable-only）：
  - `w0008/a000` END_PLAY_PHASE
- 可观察状态：回合=庞德｜关羽(HP=2/4,存活=True,装备=无)；曹仁(HP=2/4,存活=True,装备=无)；庞德(HP=3/4,存活=True,装备=无)；魏延(HP=4/4,存活=True,装备=无)
- 判定结果：valid=True｜flags=['OK']
  - failure_module=None｜parser_gap=False｜skill_ir_gap=False｜log_info_insufficient=False

## 111. `tag_10matches__m07:w0009`

- 决策窗口：`PLAY_PHASE_ACTION`｜phase=`PLAY`｜round=3｜line=12
- 行动者：关羽（关羽 / g017）
- 实际动作（observed_log）：`USE_CARD`｜牌=酒杀｜目标=曹仁
  - 原始日志行：`[MATCH 07][第三轮][EVENT 010] 关羽酒杀曹仁，曹仁无闪，2→0且救援失败，庞德摸三张。`
- Legal Action 匹配：**NONE**｜候选完备度=PARTIAL_OBSERVABLE_ONLY
- 合法候选（2 条，observable-only）：
  - `w0009/a000` SKILL_ACTIVATE｜技能=武圣
  - `w0009/a001` END_PLAY_PHASE
- 可观察状态：回合=魏延｜关羽(HP=2/4,存活=True,装备=无)；曹仁(HP=2/4,存活=True,装备=无)；庞德(HP=2/4,存活=True,装备=无)；魏延(HP=4/4,存活=True,装备=无)
- 判定结果：valid=True｜flags=['OK']
  - failure_module=None｜parser_gap=False｜skill_ir_gap=False｜log_info_insufficient=False

## 112. `tag_10matches__m07:w0010`

- 决策窗口：`PLAY_PHASE_ACTION`｜phase=`PLAY`｜round=3｜line=13
- 行动者：庞德（庞德 / g245）
- 实际动作（observed_log）：`USE_CARD`｜牌=杀｜目标=魏延
  - 原始日志行：`[MATCH 07][第三轮][EVENT 011] 庞德杀魏延，猛进弃一牌后造成1伤，魏延4→3。`
- Legal Action 匹配：**NONE**｜候选完备度=PARTIAL_OBSERVABLE_ONLY
- 合法候选（2 条，observable-only）：
  - `w0010/a000` SKILL_ACTIVATE｜技能=马术
  - `w0010/a001` END_PLAY_PHASE
- 可观察状态：回合=关羽｜关羽(HP=2/4,存活=True,装备=无)；曹仁(HP=0/4,存活=True,装备=无)；庞德(HP=2/4,存活=True,装备=无)；魏延(HP=4/4,存活=True,装备=无)
- 判定结果：valid=True｜flags=['OK']
  - failure_module=None｜parser_gap=False｜skill_ir_gap=False｜log_info_insufficient=False

## 113. `tag_10matches__m07:w0011`

- 决策窗口：`PLAY_PHASE_ACTION`｜phase=`PLAY`｜round=3｜line=14
- 行动者：魏延（魏延 / g239）
- 实际动作（observed_log）：`USE_CARD`｜牌=杀｜目标=庞德
  - 原始日志行：`[MATCH 07][第三轮][EVENT 012] 魏延杀庞德，2→1，狂骨令自己3→4并摸一张。`
- Legal Action 匹配：**NONE**｜候选完备度=PARTIAL_OBSERVABLE_ONLY
- 合法候选（1 条，observable-only）：
  - `w0011/a000` END_PLAY_PHASE
- 可观察状态：回合=庞德｜关羽(HP=2/4,存活=True,装备=无)；曹仁(HP=0/4,存活=True,装备=无)；庞德(HP=2/4,存活=True,装备=无)；魏延(HP=3/4,存活=True,装备=无)
- 判定结果：valid=True｜flags=['OK']
  - failure_module=None｜parser_gap=False｜skill_ir_gap=False｜log_info_insufficient=False

## 114. `tag_10matches__m07:w0012`

- 决策窗口：`PLAY_PHASE_ACTION`｜phase=`PLAY`｜round=4｜line=15
- 行动者：关羽（关羽 / g017）
- 实际动作（observed_log）：`USE_CARD`｜牌=杀｜目标=庞德
  - 原始日志行：`[MATCH 07][第四轮][EVENT 013] 关羽杀庞德，被闪抵消；青龙续杀以武圣红牌转化，庞德没有第二闪或救援，1→0，A队获胜。`
- Legal Action 匹配：**NONE**｜候选完备度=PARTIAL_OBSERVABLE_ONLY
- 合法候选（2 条，observable-only）：
  - `w0012/a000` SKILL_ACTIVATE｜技能=武圣
  - `w0012/a001` END_PLAY_PHASE
- 可观察状态：回合=魏延｜关羽(HP=2/4,存活=True,装备=无)；曹仁(HP=0/4,存活=True,装备=无)；庞德(HP=4/4,存活=True,装备=无)；魏延(HP=3/4,存活=True,装备=无)
- 判定结果：valid=True｜flags=['OK']
  - failure_module=None｜parser_gap=False｜skill_ir_gap=False｜log_info_insufficient=False

## 115. `tag_10matches__m08:w0001`

- 决策窗口：`PLAY_PHASE_ACTION`｜phase=`PLAY`｜round=1｜line=6
- 行动者：荀彧（荀彧 / g247）
- 实际动作（observed_log）：`USE_CARD`｜牌=杀｜目标=太史慈
  - 原始日志行：`[MATCH 08][第一轮][EVENT 004] 荀彧额外回合杀太史慈，4→3。`
- Legal Action 匹配：**NONE**｜候选完备度=PARTIAL_OBSERVABLE_ONLY
- 合法候选（1 条，observable-only）：
  - `w0001/a000` END_PLAY_PHASE
- 可观察状态：回合=None｜刘禅(HP=4/4,存活=True,装备=无)；太史慈(HP=4/4,存活=True,装备=无)；夏侯渊(HP=4/4,存活=True,装备=无)；荀彧(HP=4/4,存活=True,装备=无)
- 判定结果：valid=True｜flags=['OK']
  - failure_module=None｜parser_gap=False｜skill_ir_gap=False｜log_info_insufficient=False

## 116. `tag_10matches__m08:w0002`

- 决策窗口：`PLAY_PHASE_ACTION`｜phase=`PLAY`｜round=1｜line=8
- 行动者：夏侯渊（夏侯渊 / g236）
- 实际动作（observed_log）：`USE_CARD`｜牌=杀｜目标=荀彧
  - 原始日志行：`[MATCH 08][第一轮][EVENT 006] 夏侯渊神速跳判定和摸牌，以视为杀攻击荀彧，被闪抵消；随后正常出牌杀荀彧，3→2并节命。`
- Legal Action 匹配：**NONE**｜候选完备度=PARTIAL_OBSERVABLE_ONLY
- 合法候选（1 条，observable-only）：
  - `w0002/a000` END_PLAY_PHASE
- 可观察状态：回合=荀彧｜刘禅(HP=4/4,存活=True,装备=无)；太史慈(HP=3/4,存活=True,装备=无)；夏侯渊(HP=4/4,存活=True,装备=无)；荀彧(HP=3/4,存活=True,装备=无)
- 判定结果：valid=True｜flags=['OK']
  - failure_module=None｜parser_gap=False｜skill_ir_gap=False｜log_info_insufficient=False

## 117. `tag_10matches__m08:w0003`

- 决策窗口：`PLAY_PHASE_ACTION`｜phase=`PLAY`｜round=1｜line=9
- 行动者：夏侯渊（夏侯渊 / g236）
- 实际动作（observed_log）：`USE_CARD`｜牌=杀｜目标=太史慈
  - 原始日志行：`[MATCH 08][第一轮][EVENT 007] 荀彧正常回合驱虎4血夏侯渊，拼点获胜，令其对范围内太史慈造成1伤，3→2；再杀太史慈，2→1。`
- Legal Action 匹配：**NONE**｜候选完备度=PARTIAL_OBSERVABLE_ONLY
- 合法候选（1 条，observable-only）：
  - `w0003/a000` END_PLAY_PHASE
- 可观察状态：回合=夏侯渊｜刘禅(HP=4/4,存活=True,装备=无)；太史慈(HP=3/4,存活=True,装备=无)；夏侯渊(HP=4/4,存活=True,装备=无)；荀彧(HP=2/4,存活=True,装备=无)
- 判定结果：valid=True｜flags=['OK']
  - failure_module=None｜parser_gap=False｜skill_ir_gap=False｜log_info_insufficient=False

## 118. `tag_10matches__m08:w0004`

- 决策窗口：`PLAY_PHASE_ACTION`｜phase=`PLAY`｜round=2｜line=11
- 行动者：荀彧（荀彧 / g247）
- 实际动作（observed_log）：`USE_CARD`｜牌=杀｜目标=太史慈
  - 原始日志行：`[MATCH 08][第二轮][EVENT 009] 荀彧额外回合杀太史慈，1→0，救援失败，夏侯渊摸三张。`
- Legal Action 匹配：**NONE**｜候选完备度=PARTIAL_OBSERVABLE_ONLY
- 合法候选（1 条，observable-only）：
  - `w0004/a000` END_PLAY_PHASE
- 可观察状态：回合=夏侯渊｜刘禅(HP=4/4,存活=True,装备=无)；太史慈(HP=1/4,存活=True,装备=无)；夏侯渊(HP=4/4,存活=True,装备=无)；荀彧(HP=2/4,存活=True,装备=无)
- 判定结果：valid=True｜flags=['OK']
  - failure_module=None｜parser_gap=False｜skill_ir_gap=False｜log_info_insufficient=False

## 119. `tag_10matches__m08:w0005`

- 决策窗口：`PLAY_PHASE_ACTION`｜phase=`PLAY`｜round=2｜line=13
- 行动者：荀彧（荀彧 / g247）
- 实际动作（observed_log）：`USE_CARD`｜牌=杀｜目标=夏侯渊
  - 原始日志行：`[MATCH 08][第二轮][EVENT 011] 荀彧正常回合杀夏侯渊，4→3。`
- Legal Action 匹配：**NONE**｜候选完备度=PARTIAL_OBSERVABLE_ONLY
- 合法候选（1 条，observable-only）：
  - `w0005/a000` END_PLAY_PHASE
- 可观察状态：回合=荀彧｜刘禅(HP=3/4,存活=True,装备=无)；太史慈(HP=0/4,存活=True,装备=无)；夏侯渊(HP=4/4,存活=True,装备=无)；荀彧(HP=2/4,存活=True,装备=无)
- 判定结果：valid=True｜flags=['OK']
  - failure_module=None｜parser_gap=False｜skill_ir_gap=False｜log_info_insufficient=False

## 120. `tag_10matches__m08:w0006`

- 决策窗口：`PLAY_PHASE_ACTION`｜phase=`PLAY`｜round=3｜line=14
- 行动者：刘禅（刘禅 / g250）
- 实际动作（observed_log）：`USE_CARD`｜牌=杀｜目标=夏侯渊
  - 原始日志行：`[MATCH 08][第三轮][EVENT 012] 刘禅本轮正常出牌杀夏侯渊，3→2。`
- Legal Action 匹配：**NONE**｜候选完备度=PARTIAL_OBSERVABLE_ONLY
- 合法候选（1 条，observable-only）：
  - `w0006/a000` END_PLAY_PHASE
- 可观察状态：回合=荀彧｜刘禅(HP=3/4,存活=True,装备=无)；太史慈(HP=0/4,存活=True,装备=无)；夏侯渊(HP=3/4,存活=True,装备=无)；荀彧(HP=2/4,存活=True,装备=无)
- 判定结果：valid=True｜flags=['OK']
  - failure_module=None｜parser_gap=False｜skill_ir_gap=False｜log_info_insufficient=False

## 121. `tag_10matches__m08:w0007`

- 决策窗口：`PLAY_PHASE_ACTION`｜phase=`PLAY`｜round=3｜line=16
- 行动者：刘禅（刘禅 / g250）
- 实际动作（observed_log）：`USE_CARD`｜牌=杀｜目标=夏侯渊
  - 原始日志行：`[MATCH 08][第三轮][EVENT 014] 荀彧驱虎夏侯渊，拼点失败，自己受1伤1→0，刘禅桃救0→1，结算后节命补牌；再杀夏侯渊，2→1。`
- Legal Action 匹配：**NONE**｜候选完备度=PARTIAL_OBSERVABLE_ONLY
- 合法候选（1 条，observable-only）：
  - `w0007/a000` END_PLAY_PHASE
- 可观察状态：回合=刘禅｜刘禅(HP=3/4,存活=True,装备=无)；太史慈(HP=0/4,存活=True,装备=无)；夏侯渊(HP=2/4,存活=True,装备=无)；荀彧(HP=1/4,存活=True,装备=无)
- 判定结果：valid=True｜flags=['OK']
  - failure_module=None｜parser_gap=False｜skill_ir_gap=False｜log_info_insufficient=False

## 122. `tag_10matches__m08:w0008`

- 决策窗口：`PLAY_PHASE_ACTION`｜phase=`PLAY`｜round=4｜line=17
- 行动者：刘禅（刘禅 / g250）
- 实际动作（observed_log）：`USE_CARD`｜牌=杀｜目标=夏侯渊
  - 原始日志行：`[MATCH 08][第四轮][EVENT 015] 刘禅杀夏侯渊，1→0且救援失败，A队获胜。`
- Legal Action 匹配：**NONE**｜候选完备度=PARTIAL_OBSERVABLE_ONLY
- 合法候选（1 条，observable-only）：
  - `w0008/a000` END_PLAY_PHASE
- 可观察状态：回合=刘禅｜刘禅(HP=1/4,存活=True,装备=无)；太史慈(HP=0/4,存活=True,装备=无)；夏侯渊(HP=1/4,存活=True,装备=无)；荀彧(HP=1/4,存活=True,装备=无)
- 判定结果：valid=True｜flags=['OK']
  - failure_module=None｜parser_gap=False｜skill_ir_gap=False｜log_info_insufficient=False

## 123. `tag_10matches__m09:w0001`

- 决策窗口：`SKILL_ACTIVATION`｜phase=`UNKNOWN`｜round=1｜line=5
- 行动者：鲁肃（鲁肃 / g242）
- 实际动作（observed_log）：`SKILL_ACTIVATE`｜技能=好施
  - 原始日志行：`[MATCH 09][第一轮][EVENT 003] 鲁肃选择不发动好施，避免把牌交给手牌最少的敌人；缔盟以两张成本交换队友两张与袁绍四张手牌，再杀袁绍，4→3。`
- Legal Action 匹配：**UNSUPPORTED**｜候选完备度=UNAVAILABLE
- 合法候选（1 条，observable-only）：
  - `w0001/a000` UNSUPPORTED_RULE｜技能=好施
- 可观察状态：回合=None｜鲁肃(HP=4/4,存活=True,装备=无)；孟获(HP=4/4,存活=True,装备=无)；袁绍(HP=4/4,存活=True,装备=无)；卧龙诸葛(HP=4/4,存活=True,装备=无)
- 判定结果：valid=False｜flags=['UNSUPPORTED_RULE']
  - 原因：涉及未通过 Executable IR 的技能/虚拟牌：好施 → 该决策点不得进入训练集（§16/§17）
  - failure_module=skill_ir（Executable IR 覆盖不足）｜parser_gap=False｜skill_ir_gap=True｜log_info_insufficient=False
  - 建议修复：补写对应技能的解析模式使其产出 Executable IR（§17 真实日志驱动补规则）

## 124. `tag_10matches__m09:w0002`

- 决策窗口：`PLAY_PHASE_ACTION`｜phase=`PLAY`｜round=1｜line=5
- 行动者：鲁肃（鲁肃 / g242）
- 实际动作（observed_log）：`USE_CARD`｜牌=杀｜目标=袁绍
  - 原始日志行：`[MATCH 09][第一轮][EVENT 003] 鲁肃选择不发动好施，避免把牌交给手牌最少的敌人；缔盟以两张成本交换队友两张与袁绍四张手牌，再杀袁绍，4→3。`
- Legal Action 匹配：**NONE**｜候选完备度=PARTIAL_OBSERVABLE_ONLY
- 合法候选（1 条，observable-only）：
  - `w0002/a000` END_PLAY_PHASE
- 可观察状态：回合=None｜鲁肃(HP=4/4,存活=True,装备=无)；孟获(HP=4/4,存活=True,装备=无)；袁绍(HP=4/4,存活=True,装备=无)；卧龙诸葛(HP=4/4,存活=True,装备=无)
- 判定结果：valid=True｜flags=['OK']
  - failure_module=None｜parser_gap=False｜skill_ir_gap=False｜log_info_insufficient=False

## 125. `tag_10matches__m09:w0003`

- 决策窗口：`PLAY_PHASE_ACTION`｜phase=`PLAY`｜round=1｜line=6
- 行动者：孟获（孟获 / g240）
- 实际动作（observed_log）：`USE_CARD`｜牌=杀｜目标=卧龙诸葛
  - 原始日志行：`[MATCH 09][第一轮][EVENT 004] 孟获发动首次再起亮一张、选择其颜色获得该牌；杀卧龙，八阵红色判定成功抵消。`
- Legal Action 匹配：**NONE**｜候选完备度=PARTIAL_OBSERVABLE_ONLY
- 合法候选（1 条，observable-only）：
  - `w0003/a000` END_PLAY_PHASE
- 可观察状态：回合=鲁肃｜鲁肃(HP=4/4,存活=True,装备=无)；孟获(HP=4/4,存活=True,装备=无)；袁绍(HP=3/4,存活=True,装备=无)；卧龙诸葛(HP=4/4,存活=True,装备=无)
- 判定结果：valid=True｜flags=['OK']
  - failure_module=None｜parser_gap=False｜skill_ir_gap=False｜log_info_insufficient=False

## 126. `tag_10matches__m09:w0004`

- 决策窗口：`PLAY_PHASE_ACTION`｜phase=`PLAY`｜round=2｜line=9
- 行动者：鲁肃（鲁肃 / g242）
- 实际动作（observed_log）：`USE_CARD`｜牌=杀｜目标=袁绍
  - 原始日志行：`[MATCH 09][第二轮][EVENT 007] 鲁肃杀袁绍，2→1。`
- Legal Action 匹配：**NONE**｜候选完备度=PARTIAL_OBSERVABLE_ONLY
- 合法候选（1 条，observable-only）：
  - `w0004/a000` END_PLAY_PHASE
- 可观察状态：回合=孟获｜鲁肃(HP=4/4,存活=True,装备=无)；孟获(HP=3/4,存活=True,装备=无)；袁绍(HP=2/4,存活=True,装备=无)；卧龙诸葛(HP=4/4,存活=True,装备=无)
- 判定结果：valid=True｜flags=['OK']
  - failure_module=None｜parser_gap=False｜skill_ir_gap=False｜log_info_insufficient=False

## 127. `tag_10matches__m09:w0005`

- 决策窗口：`PLAY_PHASE_ACTION`｜phase=`PLAY`｜round=2｜line=10
- 行动者：孟获（孟获 / g240）
- 实际动作（observed_log）：`USE_CARD`｜牌=杀｜目标=鲁肃
  - 原始日志行：`[MATCH 09][第二轮][EVENT 008] 孟获杀鲁肃，4→3。`
- Legal Action 匹配：**NONE**｜候选完备度=PARTIAL_OBSERVABLE_ONLY
- 合法候选（1 条，observable-only）：
  - `w0005/a000` END_PLAY_PHASE
- 可观察状态：回合=鲁肃｜鲁肃(HP=4/4,存活=True,装备=无)；孟获(HP=3/4,存活=True,装备=无)；袁绍(HP=1/4,存活=True,装备=无)；卧龙诸葛(HP=4/4,存活=True,装备=无)
- 判定结果：valid=True｜flags=['OK']
  - failure_module=None｜parser_gap=False｜skill_ir_gap=False｜log_info_insufficient=False

## 128. `tag_10matches__m09:w0006`

- 决策窗口：`PLAY_PHASE_ACTION`｜phase=`PLAY`｜round=2｜line=11
- 行动者：袁绍（袁绍 / g248）
- 实际动作（observed_log）：`USE_CARD`｜牌=杀｜目标=鲁肃
  - 原始日志行：`[MATCH 09][第二轮][EVENT 009] 袁绍本轮不乱击，避免继续打伤队友，杀鲁肃被闪抵消。`
- Legal Action 匹配：**NONE**｜候选完备度=PARTIAL_OBSERVABLE_ONLY
- 合法候选（2 条，observable-only）：
  - `w0006/a000` SKILL_ACTIVATE｜技能=乱击
  - `w0006/a001` END_PLAY_PHASE
- 可观察状态：回合=孟获｜鲁肃(HP=3/4,存活=True,装备=无)；孟获(HP=3/4,存活=True,装备=无)；袁绍(HP=1/4,存活=True,装备=无)；卧龙诸葛(HP=4/4,存活=True,装备=无)
- 判定结果：valid=True｜flags=['OK']
  - failure_module=None｜parser_gap=False｜skill_ir_gap=False｜log_info_insufficient=False

## 129. `tag_10matches__m09:w0007`

- 决策窗口：`PLAY_PHASE_ACTION`｜phase=`PLAY`｜round=3｜line=13
- 行动者：鲁肃（鲁肃 / g242）
- 实际动作（observed_log）：`USE_CARD`｜牌=南蛮
  - 原始日志行：`[MATCH 09][第三轮][EVENT 011] 鲁肃使用南蛮：孟获免疫；卧龙打出杀响应。`
- Legal Action 匹配：**NONE**｜候选完备度=PARTIAL_OBSERVABLE_ONLY
- 合法候选（1 条，observable-only）：
  - `w0007/a000` END_PLAY_PHASE
- 可观察状态：回合=袁绍｜鲁肃(HP=3/4,存活=True,装备=无)；孟获(HP=3/4,存活=True,装备=无)；袁绍(HP=0/4,存活=False,装备=无)；卧龙诸葛(HP=4/4,存活=True,装备=无)
- 判定结果：valid=True｜flags=['OK']
  - failure_module=None｜parser_gap=False｜skill_ir_gap=False｜log_info_insufficient=False

## 130. `tag_10matches__m09:w0008`

- 决策窗口：`PLAY_PHASE_ACTION`｜phase=`PLAY`｜round=3｜line=13
- 行动者：卧龙诸葛（卧龙诸葛 / g243）
- 实际动作（observed_log）：`USE_CARD`｜牌=杀
  - 原始日志行：`[MATCH 09][第三轮][EVENT 011] 鲁肃使用南蛮：孟获免疫；卧龙打出杀响应。`
- Legal Action 匹配：**NONE**｜候选完备度=PARTIAL_OBSERVABLE_ONLY
- 合法候选（3 条，observable-only）：
  - `w0008/a000` SKILL_ACTIVATE｜技能=火计
  - `w0008/a001` SKILL_ACTIVATE｜技能=看破
  - `w0008/a002` END_PLAY_PHASE
- 可观察状态：回合=袁绍｜鲁肃(HP=3/4,存活=True,装备=无)；孟获(HP=3/4,存活=True,装备=无)；袁绍(HP=0/4,存活=False,装备=无)；卧龙诸葛(HP=4/4,存活=True,装备=无)
- 判定结果：valid=True｜flags=['OK']
  - failure_module=None｜parser_gap=False｜skill_ir_gap=False｜log_info_insufficient=False

## 131. `tag_10matches__m09:w0009`

- 决策窗口：`PLAY_PHASE_ACTION`｜phase=`PLAY`｜round=3｜line=14
- 行动者：鲁肃（鲁肃 / g242）
- 实际动作（observed_log）：`USE_CARD`｜牌=杀｜目标=孟获
  - 原始日志行：`[MATCH 09][第三轮][EVENT 012] 鲁肃再杀孟获，3→2。`
- Legal Action 匹配：**NONE**｜候选完备度=PARTIAL_OBSERVABLE_ONLY
- 合法候选（1 条，observable-only）：
  - `w0009/a000` END_PLAY_PHASE
- 可观察状态：回合=卧龙诸葛｜鲁肃(HP=3/4,存活=True,装备=无)；孟获(HP=3/4,存活=True,装备=无)；袁绍(HP=0/4,存活=False,装备=无)；卧龙诸葛(HP=4/4,存活=True,装备=无)
- 判定结果：valid=True｜flags=['OK']
  - failure_module=None｜parser_gap=False｜skill_ir_gap=False｜log_info_insufficient=False

## 132. `tag_10matches__m09:w0010`

- 决策窗口：`PLAY_PHASE_ACTION`｜phase=`PLAY`｜round=3｜line=15
- 行动者：孟获（孟获 / g240）
- 实际动作（observed_log）：`USE_CARD`｜牌=杀｜目标=鲁肃
  - 原始日志行：`[MATCH 09][第三轮][EVENT 013] 孟获杀鲁肃，被闪抵消。`
- Legal Action 匹配：**NONE**｜候选完备度=PARTIAL_OBSERVABLE_ONLY
- 合法候选（1 条，observable-only）：
  - `w0010/a000` END_PLAY_PHASE
- 可观察状态：回合=鲁肃｜鲁肃(HP=3/4,存活=True,装备=无)；孟获(HP=2/4,存活=True,装备=无)；袁绍(HP=0/4,存活=False,装备=无)；卧龙诸葛(HP=4/4,存活=True,装备=无)
- 判定结果：valid=True｜flags=['OK']
  - failure_module=None｜parser_gap=False｜skill_ir_gap=False｜log_info_insufficient=False

## 133. `tag_10matches__m09:w0011`

- 决策窗口：`PLAY_PHASE_ACTION`｜phase=`PLAY`｜round=4｜line=17
- 行动者：鲁肃（鲁肃 / g242）
- 实际动作（observed_log）：`USE_CARD`｜牌=杀｜目标=孟获
  - 原始日志行：`[MATCH 09][第四轮][EVENT 015] 鲁肃杀孟获，1→0且救援失败，A队获胜。`
- Legal Action 匹配：**NONE**｜候选完备度=PARTIAL_OBSERVABLE_ONLY
- 合法候选（1 条，observable-only）：
  - `w0011/a000` END_PLAY_PHASE
- 可观察状态：回合=孟获｜鲁肃(HP=3/4,存活=True,装备=无)；孟获(HP=1/4,存活=True,装备=无)；袁绍(HP=0/4,存活=False,装备=无)；卧龙诸葛(HP=4/4,存活=True,装备=无)
- 判定结果：valid=True｜flags=['OK']
  - failure_module=None｜parser_gap=False｜skill_ir_gap=False｜log_info_insufficient=False

## 134. `tag_10matches__m10:w0001`

- 决策窗口：`PLAY_PHASE_ACTION`｜phase=`PLAY`｜round=1｜line=6
- 行动者：贾诩（贾诩 / g241）
- 实际动作（observed_log）：`USE_CARD`｜牌=杀｜目标=曹操
  - 原始日志行：`[MATCH 10][第一轮][EVENT 004] 贾诩出牌开始令曹操4→3，杀曹操使其3→2；出牌结束曹操2→3。`
- Legal Action 匹配：**NONE**｜候选完备度=PARTIAL_OBSERVABLE_ONLY
- 合法候选（1 条，observable-only）：
  - `w0001/a000` END_PLAY_PHASE
- 可观察状态：回合=None｜庞统(HP=4/4,存活=True,装备=无)；贾诩(HP=4/4,存活=True,装备=无)；颜良文丑(HP=4/4,存活=True,装备=无)；曹操(HP=4/4,存活=True,装备=无)
- 判定结果：valid=True｜flags=['OK']
  - failure_module=None｜parser_gap=False｜skill_ir_gap=False｜log_info_insufficient=False

## 135. `tag_10matches__m10:w0002`

- 决策窗口：`PLAY_PHASE_ACTION`｜phase=`PLAY`｜round=1｜line=7
- 行动者：颜良文丑（颜良文丑 / g249）
- 实际动作（observed_log）：`USE_CARD`｜牌=决斗｜目标=曹操
  - 原始日志行：`[MATCH 10][第一轮][EVENT 005] 颜良文丑双雄展示两牌获得黑牌，以红牌当决斗曹操；曹操先打杀，颜良文丑再打杀，曹操无第二杀，3→2。`
- Legal Action 匹配：**NONE**｜候选完备度=PARTIAL_OBSERVABLE_ONLY
- 合法候选（1 条，observable-only）：
  - `w0002/a000` END_PLAY_PHASE
- 可观察状态：回合=贾诩｜庞统(HP=4/4,存活=True,装备=无)；贾诩(HP=4/4,存活=True,装备=无)；颜良文丑(HP=4/4,存活=True,装备=无)；曹操(HP=3/4,存活=True,装备=无)
- 判定结果：valid=True｜flags=['OK']
  - failure_module=None｜parser_gap=False｜skill_ir_gap=False｜log_info_insufficient=False

## 136. `tag_10matches__m10:w0003`

- 决策窗口：`PLAY_PHASE_ACTION`｜phase=`PLAY`｜round=1｜line=8
- 行动者：曹操（曹操 / g003）
- 实际动作（observed_log）：`USE_CARD`｜牌=火杀｜目标=贾诩
  - 原始日志行：`[MATCH 10][第一轮][EVENT 006] 曹操火杀贾诩，贾诩4→3，火伤传导颜良文丑4→3，两人解除连环；曹操回合内发动奸雄获得本次火杀，同名本轮不再重复获得。`
- Legal Action 匹配：**NONE**｜候选完备度=PARTIAL_OBSERVABLE_ONLY
- 合法候选（1 条，observable-only）：
  - `w0003/a000` END_PLAY_PHASE
- 可观察状态：回合=颜良文丑｜庞统(HP=4/4,存活=True,装备=无)；贾诩(HP=4/4,存活=True,装备=无)；颜良文丑(HP=4/4,存活=True,装备=无)；曹操(HP=2/4,存活=True,装备=无)
- 判定结果：valid=True｜flags=['OK']
  - failure_module=None｜parser_gap=False｜skill_ir_gap=False｜log_info_insufficient=False

## 137. `tag_10matches__m10:w0004`

- 决策窗口：`SKILL_ACTIVATION`｜phase=`UNKNOWN`｜round=1｜line=8
- 行动者：曹操（曹操 / g003）
- 实际动作（observed_log）：`SKILL_ACTIVATE`｜技能=奸雄
  - 原始日志行：`[MATCH 10][第一轮][EVENT 006] 曹操火杀贾诩，贾诩4→3，火伤传导颜良文丑4→3，两人解除连环；曹操回合内发动奸雄获得本次火杀，同名本轮不再重复获得。`
- Legal Action 匹配：**UNSUPPORTED**｜候选完备度=UNAVAILABLE
- 合法候选（1 条，observable-only）：
  - `w0004/a000` UNSUPPORTED_RULE｜技能=奸雄
- 可观察状态：回合=颜良文丑｜庞统(HP=4/4,存活=True,装备=无)；贾诩(HP=4/4,存活=True,装备=无)；颜良文丑(HP=4/4,存活=True,装备=无)；曹操(HP=2/4,存活=True,装备=无)
- 判定结果：valid=False｜flags=['UNSUPPORTED_RULE']
  - 原因：涉及未通过 Executable IR 的技能/虚拟牌：奸雄 → 该决策点不得进入训练集（§16/§17）
  - failure_module=skill_ir（Executable IR 覆盖不足）｜parser_gap=False｜skill_ir_gap=True｜log_info_insufficient=False
  - 建议修复：补写对应技能的解析模式使其产出 Executable IR（§17 真实日志驱动补规则）

## 138. `tag_10matches__m10:w0005`

- 决策窗口：`PLAY_PHASE_ACTION`｜phase=`PLAY`｜round=2｜line=9
- 行动者：庞统（庞统 / g246）
- 实际动作（observed_log）：`USE_CARD`｜牌=杀｜目标=贾诩
  - 原始日志行：`[MATCH 10][第二轮][EVENT 007] 庞统杀贾诩，3→2。`
- Legal Action 匹配：**NONE**｜候选完备度=PARTIAL_OBSERVABLE_ONLY
- 合法候选（1 条，observable-only）：
  - `w0005/a000` END_PLAY_PHASE
- 可观察状态：回合=曹操｜庞统(HP=4/4,存活=True,装备=无)；贾诩(HP=3/4,存活=True,装备=无)；颜良文丑(HP=3/4,存活=True,装备=无)；曹操(HP=2/4,存活=True,装备=无)
- 判定结果：valid=True｜flags=['OK']
  - failure_module=None｜parser_gap=False｜skill_ir_gap=False｜log_info_insufficient=False

## 139. `tag_10matches__m10:w0006`

- 决策窗口：`PLAY_PHASE_ACTION`｜phase=`PLAY`｜round=2｜line=10
- 行动者：曹操（曹操 / g003）
- 实际动作（observed_log）：`USE_CARD`｜牌=杀｜目标=庞统
  - 原始日志行：`[MATCH 10][第二轮][EVENT 008] 贾诩出牌开始令曹操2→1，杀庞统使其4→3；结束曹操1→2。`
- Legal Action 匹配：**NONE**｜候选完备度=PARTIAL_OBSERVABLE_ONLY
- 合法候选（1 条，observable-only）：
  - `w0006/a000` END_PLAY_PHASE
- 可观察状态：回合=庞统｜庞统(HP=4/4,存活=True,装备=无)；贾诩(HP=2/4,存活=True,装备=无)；颜良文丑(HP=3/4,存活=True,装备=无)；曹操(HP=2/4,存活=True,装备=无)
- 判定结果：valid=True｜flags=['OK']
  - failure_module=None｜parser_gap=False｜skill_ir_gap=False｜log_info_insufficient=False

## 140. `tag_10matches__m10:w0007`

- 决策窗口：`PLAY_PHASE_ACTION`｜phase=`PLAY`｜round=2｜line=11
- 行动者：颜良文丑（颜良文丑 / g249）
- 实际动作（observed_log）：`USE_CARD`｜牌=决斗｜目标=庞统
  - 原始日志行：`[MATCH 10][第二轮][EVENT 009] 颜良文丑双雄后转决斗庞统，庞统先响应一杀，下一轮无杀，3→2。`
- Legal Action 匹配：**NONE**｜候选完备度=PARTIAL_OBSERVABLE_ONLY
- 合法候选（1 条，observable-only）：
  - `w0007/a000` END_PLAY_PHASE
- 可观察状态：回合=曹操｜庞统(HP=3/4,存活=True,装备=无)；贾诩(HP=2/4,存活=True,装备=无)；颜良文丑(HP=3/4,存活=True,装备=无)；曹操(HP=2/4,存活=True,装备=无)
- 判定结果：valid=True｜flags=['OK']
  - failure_module=None｜parser_gap=False｜skill_ir_gap=False｜log_info_insufficient=False

## 141. `tag_10matches__m10:w0008`

- 决策窗口：`PLAY_PHASE_ACTION`｜phase=`PLAY`｜round=2｜line=12
- 行动者：曹操（曹操 / g003）
- 实际动作（observed_log）：`USE_CARD`｜牌=杀｜目标=颜良文丑
  - 原始日志行：`[MATCH 10][第二轮][EVENT 010] 曹操杀颜良文丑，3→2并奸雄取得本次杀。`
- Legal Action 匹配：**NONE**｜候选完备度=PARTIAL_OBSERVABLE_ONLY
- 合法候选（1 条，observable-only）：
  - `w0008/a000` END_PLAY_PHASE
- 可观察状态：回合=颜良文丑｜庞统(HP=2/4,存活=True,装备=无)；贾诩(HP=2/4,存活=True,装备=无)；颜良文丑(HP=3/4,存活=True,装备=无)；曹操(HP=2/4,存活=True,装备=无)
- 判定结果：valid=True｜flags=['OK']
  - failure_module=None｜parser_gap=False｜skill_ir_gap=False｜log_info_insufficient=False

## 142. `tag_10matches__m10:w0009`

- 决策窗口：`PLAY_PHASE_ACTION`｜phase=`PLAY`｜round=3｜line=13
- 行动者：庞统（庞统 / g246）
- 实际动作（observed_log）：`USE_CARD`｜牌=杀｜目标=贾诩
  - 原始日志行：`[MATCH 10][第三轮][EVENT 011] 庞统杀贾诩，被闪抵消。`
- Legal Action 匹配：**NONE**｜候选完备度=PARTIAL_OBSERVABLE_ONLY
- 合法候选（1 条，observable-only）：
  - `w0009/a000` END_PLAY_PHASE
- 可观察状态：回合=曹操｜庞统(HP=2/4,存活=True,装备=无)；贾诩(HP=2/4,存活=True,装备=无)；颜良文丑(HP=2/4,存活=True,装备=无)；曹操(HP=2/4,存活=True,装备=无)
- 判定结果：valid=True｜flags=['OK']
  - failure_module=None｜parser_gap=False｜skill_ir_gap=False｜log_info_insufficient=False

## 143. `tag_10matches__m10:w0010`

- 决策窗口：`PLAY_PHASE_ACTION`｜phase=`PLAY`｜round=3｜line=14
- 行动者：贾诩（贾诩 / g241）
- 实际动作（observed_log）：`USE_CARD`｜牌=杀｜目标=庞统
  - 原始日志行：`[MATCH 10][第三轮][EVENT 012] 贾诩出牌开始令庞统2→1；杀庞统造成1伤进入濒死，庞统发动涅槃：弃区域牌、摸三张、体力回至3，此后其伤害视为火焰。`
- Legal Action 匹配：**NONE**｜候选完备度=PARTIAL_OBSERVABLE_ONLY
- 合法候选（1 条，observable-only）：
  - `w0010/a000` END_PLAY_PHASE
- 可观察状态：回合=庞统｜庞统(HP=2/4,存活=True,装备=无)；贾诩(HP=2/4,存活=True,装备=无)；颜良文丑(HP=2/4,存活=True,装备=无)；曹操(HP=2/4,存活=True,装备=无)
- 判定结果：valid=True｜flags=['OK']
  - failure_module=None｜parser_gap=False｜skill_ir_gap=False｜log_info_insufficient=False

## 144. `tag_10matches__m10:w0011`

- 决策窗口：`SKILL_ACTIVATION`｜phase=`UNKNOWN`｜round=3｜line=14
- 行动者：庞统（庞统 / g246）
- 实际动作（observed_log）：`SKILL_ACTIVATE`｜技能=涅槃
  - 原始日志行：`[MATCH 10][第三轮][EVENT 012] 贾诩出牌开始令庞统2→1；杀庞统造成1伤进入濒死，庞统发动涅槃：弃区域牌、摸三张、体力回至3，此后其伤害视为火焰。`
- Legal Action 匹配：**UNSUPPORTED**｜候选完备度=UNAVAILABLE
- 合法候选（1 条，observable-only）：
  - `w0011/a000` UNSUPPORTED_RULE｜技能=涅槃
- 可观察状态：回合=庞统｜庞统(HP=2/4,存活=True,装备=无)；贾诩(HP=2/4,存活=True,装备=无)；颜良文丑(HP=2/4,存活=True,装备=无)；曹操(HP=2/4,存活=True,装备=无)
- 判定结果：valid=False｜flags=['UNSUPPORTED_RULE']
  - 原因：涉及未通过 Executable IR 的技能/虚拟牌：涅槃 → 该决策点不得进入训练集（§16/§17）
  - failure_module=skill_ir（Executable IR 覆盖不足）｜parser_gap=False｜skill_ir_gap=True｜log_info_insufficient=False
  - 建议修复：补写对应技能的解析模式使其产出 Executable IR（§17 真实日志驱动补规则）

## 145. `tag_10matches__m10:w0012`

- 决策窗口：`PLAY_PHASE_ACTION`｜phase=`PLAY`｜round=3｜line=16
- 行动者：颜良文丑（颜良文丑 / g249）
- 实际动作（observed_log）：`USE_CARD`｜牌=决斗｜目标=曹操
  - 原始日志行：`[MATCH 10][第三轮][EVENT 014] 颜良文丑决斗曹操，曹操先响应失败，2→1。`
- Legal Action 匹配：**NONE**｜候选完备度=PARTIAL_OBSERVABLE_ONLY
- 合法候选（1 条，observable-only）：
  - `w0012/a000` END_PLAY_PHASE
- 可观察状态：回合=庞统｜庞统(HP=4/4,存活=True,装备=无)；贾诩(HP=2/4,存活=True,装备=无)；颜良文丑(HP=2/4,存活=True,装备=无)；曹操(HP=2/4,存活=True,装备=无)
- 判定结果：valid=True｜flags=['OK']
  - failure_module=None｜parser_gap=False｜skill_ir_gap=False｜log_info_insufficient=False

## 146. `tag_10matches__m10:w0013`

- 决策窗口：`PLAY_PHASE_ACTION`｜phase=`PLAY`｜round=3｜line=17
- 行动者：曹操（曹操 / g003）
- 实际动作（observed_log）：`USE_CARD`｜牌=杀｜目标=颜良文丑
  - 原始日志行：`[MATCH 10][第三轮][EVENT 015] 曹操用桃1→2，杀颜良文丑，2→1并奸雄回收。`
- Legal Action 匹配：**NONE**｜候选完备度=PARTIAL_OBSERVABLE_ONLY
- 合法候选（1 条，observable-only）：
  - `w0013/a000` END_PLAY_PHASE
- 可观察状态：回合=颜良文丑｜庞统(HP=4/4,存活=True,装备=无)；贾诩(HP=2/4,存活=True,装备=无)；颜良文丑(HP=2/4,存活=True,装备=无)；曹操(HP=1/4,存活=True,装备=无)
- 判定结果：valid=True｜flags=['OK']
  - failure_module=None｜parser_gap=False｜skill_ir_gap=False｜log_info_insufficient=False

## 147. `tag_10matches__m10:w0014`

- 决策窗口：`PLAY_PHASE_ACTION`｜phase=`PLAY`｜round=4｜line=18
- 行动者：庞统（庞统 / g246）
- 实际动作（observed_log）：`USE_CARD`｜牌=杀｜目标=贾诩
  - 原始日志行：`[MATCH 10][第四轮][EVENT 016] 庞统梅花牌连环两名敌人，再用杀贾诩，因涅槃效果视为火伤：贾诩2→1，颜良文丑1→0；颜良文丑自己用桃0→1，两人解除连环。`
- Legal Action 匹配：**NONE**｜候选完备度=PARTIAL_OBSERVABLE_ONLY
- 合法候选（1 条，observable-only）：
  - `w0014/a000` END_PLAY_PHASE
- 可观察状态：回合=曹操｜庞统(HP=4/4,存活=True,装备=无)；贾诩(HP=2/4,存活=True,装备=无)；颜良文丑(HP=1/4,存活=True,装备=无)；曹操(HP=2/4,存活=True,装备=无)
- 判定结果：valid=True｜flags=['OK']
  - failure_module=None｜parser_gap=False｜skill_ir_gap=False｜log_info_insufficient=False

## 148. `tag_10matches__m10:w0015`

- 决策窗口：`PLAY_PHASE_ACTION`｜phase=`PLAY`｜round=4｜line=19
- 行动者：贾诩（贾诩 / g241）
- 实际动作（observed_log）：`USE_CARD`｜牌=杀｜目标=曹操
  - 原始日志行：`[MATCH 10][第四轮][EVENT 017] 贾诩出牌开始令曹操2→1，杀曹操1→0；完杀下庞统即便有桃也不能救，曹操无桃死亡，庞统摸三张。`
- Legal Action 匹配：**NONE**｜候选完备度=PARTIAL_OBSERVABLE_ONLY
- 合法候选（1 条，observable-only）：
  - `w0015/a000` END_PLAY_PHASE
- 可观察状态：回合=庞统｜庞统(HP=4/4,存活=True,装备=无)；贾诩(HP=1/4,存活=True,装备=无)；颜良文丑(HP=1/4,存活=True,装备=无)；曹操(HP=2/4,存活=True,装备=无)
- 判定结果：valid=True｜flags=['OK']
  - failure_module=None｜parser_gap=False｜skill_ir_gap=False｜log_info_insufficient=False

## 149. `tag_10matches__m10:w0016`

- 决策窗口：`PLAY_PHASE_ACTION`｜phase=`PLAY`｜round=4｜line=21
- 行动者：颜良文丑（颜良文丑 / g249）
- 实际动作（observed_log）：`USE_CARD`｜牌=决斗｜目标=庞统
  - 原始日志行：`[MATCH 10][第四轮][EVENT 019] 颜良文丑决斗庞统，庞统4→3。`
- Legal Action 匹配：**NONE**｜候选完备度=PARTIAL_OBSERVABLE_ONLY
- 合法候选（1 条，observable-only）：
  - `w0016/a000` END_PLAY_PHASE
- 可观察状态：回合=贾诩｜庞统(HP=4/4,存活=True,装备=无)；贾诩(HP=1/4,存活=True,装备=无)；颜良文丑(HP=1/4,存活=True,装备=无)；曹操(HP=0/4,存活=False,装备=无)
- 判定结果：valid=True｜flags=['OK']
  - failure_module=None｜parser_gap=False｜skill_ir_gap=False｜log_info_insufficient=False

## 150. `tag_10matches__m10:w0017`

- 决策窗口：`PLAY_PHASE_ACTION`｜phase=`PLAY`｜round=5｜line=22
- 行动者：庞统（庞统 / g246）
- 实际动作（observed_log）：`USE_CARD`｜牌=杀｜目标=贾诩
  - 原始日志行：`[MATCH 10][第五轮][EVENT 020] 庞统杀贾诩，被闪抵消。`
- Legal Action 匹配：**NONE**｜候选完备度=PARTIAL_OBSERVABLE_ONLY
- 合法候选（1 条，observable-only）：
  - `w0017/a000` END_PLAY_PHASE
- 可观察状态：回合=颜良文丑｜庞统(HP=3/4,存活=True,装备=无)；贾诩(HP=1/4,存活=True,装备=无)；颜良文丑(HP=1/4,存活=True,装备=无)；曹操(HP=0/4,存活=False,装备=无)
- 判定结果：valid=True｜flags=['OK']
  - failure_module=None｜parser_gap=False｜skill_ir_gap=False｜log_info_insufficient=False

---

## 抽检结论

- 满足 §30-12（≥20 条可读真实样本）：实得 150 条。
- 所有样本均忠实映射原始日志行，未出现伪造的 state / legal_actions / 结果。
