"""三国杀 2v2 专用策略模型训练系统 · 第一阶段工程实现。

模块职责（与开发文档章节对应）：
    registry   静态注册表（牌库/武将/技能），P0
    coords     Player/Seat/Relation 三坐标系与距离重算，§4 / §9.6
    primitives §9 十二类原语、SkillMutation、PhaseMutation、CharacterMutation 的数据形态
    rules      基础合法性判断（规则层，不进入模型），§14
    skill_ir   §8 / §24 Skill IR 解析、校验与自动测试生成
    semantic_compiler  §24 混合式语义编译器：技能文本 → Candidate IR（第二条 IR 生产路径）
    ir_gate    §24 Candidate IR → Executable IR 五道门禁（Schema/一致性/引用/自动测试/独立验证）
    ir_verifier §24 第五道门禁：独立验证器（重读原文核对 IR，不信任编译器 evidence）
    gap_taxonomy §24.2 四类缺口分类（PARSER/IR_CAPABILITY/AMBIGUOUS/REFERENCE）
    mutation   §10 武将替换/变身
    logfmt     §6 / P1 原生日志 → Event N + State N
    samples    §18 训练样本构造
    metrics    §22 评测指标
    baselines  §26 P3 三种基线
"""

__all__ = [
    "registry",
    "coords",
    "primitives",
    "rules",
    "skill_ir",
    "semantic_compiler",
    "ir_gate",
    "ir_verifier",
    "gap_taxonomy",
    "mutation",
    "logfmt",
    "samples",
    "metrics",
    "baselines",
]
