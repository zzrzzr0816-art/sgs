"""模型先验的「时机期望」：从已确认事件 + 世界状态推导此刻谁可以发动哪些技能。

设计原则（用户设定）：
* **模型知道合法性**：技能 IR 的 timing / 条件 / 费用 / 目标由建模决定；
* **识别只找证据**：画面里出现的技能名只与期望集合做**闭集匹配**——
  匹配上 → 视为发动（写日志/世界）；画面没有 → `ABSENT`（只是没发生）；
  出现但不在集合 → `UNEXPECTED`（只记日志、不动作）。
* 这样"别人回合能不能发动技能"不依赖识别去判断阶段，而由事件 + IR 推导。

本模块是纯函数层：不读画面、不写世界、不点击。
"""
from __future__ import annotations

from functools import lru_cache
from pathlib import Path

MODELS_ROOT = Path(__file__).resolve().parents[2] / '武将建模'


def _canonical(event):
    """把别名映射成标准时机 ID（世界模型/timing.ALIASES）。"""
    if not event:
        return None
    try:
        from 世界模型.timing import ALIASES
    except Exception:  # 规则包缺失时不影响调用方
        return str(event)
    text = str(event)
    return ALIASES.get(text, text)


def _timing_entries(skill):
    entries = skill.get('timing') if isinstance(skill, dict) else None
    if isinstance(entries, dict):
        entries = [entries]
    return [entry for entry in (entries or ()) if isinstance(entry, dict) and entry.get('event')]


def _load_skills(template_id, models_root):
    """读取编译后的角色运行时技能表；任何失败都返回空（宁可未知也不猜）。"""
    try:
        from 世界模型.runtime_compiler import load_character
        runtime = load_character(Path(models_root), template_id)
        return tuple(runtime.get('skills') or ())
    except Exception:
        return ()


@lru_cache(maxsize=256)
def _cached_skills(template_id, models_root_str):
    return _load_skills(template_id, Path(models_root_str))


def skills_for(template_id, *, models_root=None):
    """某个武将模板的可执行技能列表（带缓存）。"""
    if not template_id:
        return ()
    root = Path(models_root) if models_root else MODELS_ROOT
    return _cached_skills(str(template_id), str(root))


def _alive(state, player):
    alive = state.get('alive') or {}
    value = alive.get(player)
    return True if value is None else bool(value)


def _entry_matches(entry, *, rid, requested, phase, state):
    """判断一个 timing 条目在给定事件/请求下是否可能成立。

    返回 (feasible, reason)：feasible 为 False 表示“确定不可能”，
    None 表示“条件未建模，需界面证据”，True 表示“时机与请求都匹配”。
    """
    if _canonical(entry.get('event')) != rid:
        return False, 'timing_mismatch'
    entry_phase = entry.get('phase')
    if entry_phase and phase and entry_phase != phase:
        return False, f'phase_mismatch({entry_phase})'
    responses = entry.get('responses')
    if responses:
        if not requested:
            return None, 'requested_unknown'
        wanted = set(str(item) for item in responses)
        if not (wanted & set(str(item) for item in requested)):
            return False, f'response_mismatch({"/".join(sorted(wanted))})'
        return True, 'response_match'
    return None, 'condition_not_modeled'


def _row(player, skill, entry, source, feasible, reason, rid=None):
    return {
        'player': player,
        'skill': str(skill.get('name') or skill.get('skill_id') or ''),
        'skill_id': skill.get('skill_id'),
        'activation_type': skill.get('activation_type'),
        'timing_event': rid or _canonical(entry.get('event')),
        'entry': dict(entry),
        'source': source,
        'feasible': feasible,
        'reason': reason,
    }


def expected_skills(state, events=(), *, skills_by_player=None, models_root=None):
    """推导“此刻可发动的技能集合”。

    参数
    ----
    state: dict
        `{'actor': 'P2', 'phase': 'PLAY', 'alive': {'P2': True},
          'requested': ['闪'], 'templates': {'P1': '标/主/刘备', ...}}`
    events: 已确认事件序列（`stable_events` 的 StandardEvent，或含
        `rule_event_id`/`actor` 的 dict）。
    skills_by_player: 可选的 `{player: [skill dict]}`，用于离线测试；
        省略时按 `state['templates']` 从角色运行时读取。
    """
    state = state if isinstance(state, dict) else {}
    actor = state.get('actor')
    phase = state.get('phase')
    requested = [str(name) for name in (state.get('requested') or ()) if name]

    if skills_by_player is None:
        templates = state.get('templates') or {}
        skills_by_player = {player: skills_for(template, models_root=models_root)
                            for player, template in templates.items()}
    skills_by_player = {player: list(skills or ())
                        for player, skills in (skills_by_player or {}).items()}

    rows = []
    seen = set()

    def add(player, skill, entry, source, feasible, reason, rid):
        if str(skill.get('status') or 'EXECUTABLE') != 'EXECUTABLE':
            return
        key = (player, str(skill.get('name')), rid or '', source)
        if key in seen:
            return
        seen.add(key)
        rows.append(_row(player, skill, entry, source, feasible, reason, rid))

    # ① 当前行动窗口：轮到自己且处于某阶段时，主动/限定技是“无需事件”的候选。
    if actor:
        for skill in skills_by_player.get(actor) or ():
            for entry in _timing_entries(skill):
                if _canonical(entry.get('event')) != 'PHASE_ACTIVE_WINDOW':
                    continue
                entry_phase = entry.get('phase')
                if entry_phase and phase and entry_phase != phase:
                    continue
                add(actor, skill, entry, 'ACTIVE_WINDOW', True, 'own_phase', 'PHASE_ACTIVE_WINDOW')

    # ② 事件驱动：每个已确认事件都会打开相应时机，与“当前是谁的回合”无关。
    for event in events or ():
        if isinstance(event, dict):
            rid = event.get('rule_event_id')
            owner = event.get('actor')
        else:
            rid = getattr(event, 'rule_event_id', None)
            owner = getattr(event, 'actor', None)
        rid = _canonical(rid)
        if not rid:
            continue
        for player, skills in skills_by_player.items():
            if not _alive(state, player):
                continue
            for skill in skills:
                for entry in _timing_entries(skill):
                    ok, reason = _entry_matches(entry, rid=rid, requested=requested,
                                                phase=phase, state=state)
                    if ok is False:
                        continue
                    add(player, skill, entry, 'EVENT', ok, reason, rid)
        del owner  # 事件归属者目前只用于日志；候选按“谁拥有该技能”展开
    return rows


def match_evidence(expected, observed_names):
    """闭集证据匹配：期望集合 vs 画面读到的技能名。

    返回 `{'matched': [...], 'absent': [...], 'unexpected': [...]}`。
    `unexpected` 只记录，不产生任何动作。
    """
    observed = [str(name) for name in (observed_names or ()) if name]
    expected_names = {row.get('skill') for row in expected or ()}
    matched = [row for row in expected or () if row.get('skill') in observed]
    absent = [row for row in expected or () if row.get('skill') not in observed]
    unexpected = [name for name in observed if name not in expected_names]
    return {'matched': matched, 'absent': absent, 'unexpected': unexpected}
