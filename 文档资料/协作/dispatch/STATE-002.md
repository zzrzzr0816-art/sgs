# STATE-002 真实视频人工核验合同与窄事件标签
已收到12段本地视频，清单在对局记录/协作开发/control/video-intake-20261016/manifest.json。授予代码槽2：新屏幕桥接/video_annotation.py、新测试/test_video_annotation.py、reports/state.md与对局记录/协作开发/state/real-video-annotation/。不改现有tracker/event/state/journal/共同合同或其他报告。
本轮开发只用V01；其他11段先隔离，只可静态元数据/同场关系核对，不拿来调参或宣称独立测试。用户只与总控沟通，不向用户要日志面板。来源已明确为视频，不调用远端模型或OCR，不采屏点击。
建立结构化人工核验标签导入/验证模块：视频sha256、原始PTS/帧序号、source=REAL_VIDEO、annotator/review_status、可见/未知、实体材料/转化用途/actor/targets/因果引用、bbox/布局及证据区间。沿用VisionAnnotation分组语义，缺group时不可训练；候选和人工确认来源分开，不把人工标签冒充自动识别输出。输出可与Frame/Observation/Event对照，但不能凭文字自由规则推进世界。
从V01选一个<=15秒的连续片段，最多60张核验帧，人工检查至少一次明确可见出牌/响应或体力变化；先选易确认过程，技能原文缺失不猜。如果从画面无法唯一确定材料/目标/发动原因，就把这些字段明确UNKNOWN，不造准确事件。人工核验时必须查看真实帧（可image工具），不是只看文件名或读取自动候选。
保存标签JSON与紧凑证据图/时间索引；标注accepted字段只限实际目视确认；不输出全段识别率。模块验证同场split、哈希/时间范围、原帧引用、未复核不可训练、未知不默认补值。给总控最小可复现导入例与明确哪些观测仍未实现自动识别。
测试offline_test明确文件。完成报告READY_FOR_REVIEW并释放槽，不擅改其他接口。
