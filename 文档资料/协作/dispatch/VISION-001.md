# VISION-001 正式开发
状态RUNNING；运行代码写入槽1，最多与rules并行。先读CONTROL-001及pipeline_contracts.py。
写入：屏幕桥接/video_source.py、frame_buffer.py、scene_layout.py、region_observer.py、capture_backends/、vision_backends/、vision_training/；测试/test_video_source*.py、test_vision_backends*.py、test_vision_training*.py；本角色报告与对局记录/协作开发/vision。
本轮不改已有卡牌数据/board/recognition/local_ocr、共同合同、依赖及注册任务文件。复用可只读调用，不接15秒阻塞OCR。
实现本地视频入口：单独PTS时域、session/frame稳定序号、EOF/坏路径/非递增时间拒绝、有限缓冲丢帧记录、变化区域入口；保留模板基线和本地学习backend接口，不安装/下载/长训练。
补标注/分组合同：视频哈希、完整对局group_id、复核状态、独立划分防同场泄漏；5段视频未收到，明确未测真实准确率。
环境探针按已有报告复用，避免重复昂贵检查。有限生成视频/合成帧测试入口、时间、缓冲和拒绝条件；offline_test明确文件，输出证据。
交付后更新reports/vision.md为READY_FOR_REVIEW，列实际接口、文件、测试、缺口，不修改他人报告；不要自行续占槽或扩大范围。总控将读取结果与派后续任务。
