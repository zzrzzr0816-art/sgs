# VISION-003

状态：READY_FOR_REVIEW；日期：2026-10-16；释放代码槽1。VISION-001/002既有证据保留。

实际写入：屏幕桥接/scene_layout.py、vision_backends/recording_layout.py、测试/test_real_video_layout.py；本报告及对局记录/协作开发/vision/real-video-baseline/。未改cards、公共合同、pipeline、依赖和他人文件。

范围：仅V01，固定24帧识别+首4帧解码+总控4图预览，最多32个不同真实帧；其他11段未用于识别/调参。同场未复核，training_eligible=false。恢复后未重采样/重跑24帧，只汇总既有JSON与目视核对既有失败图。

API：v01_layout()给出432×960原坐标顶栏/四人位置/手牌/技能/未标定提示区；RecordingHandBackend(owner=显式P1–P4)仅出CARD候选/未知。CropTranslation将原图(0,814,300,950)按x'=x+6、y'=y−177平移到旧画布，无拉伸/插值；source_to_canvas/canvas_to_source只映射真实裁剪像素。检测bbox映回原图，PTS、原始ticks/time_base、误差和转换版本保留。四人区仅位置槽，不推断席位、技能、HP或事件。

结果：旧基线24/24布局拒绝。V1仅5/24帧有几何输出，V2增加稀疏成对竖边后19/24帧有输出；共59条文字条，27 CANDIDATE、32 UNKNOWN。V1/V2原始JSONL和result、comparison.json、failure-buckets.json均保存。这些不是准确率/召回率，几何假阳性未逐框量化。4帧匹配界面无输出；54.5秒真实手牌倾斜仍漏检；54.433秒可见K/7/6被暂读为4/J/9且均UNKNOWN。选择弹窗、求救/阵亡/目标线和遮挡未自动处理，空输出不等于无牌。

耗时：V2单帧中位21.24ms/P95 29.33ms/最大583.90ms，24帧合计1.039秒；哈希+PTS索引+首4帧解码3.888秒。非实机全链路证明，子进程网络未独立审计。

测试：上一轮offline_test明确运行test_real_video_layout、test_video_source、test_vision_backends、test_pipeline_entry，66 passed/4.04秒、当前进程网络尝试/连接0；本次恢复未重复运行。详情/API在证据目录README。待总控接CLI及审查，未训练/下载/API/采屏点击，无独立测试集或识别准确率证明。
