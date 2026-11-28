"""W13 精确战术求解器对外接口。"""
from .core import (
    SolveStatus,
    TacticalResult,
    TacticalSolver,
    TacticalStep,
    pindian_outcome,
    pindian_state,
    team_index,
    team_ref,
)
from .queries import (
    analyze_pindian,
    analyze_rescue,
    analyze_skill_branches,
    kill_candidates,
    kill_lines,
    response_chain,
)

__all__ = [
    'SolveStatus',
    'TacticalResult',
    'TacticalSolver',
    'TacticalStep',
    'analyze_pindian',
    'analyze_rescue',
    'analyze_skill_branches',
    'kill_candidates',
    'kill_lines',
    'pindian_outcome',
    'pindian_state',
    'response_chain',
    'team_index',
    'team_ref',
]
