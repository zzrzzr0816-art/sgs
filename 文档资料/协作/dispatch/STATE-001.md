# STATE-001 正式开发
状态RUNNING，运行代码槽1；依赖VISION-001已集成复核。
读共同合同、CONTROL-001及vision报告/新模块。写入屏幕桥接/{object_tracker,card_identity,event_assembler,observed_state,world_adapter}.py，并明确授予已有屏幕桥接/journal.py写权（仅新增直接结构化事件入口、保持旧日志接口）；测试/test_{card_tracking,video_events,observed_state}*.py及本角色专用test_structured_journal.py；本角色报告与证据目录。
不改journal_web/共同合同/世界模型/注册表。实现稳定视觉ID、同脸等价组、遮挡/断帧STALE与复现拒绝，牌库容量矛盾仅报告不补造身份。
实现Frame+Observation至ObservedEvent/ObservedState，定义局部观察object_type/visible_fields schema并写入报告供总控CLI消费。未知/候选不升事实；HP数值变化即使确认也不凭空映射DAMAGE。材料注明来源区/track/等价组，转化virtual_use及因果保留同一动作。重复帧/观察/动作拒绝或幂等，不跨会话/时域混合。
Journal直接追加结构化event+当时四人state，使用to_dict持久化不回转自然语言，不重写历史；旧查看器兼容字段如需适配建议写报告，界面由总控处理。world_adapter只输出准备/拒绝与缺失，不能未知套GameWorld默认值。
合成测试换序/遮挡/同脸互换/缺帧/HP未知因果/响应与转化材料/历史不变，跑offline_test明确文件并含旧test_log_journal.py回归。真实视频未到，不报真实识别率。
交付READY_FOR_REVIEW报告，列关键构造/调用签名和最小合成输入。完成即释放槽等总控，不让用户回复。
