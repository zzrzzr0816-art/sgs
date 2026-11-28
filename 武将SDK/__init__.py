"""通用武将模型 SDK。

只做三件事：描述、编译、验收。规则执行仍由 世界模型.GameWorld 与
StandardRuntime 完成；本包不解释技能效果，不持有第二套规则状态。

产物与既有系统完全一致：character-template/1.0 开发档案 +
runtime-character/1.0 运行模型 + program_bindings.json 审核绑定。
"""
from .models import GeneralDefinition, SkillDefinition, load_definition
from .builder import to_source_archive, compile_runtime, install_archive
from .context import MatchSkillContext

__all__ = [
    'GeneralDefinition', 'SkillDefinition', 'load_definition',
    'to_source_archive', 'compile_runtime', 'install_archive',
    'MatchSkillContext',
]
