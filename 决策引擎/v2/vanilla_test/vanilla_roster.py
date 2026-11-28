"""A 组隔离实验：素将（无任何武将技能）角色目录。

不修改 `武将建模/` 下的任何既有角色：4 个素将写入独立的临时目录
（默认 `临时文件/vanilla_model/`），通过 `GameWorld(model_root=...)` 注入。

素将定义（只关闭武将技能，不关闭基础规则）：
- 体力 4/4，无护甲；
- `skills` 为空数组；
- 无主动/被动/觉醒/限定技；
- 杀、闪、桃、酒、锦囊、装备、距离、判定、濒死等基础机制全部保留。
"""
from __future__ import annotations

import json
from pathlib import Path

WORKSPACE = Path(__file__).resolve().parents[4]
DEFAULT_ROOT = WORKSPACE / '临时文件' / 'vanilla_model'

VANILLA_TEMPLATES = ('vanilla/A', 'vanilla/B', 'vanilla/C', 'vanilla/D')


def _template(template_id: str) -> dict:
    return {
        'schema_version': 'runtime-character/1.0',
        'template_id': template_id,
        'general_id': template_id,
        'execution_status': 'EXECUTABLE',
        'base_state': {'initial_hp': 4, 'max_hp': 4, 'initial_armor': 0,
                       'gender': 'male', 'kingdom': 'vanilla',
                       'faction': 'vanilla'},
        'skills': [],
    }


def build_model_root(root: Path | None = None) -> Path:
    """生成 4 个素将的运行时角色目录（幂等），返回目录路径。"""
    from 世界模型.runtime_compiler import digest

    root = Path(root or DEFAULT_ROOT)
    root.mkdir(parents=True, exist_ok=True)
    characters = []
    for template_id in VANILLA_TEMPLATES:
        runtime = _template(template_id)
        path = root / f'{template_id.split("/")[-1]}.json'
        path.write_text(json.dumps(runtime, ensure_ascii=False, indent=2),
                        encoding='utf-8')
        characters.append({'template_id': template_id,
                           'path': path.name,
                           'sha256': digest(runtime)})
    (root / '运行角色索引.json').write_text(
        json.dumps({'characters': characters}, ensure_ascii=False, indent=2),
        encoding='utf-8')
    return root


def empty_catalog():
    """显式空技能目录：不加载、不回退到默认真实武将目录。"""
    from 决策引擎.v2.skills.skill_ir_adapter import SkillCatalog

    return SkillCatalog({}, [], {'source': 'vanilla-empty',
                                 'characters': list(VANILLA_TEMPLATES)})


def verify_isolation(world) -> list[str]:
    """检查整局确实没有技能：角色无技能、无技能动作、无技能事件。"""
    problems = []
    for pid, player in world.players.items():
        skills = getattr(player.character, 'skills', None) or []
        if skills:
            problems.append(f'{pid}:character has {len(skills)} skills')
    for event in world.events:
        if event.event_type == 'SKILL_ACTIVATE':
            problems.append(f'skill activated by {event.source}')
            break
    return problems
