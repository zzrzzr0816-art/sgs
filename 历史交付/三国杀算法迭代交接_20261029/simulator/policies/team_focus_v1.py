"""Local observation-only team policy; available after refreshing algorithms."""
from decision_engine.team_focus_policy import TeamFocusPolicy
NAME='协同集火与保命 v1（本地算法）'
def build(**kwargs):return TeamFocusPolicy()
