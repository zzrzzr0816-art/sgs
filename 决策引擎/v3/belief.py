"""Public-information physical-card ledger and weighted hidden-world sampler.

GameWorld is the rule authority.  The sampler never uses the actual allocation
of hidden cards, and never exports hypothetical hidden UIDs in the report.
It cannot sample an in-flight transaction, whose intermediate disclosures need
additional constraints. A returned particle is a hypothesis, not a fact.
"""
from collections import Counter
from copy import deepcopy
import random

from 决策引擎.hand_belief import HandBelief
from 世界模型.agent_api import hand_visible, observe
from 世界模型.simulation_copy import simulation_world

HIDDEN_ZONES = frozenset(('HAND', 'DRAW_PILE', 'SPECIAL_ZONE', 'PROCESSING'))
RESPONSE_NAMES = ('闪', '杀', '桃', '无懈可击')


def _partition(world, actor):
    """Read only visible identities and hidden zone counts, then subtract."""
    known, counts = set(), {}
    for key, uids in world.zones.items():
        zone, owner, _ = key
        hidden = zone in HIDDEN_ZONES and not (zone == 'HAND' and hand_visible(world, actor, owner))
        if hidden:
            if uids:
                counts[key] = len(uids)
        else:
            if known.intersection(uids):
                raise ValueError('duplicate_visible_card')
            known.update(uids)
    unknown = set(world.cards) - known
    if len(unknown) != sum(counts.values()):
        raise ValueError('card_conservation_violation')
    return known, unknown, counts


def _response_history(observation, catalog):
    """A played physical response proves possession; a pass does not."""
    evidence = {pid: {name: Counter() for name in RESPONSE_NAMES}
                for pid in observation['players']}
    for event in observation.get('public_history', []):
        if event.get('cancelled') or event['event_type'] != 'CARD_RESPONSE':
            continue
        data = event.get('data', {})
        pid, requested = event.get('source'), data.get('requested_response')
        if pid not in evidence or requested not in RESPONSE_NAMES:
            continue
        if not data.get('responded', True):
            evidence[pid][requested]['passes'] += 1
            continue
        # A virtual conversion can contain a matching material without being a
        # direct physical response; do not treat it as such behavioral evidence.
        card = data.get('card')
        names = {catalog[card['uid']]['name']} if card and card.get('uid') in catalog else set()
        matching = {'杀', '火杀', '雷杀'} if requested == '杀' else {requested}
        if names & matching:
            evidence[pid][requested]['observed_physical_uses'] += 1
    return evidence


def _choice_probability(success, passes, possession_prior, prior_use=.75):
    """Soft Bayesian-style behavior estimate; unobserved possession is latent.

    For a pass, only its posterior probability of having held a response is
    counted as a failure. Hyperparameters are uncalibrated policy priors.
    """
    pass_probability = 1 - possession_prior * prior_use
    latent_held = possession_prior * (1 - prior_use) / pass_probability if pass_probability else 0
    return (3 + success) / (4 + success + passes * latent_held)


def sample_worlds(world, actor, count, seed=1700, proposals=None):
    """Return ``(sampled_worlds, public_summary)`` for an idle GameWorld.

    Samples are resampled from weighted, conserved entity-card allocations.
    A revealed physical card still in a hidden hand is pinned there. Public
    hand-gain and loss events invalidate stale evidence through HandBelief.
    """
    if count < 1:
        raise ValueError('particle_count_must_be_positive')
    if (world._agent_pending or world.pending_uses or world.pending_skills or
            world.pending_draws or world.pending_chains or world.resolution_stack):
        raise ValueError('in_flight_sampling_not_supported')
    obs = observe(world, actor, ignore_pending=True)
    catalog = {uid: {'name': card.printed_name, 'suit': card.printed_suit,
                     'rank': card.printed_rank} for uid, card in world.cards.items()}
    known, pool, counts = _partition(world, actor)
    history = HandBelief(obs, catalog)
    pinned = {}
    for key, size in counts.items():
        if key[0] == 'HAND':
            cards = history.known_hands[key[1]] & pool
            if len(cards) > size:
                raise ValueError('known_hand_exceeds_hand_count')
            pinned[key] = cards
    pinned_cards = set()
    for cards in pinned.values():
        if pinned_cards.intersection(cards):
            raise ValueError('known_card_in_multiple_hands')
        pinned_cards.update(cards)
    candidates = sorted(pool - pinned_cards)
    keys = sorted(counts, key=lambda key: tuple('' if part is None else str(part) for part in key))
    rng = random.Random(seed)
    n = proposals if proposals is not None else max(128, count * 16)
    if n < count:
        raise ValueError('proposal_count_below_sample_count')
    generated, weights = [], []
    for _ in range(n):
        remaining = candidates[:]
        rng.shuffle(remaining)
        offset, allocation, likelihood = 0, {}, 1.0
        for key in keys:
            fixed = sorted(pinned.get(key, ()))
            amount = counts[key] - len(fixed)
            allocation[key] = fixed + remaining[offset:offset + amount]
            offset += amount
            if key[0] == 'HAND':
                for name, passes in history.soft_passes[key[1]].items():
                    if history.has_physical(allocation[key], name):
                        likelihood *= history.pass_likelihood ** min(3, passes)
        generated.append(allocation)
        weights.append(likelihood)
    norm = sum(weights)
    weights = [weight / norm for weight in weights]
    behavior = _response_history(obs, catalog)
    players = {}
    for pid, player in obs['players'].items():
        key = ('HAND', pid, None)
        if 'hand' in player:
            continue
        physical, choice, response = {}, {}, {}
        for name in RESPONSE_NAMES:
            probability = sum(weight for sample, weight in zip(generated, weights)
                              if history.has_physical(sample.get(key, ()), name))
            info = behavior[pid][name]
            use = _choice_probability(info['observed_physical_uses'], info['passes'], probability)
            physical[name] = round(probability, 5)
            choice[name] = round(use, 5)
            response[name] = round(probability * use, 5)
        players[pid] = {'hand_count': player['hand_count'],
                        'known_hand_cards': sorted(history.known_hands[pid] & pool),
                        'physical_response_probability': physical,
                        'use_given_physical_probability': choice,
                        'response_probability': response,
                        'response_evidence': {name: dict(behavior[pid][name]) for name in RESPONSE_NAMES}}
    selected = random.Random(seed + 1).choices(generated, weights=weights, k=count)
    base = simulation_world(world)
    worlds = []
    for index, allocation in enumerate(selected):
        trial = deepcopy(base)
        for key, cards in allocation.items():
            trial.zones[key] = list(cards)
        trial.rng.seed(seed + index)
        worlds.append(trial)
    summary = {'schema_version': 'v3-belief/1.0', 'evidence': 'PUBLIC_INFORMATION_ONLY',
               'physical_card_ledger': {'total': len(world.cards), 'visible': len(known),
                                        'unknown': len(pool), 'draw_count': obs['draw_pile_count'],
                                        'discard_count': len(obs['discard_pile']),
                                        'hidden_zone_counts': {str(k): v for k, v in counts.items()}},
               'particle_count': count, 'proposal_count': n,
               'effective_proposals': round(1 / sum(w*w for w in weights), 2),
               'players': players,
               'assumptions': {'pass_is_not_proof_of_absence': True,
                               'response_probabilities_calibrated': False,
                               'skill_conversions_included': False,
                               'hidden_worlds_are_hypotheses': True}}
    return worlds, summary
