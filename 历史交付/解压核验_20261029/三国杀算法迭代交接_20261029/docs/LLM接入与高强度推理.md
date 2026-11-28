# LLM接入与高强度推理

停止扩展武将标签，保留当前技能原文、团队账目、方案比较与局势信息作为模型输入。

两个命令入口当前默认LLM模式：`python -m decision_engine`接收观察JSON/JSONL；`python -m decision_engine.match_demo --progress --output logs/高强度对局`运行四玩家离线对局。必须先配置API，缺配置会明确报错，不默认使用基础评分。只有显式`--heuristic`才使用演示评分模式。

兼容已有`DEEPSEEK_API_KEY`和`DEEPSEEK_BASE_URL`，也可配置`SGS_AI_API_KEY`、`SGS_AI_BASE_URL`、`SGS_AI_MODEL`。密钥只从环境读取，不写日志。默认模型名`deepseek-flash`，官方DeepSeek端点开启thinking，规划和最终决策均用`reasoning_effort=high`，每次最多32768输出token（含推理），等待上限120秒。低强度或其他配置只有显式环境覆盖才启用。

可选环境参数：

|变量|默认值|说明|
|---|---|---|
|SGS_AI_REASONING_EFFORT|high|low/high/max，由具体供应商支持决定|
|SGS_AI_REASONING_MAX_TOKENS|32768|规划与最终决策单次输出预算|
|SGS_AI_REASONING_TIMEOUT|120|单次请求超时秒数|
|SGS_AI_REASONING_PROTOCOL|auto|官方DeepSeek自动识别；其他端点须明确配置deepseek或reasoning_effort协议并确认模型支持|

其他端点不会静默关闭推理继续行动；`auto`下未知真实端点会停止并要求显式协议。协议参数只能表示已请求推理，不保证任意供应商真实执行。当前真实验证使用官方DeepSeek。

主决策入口和严格对局在超时、非法候选、结构错误或预算不足时停止，不回退简单评分。LLM决策不附基础评分当作胜率。唯一合法动作无需模型选择。仍校验规则合法性、原文版本和观察时效，短响应窗口不能因高强度模式被延长；高强度请求未必能在真实客户端的时限内完成。

每步围绕团队获胜比较不同合法起手、敌方合理反制、当前可兑现的击杀/保护与未来资源机会；不把能出牌、摸牌数量或个人存活当作单独胜利指标。记录可审查的方案摘要、用量和请求配置，不保存模型原始私有推理文本。不保证模型永不犯错或最高胜率。

官方依据：https://api-docs.deepseek.com/guides/thinking_mode/ 、https://api-docs.deepseek.com/api/create-chat-completion/ 。

本轮真实API验证：烈弓局面选择对1血2手牌张飞出杀；自火攻支付选择放弃；顺手/制衡比较局面选择先火攻敌方张飞而非弃顺手制衡。后者是合法策略选择，并不能由单次探针证明优于先顺手。所有完成请求记录high与reasoning_observed=true，零评分回退。较复杂局面单次规划和决策各约77至80秒，不能宣称满足真实客户端短时限；局面摘要仍出现个别未来手牌数量表述不准确，高强度配置不是零错误保证。

完整回归179项，176通过，另3项已有将池同步检查失败：文本235份、目录71条且新来源系列尚未导入；推理与决策相关测试通过。本次没有为通过检查而忽略新文本或扩大分类工作。
