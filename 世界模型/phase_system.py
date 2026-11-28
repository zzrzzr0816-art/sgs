"""阶段系统：角色模型声明阶段，GameWorld 调度并写入真实状态。

本模块只做三件事：校验并规范化 `phase_profile`、定义六种阶段状态、
维护每回合的阶段记录结构。它不调度阶段、不修改世界状态。

三种“没有执行”的情况必须可区分：

* 角色本身没有该阶段 —— 档案不声明 —— 记录恒为 NOT_PRESENT。
* 技能跳过 —— 档案正常声明 —— 记录 SKIPPED，并带 source_skill。
* 延时锦囊跳过 —— 档案不改 —— 记录 SKIPPED，并带 source_card。
"""
from __future__ import annotations

CANONICAL_PHASES = ('PREPARE', 'JUDGE', 'DRAW', 'PLAY', 'DISCARD', 'FINISH')
STATUSES = ('NOT_PRESENT', 'PENDING', 'ACTIVE', 'RESOLVED', 'SKIPPED', 'CANCELLED')
SCHEMA_VERSION = 'phase-profile/1.0'
PROFILE_KEYS = ('schema_version', 'profile_id', 'phases', 'declared_by_skill', 'evidence')
DEFAULT_PROFILE_ID = 'default.six_phase'


def resolve(profile=None):
    """Return a normalized phase profile; absent declaration means six phases."""
    from .core import UnsupportedRule

    if profile is None:
        return {'schema_version': SCHEMA_VERSION, 'profile_id': DEFAULT_PROFILE_ID,
                'phases': list(CANONICAL_PHASES), 'declared_by_skill': None,
                'evidence': 'rules_profile.default'}
    if not isinstance(profile, dict):
        raise UnsupportedRule('phase_profile must be an object')
    unknown = [key for key in profile if key not in PROFILE_KEYS]
    if unknown:
        raise UnsupportedRule('Unknown phase_profile field: ' + ','.join(sorted(unknown)))
    if profile.get('schema_version', SCHEMA_VERSION) != SCHEMA_VERSION:
        raise UnsupportedRule('Unknown phase_profile schema_version')
    phases = profile.get('phases')
    if not isinstance(phases, list) or not phases or any(not isinstance(p, str) for p in phases):
        raise UnsupportedRule('phase_profile.phases must be a non-empty string list')
    if len(set(phases)) != len(phases):
        raise UnsupportedRule('phase_profile.phases contains a duplicate phase')
    unknown = [p for p in phases if p not in CANONICAL_PHASES]
    if unknown:
        raise UnsupportedRule('Unknown phase in phase_profile: ' + ','.join(unknown))
    order = [CANONICAL_PHASES.index(p) for p in phases]
    if order != sorted(order):
        raise UnsupportedRule('phase_profile.phases must keep canonical phase order')
    if 'PLAY' not in phases:
        raise UnsupportedRule('phase_profile must declare the PLAY phase')
    declared_by = profile.get('declared_by_skill')
    if declared_by is not None and (not isinstance(declared_by, str) or not declared_by):
        raise UnsupportedRule('phase_profile.declared_by_skill must be a skill ID string')
    evidence = profile.get('evidence')
    if evidence is not None and not isinstance(evidence, str):
        raise UnsupportedRule('phase_profile.evidence must be a string')
    profile_id = profile.get('profile_id') or 'character.' + '_'.join(p.lower() for p in phases)
    if not isinstance(profile_id, str) or not profile_id:
        raise UnsupportedRule('phase_profile.profile_id must be a string')
    return {'schema_version': SCHEMA_VERSION, 'profile_id': profile_id,
            'phases': list(phases), 'declared_by_skill': declared_by,
            'evidence': evidence}


def initial_records(plan, declared_by_skill=None, template_id=None):
    """One record per canonical phase; undeclared phases stay NOT_PRESENT forever."""
    present = set(plan)
    records = {}
    for phase in CANONICAL_PHASES:
        if phase in present:
            records[phase] = {'status': 'PENDING'}
        else:
            records[phase] = {'status': 'NOT_PRESENT', 'declared_by': declared_by_skill,
                              'template_id': template_id}
    return records


def mark(records, phase, status, **detail):
    """Write one phase status; DETAIL keeps reason/skill/card/event provenance."""
    from .core import RuleError

    if phase not in CANONICAL_PHASES:
        raise RuleError('Unknown phase: ' + str(phase))
    if status not in STATUSES:
        raise RuleError('Unknown phase status: ' + str(status))
    entry = records.setdefault(phase, {})
    entry['status'] = status
    for key, value in detail.items():
        if value is not None:
            entry[key] = value
    return entry


def status(records, phase, default='NOT_PRESENT'):
    if not isinstance(records, dict):
        return default
    entry = records.get(phase)
    return entry.get('status', default) if isinstance(entry, dict) else default
