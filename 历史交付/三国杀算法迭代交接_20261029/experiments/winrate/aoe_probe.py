"""Probe whether AOE cards (南蛮入侵 / 万箭齐发) have a dedicated income channel.

Both cards are structurally identical in the card contract: one DAMAGE branch
gated on RESPAWN_FAILED, applied to OTHER_LIVING targets. The scoring routes
differ, so this script asks each route what it thinks of the same root position
in two variants:
  * every OTHER_LIVING target is an enemy (ally already dead) -> pure upside;
  * the living teammate is also a target (normal 2v2 position).

If a route scores both identically while the teammate is a real dam victim, or
rewards the card when only enemies are hit with the same number as when the
teammate is hit too, the route has no per-target team accounting for AOE.

Read-only. Prints a JSON report to stdout and optionally to a file.
"""
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))

from world_model import GameWorld  # noqa: E402
from world_model.card_models import rule_for  # noqa: E402

LINEUP = ['标/虎/张飞', '标/主/孙权', '标/虎/赵云', '标/主/刘备']
SKILL_CHOICES = {}


def fresh(seed=17):
    world = GameWorld(LINEUP, seed=seed)
    world.command('start_match')
    world.command('start_turn', player='P1')
    world.command('start_phase', phase='PLAY')
    for pid in world.players:
        world.command('move_cards', uids=list(world.cards_in(pid, '手牌')), zone='DRAW_PILE',
                      skill_choices={p + ':' + sid: [False] * 4 for p, sid in world.standard_runtime.installed})
    return world


def give(world, name, pid='P1'):
    uid = next(u for u, c in world.cards.items()
               if c.printed_name == name and world.locate(u)[0] == 'DRAW_PILE')
    world.command('move_cards', uids=[uid], zone='HAND', owner=pid)
    return uid


def route_scores(world, actor):
    """Ask every local route to rank the same root position."""
    out = {}
    from decision_engine.play_policy import evaluate_play
    observation = world.observe(actor)
    actions = world.legal_actions(actor)
    packet = evaluate_play(observation, actions)
    out['play_policy'] = {
        'weights': packet['weights'],
        'rows': [{'type': r['type'], 'score': r['score'],
                  'name': (r['facts'] or {}).get('selected_name'),
                  'terms': [{'kind': t['kind'], 'points': t['points']} for t in r['terms']],
                  'unknowns': r['unknowns'], 'status': r['status']}
                 for r in packet['candidates']],
    }
    from decision_engine.aggressive_resource_search import AggressiveResourceSearch
    algo = AggressiveResourceSearch(samples=1, extra_actions=0, max_nodes=64, representatives=1, beam=2)
    score_rows = []
    for action in actions:
        hint = algo.hint(world, action, world.players[actor].team)
        name = None
        params = action['parameters']
        if isinstance(params.get('uid'), str) and params['uid'] in world.cards:
            name = world.effective(params['uid'], 'name', actor)
        score_rows.append({'type': action['type'], 'name': name, 'hint': round(hint, 4),
                           'targets': params.get('targets')})
    out['resource_hint'] = sorted(score_rows, key=lambda r: -r['hint'])
    return out


def scenario(actor, ally_alive, seed=17):
    world = fresh(seed)
    if not ally_alive:
        world.command('lose_hp', target='P4', amount=world.players['P4'].hp)
        world.command('resolve_dying', player='P4', rescue_exhausted=True)
    give(world, '南蛮入侵')
    return world


def main():
    report = {'lineup': LINEUP, 'card_contract': {}, 'scenarios': {}}
    for name in ('南蛮入侵', '万箭齐发'):
        rule = rule_for(name)
        report['card_contract'][name] = {'target': rule['target'], 'effects': rule['effects']}
    for label, ally_alive in (('ally_alive', True), ('ally_dead', False)):
        world = scenario('P1', ally_alive)
        hp = {p: world.players[p].hp for p in world.seat_order}
        alive = {p: world.players[p].alive for p in world.seat_order}
        teams = {p: world.players[p].team for p in world.seat_order}
        scores = route_scores(world, 'P1')
        # Who would actually be hit, by the card contract's own target population.
        others = [p for p in world.seat_order if p != 'P1' and world.players[p].alive]
        report['scenarios'][label] = {
            'hp': hp, 'alive': alive, 'teams': teams,
            'aoe_effect_targets': others,
            'aoe_hits_ally': any(teams[p] == teams['P1'] for p in others),
            'scores': scores,
        }
    # Which roots survive the fast route's 6-candidate / family selection?
    from decision_engine.fast_focus_search import FastFocusSearch
    fast = FastFocusSearch(decision_ms=1000)
    world = scenario('P1', True)
    root = fast.root_actions(world, 'P1')
    team = world.players['P1'].team
    hints = {i: fast.hint(world, a, team) for i, a in enumerate(root)}
    focus = {i: fast.focus(world, a, team) for i, a in enumerate(root)}
    order = sorted(range(len(root)), key=lambda i: (hints[i] + focus[i], focus[i], -i), reverse=True)
    families, selected = set(), []
    for i in order:
        family = fast.family(world, root[i])
        if family not in families:
            selected.append(i)
            families.add(family)
        if len(selected) >= fast.max_root_candidates:
            break

    def describe(action):
        params = action['parameters']
        name = None
        if isinstance(params.get('uid'), str) and params['uid'] in world.cards:
            name = world.effective(params['uid'], 'name', 'P1')
        return {'type': action['type'], 'name': name, 'targets': params.get('targets')}

    report['fast_root_selection'] = {
        'root_count': len(root), 'max_root_candidates': fast.max_root_candidates,
        'selected': [describe(root[i]) for i in selected],
        'selected_count': len(selected),
        'aoe_among_selected': [describe(root[i]) for i in selected
                               if describe(root[i])['name'] in ('南蛮入侵', '万箭齐发')],
        'aoe_eligible_in_root': [describe(a) for a in root
                                 if a['type'] == 'USE_CARD' and isinstance(a['parameters'].get('uid'), str)
                                 and a['parameters']['uid'] in world.cards
                                 and world.effective(a['parameters']['uid'], 'name', 'P1') in ('南蛮入侵', '万箭齐发')],
    }
    text = json.dumps(report, ensure_ascii=False, indent=2)
    out = Path(__file__).resolve().parent / 'raw' / 'aoe_probe.json'
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(text, encoding='utf8')
    print(text)


if __name__ == '__main__':
    main()
