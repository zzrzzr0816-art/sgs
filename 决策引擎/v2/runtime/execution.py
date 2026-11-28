"""搜索分支上的动作执行。

语义与 `世界模型.agent_api.apply_action` 完全一致（含技能选择挂起与濒死
跳过收尾），但省掉外层重复的 `legal_actions` 校验。内部仍先 `fork` 再执行：
技能选择挂起要求原世界保持“未消耗配额”的干净状态，否则 `pending_options`
的候选探测会误判为配额耗尽。

`TacticalSolver`（W13）与 `ISMCTSSearch`（W15）共用本实现，避免两套执行
语义产生分歧。
"""
from __future__ import annotations

import copy


def execute_concrete(world, selected: dict) -> None:
    """在一次性搜索分支上执行一个已经由 `legal_actions` 验证过的动作。"""
    from 世界模型.agent_api import execute, fork, pending_options, resolve_refs
    from 世界模型.standard_runtime import SkillChoiceRequired

    choices: dict = {}
    if world._agent_pending:
        pending = world._agent_pending
        item = next(option for option in pending['options']
                    if option['answer'] == selected['parameters']['answer'])
        operation = pending['operation']
        args = pending['arguments']
        choices = copy.deepcopy(pending['choices'])
        choices.setdefault(pending['owner'] + ':' + pending['skill'], []).append(
            resolve_refs(world, item['answer'], item['mapping']))
    else:
        operation = selected['operation']
        args = resolve_refs(world, selected['parameters'])
    trial = fork(world)
    try:
        execute(trial, operation, args, choices)
    except SkillChoiceRequired as error:
        world._agent_pending = pending_options(world, operation, args, choices, error)
        world._agent_interactive = False
        return
    commands = world.commands
    world.__dict__.update(trial.__dict__)
    world.commands = commands
    world._agent_interactive = False
    world._agent_pending = None
    if operation == 'rescue' or operation == 'resolve_dying' or not world.resolution_stack:
        world._agent_rescue_passes = []
