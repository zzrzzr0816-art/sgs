"""Execute the reviewed Yingzi subset; Fanjian and the full character stay blocked."""
import copy
import itertools
import json
from pathlib import Path

import pytest

from world_model import GameWorld, UnsupportedRule
from world_model.runtime_compiler import compile_character

ROOT = Path(__file__).resolve().parents[1]
TID = '限定/谋/谋周瑜'
SID = 'limited.谋周瑜.skill_1'


@pytest.fixture
def world(tmp_path):
    source = json.loads((ROOT / '模型' / (TID + '.source.json')).read_text(encoding='utf-8'))
    source['execution_status'] = 'UNCOMPILED'
    source['skills'][1].update(status='UNCOMPILED', executable_ir=None)
    # Isolated partial-character installation. Production remains fail-closed until
    # both skills compile; no real runtime/index is overwritten by this fixture.
    (tmp_path / 'source.json').write_text(json.dumps(source, ensure_ascii=False), encoding='utf-8')
    (tmp_path / '角色索引.json').write_text(json.dumps({'characters': [
        {'template_id': TID, 'path': 'source.json', 'execution_status': 'UNCOMPILED'}
    ]}, ensure_ascii=False), encoding='utf-8')
    (tmp_path / '运行角色索引.json').write_text('{"characters":[]}', encoding='utf-8')
    w = GameWorld([TID] * 4, model_root=tmp_path, strict=False, card_rules=False)
    w.command('enable_standard_rules', player='P1', skills=['英姿'])
    w.command('start_match')
    return w


def prepare(w, hand, hp, equipped):
    if equipped:
        uid = next(uid for uid, card in w.cards.items() if card.category == '武器')
        w.command('move_cards', uids=[uid], zone='HAND', owner='P1')
        w.command('equip', player='P1', uid=uid)
    cards = w.cards_in('P1', '手牌')
    if len(cards) > hand:
        w.command('move_cards', uids=cards[hand:], zone='DISCARD_PILE')
    elif len(cards) < hand:
        w.command('draw', player='P1', count=hand - len(cards), reason='fixture')
    w.players['P1'].hp = hp  # isolated boundary setup; no replay claim for this case
    w.command('start_turn', player='P1')


@pytest.mark.parametrize('hand_ok,hp_ok,equipped', list(itertools.product((False, True), repeat=3)))
def test_all_eight_independent_threshold_combinations(world, hand_ok, hp_ok, equipped):
    w = world
    hand, hp = (2 if hand_ok else 1), (2 if hp_ok else 1)
    prepare(w, hand, hp, equipped)
    bonus = sum((hand_ok, hp_ok, equipped))
    w.command('start_phase', phase='DRAW')
    event = next(e for e in reversed(w.events) if e.event_type == 'DRAW')
    assert event.payload['count'] == 1 + bonus  # P1's first normal turn draws 1
    assert len(w.cards_in('P1', '手牌')) == hand + 1 + bonus
    assert w.hand_limit('P1') == hp + bonus
    assert w.read_mark('P1', SID, '英姿_反间次数') == bonus
    assert w.read_mark('P1', SID, '英姿_已触发') == 1
    w.command('end_phase')
    w.command('start_phase', phase='PLAY')
    # Later facts cannot retroactively recompute the captured bonus.
    w.command('move_cards', uids=w.cards_in('P1', '手牌'), zone='DISCARD_PILE')
    w.players['P1'].hp = 3
    assert w.read_mark('P1', SID, '英姿_项数') == bonus
    assert w.hand_limit('P1') == 3 + bonus
    w.command('draw', player='P1', count=1, reason='skill')
    assert len(w.cards_in('P1', '手牌')) == 1
    assert w.read_mark('P1', SID, '英姿_反间次数') == bonus
    w.command('end_phase')
    w.command('end_turn')
    assert w.turn_marks == {}
    assert w.hand_limit('P1') == 3
    assert not [m for m in w.modifiers if m.source_skill == SID]


def test_only_own_normal_phase_draw_and_at_most_once(world):
    w = world
    w.command('start_turn', player='P1')
    w.command('draw', player='P1', count=1, reason='phase_draw')  # no DRAW phase
    assert not w.turn_marks
    w.command('start_phase', phase='DRAW')
    bonus = w.read_mark('P1', SID, '英姿_项数')
    assert bonus == 2
    for player, reason in [('P1', 'phase_draw'), ('P1', 'skill'), ('P2', 'phase_draw')]:
        before = len(w.cards_in(player, '手牌'))
        w.command('draw', player=player, count=1, reason=reason)
        assert len(w.cards_in(player, '手牌')) == before + 1
        assert w.read_mark('P1', SID, '英姿_项数') == bonus
    assert len([m for m in w.modifiers if m.source_skill == SID]) == 1


def test_another_turn_does_not_trigger_owner_skill(world):
    w = world
    w.command('start_turn', player='P2')
    w.command('start_phase', phase='DRAW')
    w.command('draw', player='P1', count=1, reason='phase_draw')
    assert not w.turn_marks


def test_marks_are_part_of_snapshot_and_replay_and_rearm_next_turn(world):
    w = world
    w.command('start_turn', player='P1')
    w.command('start_phase', phase='DRAW')
    assert w.snapshot()['turn_marks']
    assert w.digest() == w.replay().digest()
    w.command('end_phase')
    w.command('end_turn')
    assert not w.snapshot()['turn_marks']
    w.command('start_turn', player='P1', extra=True)
    w.command('start_phase', phase='DRAW')
    assert w.read_mark('P1', SID, '英姿_项数') == 2
    assert w.digest() == w.replay().digest()


def test_source_bound_compiler_derives_conditional_equipment_need(world):
    compiled = world.templates[TID]
    skill = compiled['skills'][0]
    assert compiled['execution_status'] == 'UNCOMPILED'
    assert compiled['skills'][1]['status'] == 'UNCOMPILED'
    assert skill['skill_class'] == 'LOCKED'
    needs = skill['card_needs']['requirements']
    equipment = [r for r in needs if r['role'] == 'EQUIPMENT_SYNERGY']
    assert equipment and all(r['mandatory'] is False for r in equipment)
    assert equipment[0]['selector'] == {'zones': ['EQUIPMENT'], 'min': 1}
    source = json.loads((ROOT / '模型' / (TID + '.source.json')).read_text(encoding='utf-8'))
    altered = copy.deepcopy(source)
    altered['skills'][0]['executable_ir']['optional'] = True
    with pytest.raises(UnsupportedRule):
        compile_character(altered)
    altered = copy.deepcopy(source)
    altered['skills'][0]['source_text'] += 'changed'
    with pytest.raises(UnsupportedRule):
        compile_character(altered)


def test_partial_character_is_not_installed_as_full_runtime(world):
    with pytest.raises(UnsupportedRule):
        GameWorld([TID] * 4, model_root=world.model_root)
    ordinary = GameWorld(['标/谋/周瑜'] * 4, card_rules=False)
    assert ordinary.templates['标/谋/周瑜']['skills'][0]['skill_id'] != SID
