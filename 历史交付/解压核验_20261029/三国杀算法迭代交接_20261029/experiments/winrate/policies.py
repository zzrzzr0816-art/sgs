"""Policies used as self-play opponents and as measured baselines."""
from __future__ import annotations

import random

import env  # noqa: F401  (adds the repository root to sys.path)

from world_model import agent_api as AA


class RandomPolicy:
    """Uniform over every legal candidate. Reference point only."""
    name = "random"

    def __init__(self, seed=1):
        self.rng = random.Random(seed)

    def choice(self, world, actor):
        actions = [a for a in AA.legal_actions(world, actor) if a["type"] not in
                   ("START_MATCH", "START_TURN", "END_TURN", "ADVANCE_PHASE")]
        return self.rng.choice(actions)


class GreedyDamagePolicy:
    """Cheap public-information greedy: hit the weakest living enemy.

    Only reads what observe() exposes. Used to check that the self-play harness
    can actually finish games without the heavy search engines.
    """
    name = "greedy_weakest"

    def choice(self, world, actor):
        frame = AA.observe(world, actor)
        actions = [a for a in AA.legal_actions(world, actor) if a["type"] not in
                   ("START_MATCH", "START_TURN", "END_TURN", "ADVANCE_PHASE")]
        team = world.players[actor].team
        living_enemies = [pid for pid in world.seat_order
                          if world.players[pid].alive and world.players[pid].team != team]
        scored = []
        for action in actions:
            score = 0.0
            parameters = action["parameters"]
            kind = action["type"]
            if kind in ("USE_CARD", "USE_SKILL_CARD", "USE_WEAPON_CARD", "FOLLOWUP_SLASH"):
                uid = parameters.get("uid")
                name = world.effective(uid, "name", actor) if uid in world.cards else None
                targets = parameters.get("targets") or ([parameters["target"]] if parameters.get("target") else [])
                if name in ("杀", "火杀", "雷杀", "决斗", "火攻", "南蛮入侵", "万箭齐发", "水淹七军"):
                    for target in targets:
                        if target in world.players and world.players[target].team != team:
                            score += 10 + 100.0 / max(1, world.players[target].hp)
                        else:
                            score -= 4
                elif name == "桃":
                    score += 6 if world.players[actor].hp < world.players[actor].max_hp else -3
                elif name in ("无中生有", "五谷丰登"):
                    score += 4
                elif name == "顺手牵羊" or name == "过河拆桥":
                    score += 3 if any(world.players[t].team != team for t in targets) else -3
                else:
                    score += 0.5
            elif kind == "RESPOND":
                window = next((w for w in world.response_windows
                               if w.window_id == parameters.get("window_id")), None)
                score = 4.0 if window and window.requested_response != "闪" else 2.0
            elif kind == "RESCUE":
                score = 8.0
            elif kind == "END_PLAY_PHASE":
                excess = max(0, len(world.cards_in(actor, "手牌")) - world.hand_limit(actor))
                score = -excess * 1.5
            elif kind == "DISCARD":
                score = -1.0
            elif kind == "CHOOSE":
                answer = parameters.get("answer")
                if isinstance(answer, dict) and answer.get("activate") is False:
                    score = 1.0
                else:
                    score = 1.2
            scored.append((score, action))
        if not scored:
            return None
        best = max(s for s, _ in scored)
        pool = [a for s, a in scored if s == best]
        return pool[0]


class EnginePolicy:
    """Adapter that exposes a decision_engine route as a self-play policy.

    `extra` is injected as `search_settings` so a probe can vary one knob at a time.
    """
    def __init__(self, name, builder, helper=None, fallback=None):
        self.name = name
        self.builder = builder
        self._engine = None
        self.helper = helper
        self.fallback = fallback or GreedyDamagePolicy()
        self.calls = 0
        self.errors = 0

    def engine(self):
        if self._engine is None:
            self._engine = self.builder()
        return self._engine

    def choice(self, world, actor):
        self.calls += 1
        actions = AA.legal_actions(world, actor)
        if not actions:
            return None
        try:
            chosen, _report = self.engine().choose(world, actor)
            if chosen is not None:
                return chosen
        except Exception:
            self.errors += 1
        # Keep the game moving on the same legal set.
        if self.helper is not None:
            try:
                return self.helper(world, actor, actions)
            except Exception:
                pass
        return self.fallback.choice(world, actor)


def heuristic_helper(world, actor, actions):
    """play_policy before anything else: the documented heuristic route."""
    from decision_engine.play_policy import choose_action
    return choose_action(AA.observe(world, actor), actions)[0]
