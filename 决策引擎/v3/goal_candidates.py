"""Find possible goal-producing actions from executable rules and legal actions.

This is a discovery index, not a rule evaluator. Matches indicate a relevant
structured primitive, not that its conditional effect will resolve or reach a
numerical threshold. GameWorld must execute each candidate and verify results.
Only the current four players' exposed runtime models are read.
"""
from dataclasses import dataclass

from 世界模型.card_models import rule_for


@dataclass(frozen=True)
class GoalCandidate:
    action: dict
    goal: object
    evidence: tuple[dict, ...]


def _effect_nodes(node):
    """Yield effect statements only; never mistake condition expressions for effects."""
    if isinstance(node, list):
        for item in node:
            yield from _effect_nodes(item)
    elif isinstance(node, dict):
        if isinstance(node.get('op'), str):
            yield node
        # Runtime IR uses nested control/effect blocks.  Do not walk `when`,
        # `condition`, arguments, or timing as if they were executable effects.
        for key in ('effects', 'then', 'else', 'success', 'failure', 'branches'):
            if key in node:
                yield from _effect_nodes(node[key])


def _action_targets(action):
    params = action['parameters']
    if isinstance(params.get('targets'), list):
        return params['targets']
    return [params['target']] if isinstance(params.get('target'), str) else []


def _ref_subject(value, actor, targets):
    if isinstance(value, dict):
        ref = value.get('ref')
        if ref in ('owner', 'actor', 'source'):
            return [actor]
        if ref in ('args.target', 'target', 'event.target'):
            return targets
    if value in ('OWNER', 'CARD_USER', 'SELF', 'SOURCE'):
        return [actor]
    if value in ('EFFECT_TARGET', 'TARGET', 'CURRENT_EFFECT_TARGET'):
        return targets
    if isinstance(value, str) and value.startswith('P') and value[1:].isdigit():
        return [value]
    return []


def _subjects(node, actor, targets, defaults):
    """Resolve explicit structured owner/target references, then defaults."""
    value = node.get('player', node.get('target'))
    if value is not None:
        return _ref_subject(value, actor, targets)
    return defaults


def _direction(goal):
    if goal.operation == 'GE':
        return 1
    if goal.operation == 'LE':
        return -1
    return 0


def _matches(goal, node, actor, targets, defaults, *, card_uid=None):
    op = node.get('op')
    subject = goal.subject
    direction = _direction(goal)
    affected = _subjects(node, actor, targets, defaults)
    if goal.kind == 'HP':
        return (subject in affected and ((direction < 0 and op in ('DAMAGE', 'LOSE_HP')) or
                                         (direction > 0 and op == 'RECOVER')))
    if goal.kind == 'HAND_COUNT':
        if op in ('DRAW', 'FIND_GAIN', 'GAIN_SELECTED', 'GAIN_ONE_FROM_EACH_OTHER'):
            return direction > 0 and subject in affected
        if op == 'GAIN_ALL_HAND':
            return (direction > 0 and subject == actor) or (direction < 0 and subject in targets)
        if op == 'TRANSFER_SELECTED':
            return (direction > 0 and subject in affected) or (direction < 0 and subject == actor)
        if op == 'SELECT_AND_OBTAIN':
            return direction > 0 and subject in affected
        if op == 'CARD_MOVE' and node.get('to') == 'CARD_USER_HAND':
            return direction > 0 and subject == actor
        if op == 'SELECT_CARD' and 'HAND' in node.get('zones', []):
            return direction < 0 and subject in targets
    if goal.kind == 'EQUIPMENT_CARD' and goal.operation == 'EXISTS':
        if goal.value is False:
            return subject in targets and ((op == 'SELECT_CARD' and 'EQUIPMENT' in node.get('zones', [])) or
                                            op == 'DISCARD_EQUIPMENT_OR_SUPPRESS_RESPONSE')
        return goal.value is True and op == 'EQUIP' and subject == actor and (not goal.qualifier or goal.qualifier == card_uid)
    if goal.kind == 'PHASE_STATUS' and goal.operation == 'EQ' and goal.value == 'SKIPPED':
        return op == 'SKIP_PHASE' and node.get('phase') == goal.qualifier and subject in targets
    if goal.kind == 'ATTACK_RANGE' and direction > 0 and op == 'EQUIP':
        return subject == actor and node.get('_attack_range', 0) >= goal.value
    return False


def match_goals(world, actor, actions, goals):
    """Return goal/action matches and their structured provenance.

    `actions` must be the world's current legal-action list. The caller owns
    any shortlist policy and must settle candidates through GameWorld. Skill
    references use full skill IDs from the acting character's runtime template;
    no display-name or individual-general special case is used.
    """
    obs = world.observe(actor)
    models = obs['character_models']
    runtime = models[obs['players'][actor]['template_id']]
    skills = {s['skill_id']: s for s in runtime['skills']}
    results = []
    for action in actions:
        if action['actor'] != actor:
            continue
        params = action['parameters']
        targets = _action_targets(action)
        uid = params.get('uid')
        nodes = []
        if action['type'] == 'USE_CARD' and isinstance(uid, str) and uid in world.cards:
            name = world.effective(uid, 'name', actor)
            rule = rule_for(name)
            population = rule.get('target', {}).get('population')
            if population in ('ALL_LIVING', 'OTHER_LIVING'):
                targets = [pid for pid, p in obs['players'].items()
                           if p['alive'] and (population == 'ALL_LIVING' or pid != actor)]
            defaults = targets or [actor]
            for node in _effect_nodes(rule.get('effects', [])):
                if node.get('op') == 'EQUIP':
                    node = dict(node, _attack_range=rule.get('attack_range', 0))
                nodes.append((node, defaults, {'source': 'CARD_RULE', 'rule_id': rule['id'], 'op': node['op']}))
            delayed = rule.get('delayed') or {}
            for node in _effect_nodes(delayed.get('success', {})):
                nodes.append((node, targets, {'source': 'CARD_DELAYED_RULE', 'rule_id': rule['id'],
                                               'op': node['op'], 'timing': delayed.get('timing')}))
        sid = params.get('skill')
        if sid in skills and action['type'] in ('ACTIVATE_SKILL', 'USE_SKILL_CARD'):
            ir = skills[sid].get('executable_ir') or {}
            for node in _effect_nodes(ir.get('effects', [])):
                nodes.append((node, targets or [actor], {'source': 'SKILL_IR', 'skill_id': sid,
                                                         'template_id': runtime['template_id'], 'op': node['op']}))
        for goal in goals:
            evidence = []
            for node, defaults, origin in nodes:
                if _matches(goal, node, actor, targets, defaults, card_uid=uid):
                    # A delayed judgment cannot take place where the owner's
                    # declared phase profile has no JUDGE; dynamic skips and
                    # all other timing conditions still need world simulation.
                    if (origin['source'] == 'CARD_DELAYED_RULE' and
                            'JUDGE' not in world.phase_profile(goal.subject)['phases']):
                        continue
                    evidence.append(origin)
            if evidence:
                results.append(GoalCandidate(action, goal, tuple(evidence)))
    return results
