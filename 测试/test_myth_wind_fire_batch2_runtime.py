"""神话/风·火 第二批（袁绍 乱击、夏侯渊 神速）运行时回归。"""
import pytest

from test_agent_api import game, give
from 世界模型 import RuleError

YUANSHAO = ['神话/火/袁绍', '标/虎/张飞', '标/虎/赵云', '标/主/孙权']
XIAHOU = ['神话/风/夏侯渊', '标/虎/张飞', '标/虎/赵云', '标/主/孙权']

LUANJI = 'myth.袁绍.skill_1'
SHENSU = 'myth.夏侯渊.skill_1'


def start_phase_with(w, phase, answer):
    w.command('start_phase', phase=phase, skill_choices={'P1:' + SHENSU: [answer]})


def settle_skill(w):
    """Finish the pending virtual slash, then resume the suspended skill."""
    while w.pending_uses:
        window = next((r for r in reversed(w.response_windows) if r.result is None), None)
        if window is None:
            break
        w.command('respond', window_id=window.window_id)
    if w.pending_skills:
        w.command('resume_skill', event_id=next(iter(w.pending_skills)))


def test_batch_two_installs_with_branches():
    w = game(YUANSHAO)
    luanji = w.standard_runtime.installed[('P1', LUANJI)]['program']
    assert luanji['conversion']['suit_match'] is True
    assert luanji['conversion']['outputs'] == ['万箭齐发']
    w2 = game(XIAHOU)
    shensu = w2.standard_runtime.installed[('P1', SHENSU)]['program']
    assert [h['stage'] for h in shensu['listeners']] == ['PHASE_START_JUDGE', 'PHASE_START_PLAY']


def test_luanji_requires_same_suit_material():
    w = game(YUANSHAO)
    spade = give(w, '杀', 'P1', suit='spade')
    heart = give(w, '桃', 'P1', suit='heart')
    with pytest.raises(RuleError):
        w.command('use_skill_card', player='P1', skill='乱击', cards=[spade, heart], targets=[])


def test_luanji_two_same_suit_cards_become_arrow_barrage():
    w = game(YUANSHAO)
    spades = [u for u, c in w.cards.items() if c.printed_suit == 'spade' and w.locate(u)[0] == 'DRAW_PILE'][:2]
    w.command('move_cards', uids=[spades[0]], zone='HAND', owner='P1')
    w.command('move_cards', uids=[spades[1]], zone='HAND', owner='P1')
    first, second = spades
    action = next(a for a in w.legal_actions('P1')
                  if a['type'] == 'USE_SKILL_CARD'
                  and a['parameters'].get('skill') == LUANJI
                  and set(a['parameters']['cards']) == {first, second})
    w.command('use_skill_card', **{k: v for k, v in action['parameters'].items()})
    use = next(e for e in w.events if e.event_type == 'CARD_USE' and e.skill == LUANJI)
    assert use.payload['card_view']['name'] == '万箭齐发'
    assert w.locate(first)[0] != 'HAND' and w.locate(second)[0] != 'HAND'


def test_shensu_first_option_uses_slash_then_skips_judge_and_draw():
    w = game(XIAHOU, phase=None)
    hp = w.players['P2'].hp
    start_phase_with(w, 'JUDGE', {'activate': True, 'target': 'P2'})
    assert w.phase_state['phase'] == 'JUDGE'
    settle_skill(w)
    assert w.players['P2'].hp == hp - 1
    assert w.phase_state['phase'] is None
    assert 'DRAW' in w.turn_state['skip_phases']
    w.command('start_phase', phase='DRAW')
    assert w.phase_state['phase'] is None
    assert not w.cards_in('P1', '手牌')


def test_shensu_second_option_skips_play_phase_after_slash():
    w = game(XIAHOU, phase=None)
    start_phase_with(w, 'PLAY', {'activate': True, 'target': 'P2'})
    settle_skill(w)
    assert w.players['P2'].hp == 3
    assert w.phase_state['phase'] is None


def test_shensu_declined_keeps_normal_phases():
    w = game(XIAHOU, phase=None)
    start_phase_with(w, 'PLAY', {'activate': False})
    assert w.phase_state['phase'] == 'PLAY'
    assert w.turn_state['skip_phases'] == []


def test_shensu_slash_ignores_armor():
    w = game(XIAHOU, phase=None)
    armor = give(w, '藤甲', 'P2')
    w.command('equip', player='P2', uid=armor)
    start_phase_with(w, 'PLAY', {'activate': True, 'target': 'P2'})
    settle_skill(w)
    # Vine armor normally blocks a normal slash; the skill slash ignores armor.
    assert w.players['P2'].hp == 3
