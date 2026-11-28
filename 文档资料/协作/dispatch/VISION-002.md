# VISION-002 正式修复
状态RUNNING，代码槽1，STATE-001已验收释放。仍仅改region_observer.py、frame_buffer.py、测试/test_video_source.py及本角色报告/证据。
按execution独立审查及你的只读建议修复：observer把window_id纳入流身份，换窗直接拒绝；失败先于基线更新。
帧ID采用两层：对VideoSource标准session:数字序号以O(1)序号高水位拒绝远历史重复/倒退；不透明ID采用固定容量recent集合+FIFO（独立于队列消费），至少拒绝连续/近期重复，明确淘汰后不保证全局去重。不可宣称有界缓存保证任意ID全流唯一，不改公共Frame字段。状态层另有会话内全量去重，新视频入口本身标准单调序号。
拒绝不更新时钟、队列、计数和像素基线；补换window、消费/溢出后重名、拒绝后原流可继续、缓存容量与标准远历史重复测试。offline_test明确文件，带pipeline_entry集成测试回归。
完成更新vision报告写READY_FOR_REVIEW，释放槽。

## 同槽补充范围
授予vision_backends/__init__.py与测试/test_vision_backends.py。observe_local应允许声明region内部的检测子bbox，继续拒绝区域/帧外与版本不符；补只读复用cards.read_hand的CalibratedHandBackend，严格431x788已标定布局，owner显式，不默认P3。输出state-observation/1.0 CARD候选，保留原始误差，不升CONFIRMED、不推事件。旧cards.py不修改，无OCR/训练/新依赖；校准或mock仅证映射。总控接CLI。
