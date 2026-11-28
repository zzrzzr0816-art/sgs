"""试点武将行为回归：神曹操 / 张春华 / SP貂蝉。

这些测试使用已编译的运行模型和真实 GameWorld，只通过既有原语与
skill_choices 驱动，不复制规则实现。
"""
from 世界模型 import GameWorld
from 世界模型.obligation_mechanisms import pending

SHEN_CAOCAO = '神话/神/神曹操'
ZHANG_CHUNHUA = '一将/将1/张春华'
SP_DIAOCHAN = '限定/SP/SP貂蝉'
LIU_BEI = '标/主/刘备'


def _world(lineup, seed=5):
    world = GameWorld(list(lineup), seed=seed, strict=True, card_rules=True)
    world.command('start_match')
    return world


def _to_play(world, player='P1'):
    world.start_turn(player)
    for phase in ('PREPARE', 'JUDGE', 'DRAW'):
        world.start_phase(phase)
        world.end_phase()
    world.start_phase('PLAY')


def _card_named(world, name, zone='DRAW_PILE'):
    for uid in world.zones[(zone, None, None)]:
        if world.cards[uid].printed_name == name:
            return uid
    raise AssertionError('牌堆中没有 ' + name)


def _drain_responses(world):
    """Close open response windows with PASS so a used trick can resolve."""
    for _ in range(20):
        window = next((item for item in world.response_windows if item.result is None), None)
        if window is None:
            return
        world.respond(window.window_id, None)
    raise AssertionError('响应窗口未能在测试中关闭')


def test_shencaocao_feiyin_only_increases_incoming_distance():
    world = _world([SHEN_CAOCAO] * 4)
    incoming = world.distance('P2', 'P1')
    outgoing = world.distance('P1', 'P2')
    world.players['P1'].character.disabled_skills.append('myth.神曹操.skill_2')
    assert world.distance('P2', 'P1') == incoming - 1
    assert world.distance('P1', 'P2') == outgoing


def test_shencaocao_guixin_gains_one_from_each_other():
    world = _world([SHEN_CAOCAO] * 4)
    picks = {pid: list(world.cards_in(pid, '手牌'))[0] for pid in ('P2', 'P3', 'P4')}
    before = len(world.cards_in('P1', '手牌'))
    sid = 'myth.神曹操.skill_1'
    world._skill_choices = {'P1:' + sid: [{'activate': True},
                                          {'cards': [picks['P2']]},
                                          {'cards': [picks['P3']]},
                                          {'cards': [picks['P4']]}]}
    world.damage('P2', 'P1', amount=1)
    assert len(world.cards_in('P1', '手牌')) == before + 3
    for pid, uid in picks.items():
        assert world.locate(uid)[1] == 'P1'
    assert world.players['P1'].face_up is True, '四人局获得牌数不超过3，不翻面'


def test_zhangchunhua_jueqing_damage_becomes_hp_loss():
    world = _world([ZHANG_CHUNHUA] * 4)
    hp_before = world.players['P2'].hp
    event = world.damage('P1', 'P2', amount=1)
    assert event.payload.get('converted_to_lose_hp') is True
    assert event.payload['final_amount'] == 0
    assert world.players['P2'].hp == hp_before - 1


def test_zhangchunhua_shangshi_draws_to_lost_hp_before_card_resolves():
    world = _world([ZHANG_CHUNHUA] * 4)
    sid = 'annual.张春华.skill_2'
    _to_play(world)
    # 1 点体力、2 张手牌，其中一张是无中生有：与用户确认的场景一致。
    world.lose_hp('P1', 2, source='P2')
    trick = _card_named(world, '无中生有')
    world.move_cards([trick], 'HAND', 'P1')
    hand = [uid for uid in world.cards_in('P1', '手牌') if uid != trick]
    world.move_cards(hand[:-1], 'DISCARD_PILE', reason='discard', actor='P1')
    assert len(world.cards_in('P1', '手牌')) == 2
    assert world.players['P1'].hp == 1

    world._skill_choices = {'P1:' + sid: [{'activate': True}]}
    world.use_card('P1', trick, ['P1'])
    _drain_responses(world)
    # 伤逝先摸 1 张到 X=2，无中生有再摸 2 张，合计 4。
    assert len(world.cards_in('P1', '手牌')) == 4
    triggered = [event for event in world.events
                 if any(choice.get('skill') == sid
                        for choice in event.payload.get('skill_choices', []) or [])]
    assert triggered, '伤逝必须在无中生有结算前触发'


def test_spdiaochan_lihun_takes_all_hand_and_returns_at_phase_end():
    world = _world([SP_DIAOCHAN, LIU_BEI, LIU_BEI, LIU_BEI])
    sid = 'limited.SP貂蝉.skill_1'
    _to_play(world)
    cost = list(world.cards_in('P1', '手牌'))[0]
    p2_hand = list(world.cards_in('P2', '手牌'))
    assert p2_hand
    hand_before = len(world.cards_in('P1', '手牌'))
    world.activate_skill('P1', sid, cards=[cost], target='P2')

    assert world.players['P1'].face_up is False
    assert world.cards_in('P2', '手牌') == []
    assert len(world.cards_in('P1', '手牌')) == hand_before - 1 + len(p2_hand)
    obligation = pending(world, 'P1', sid)
    assert obligation['target'] == 'P2'

    debt = world.players['P2'].hp
    world._skill_choices = {'P1:' + sid: [
        {'cards': list(world.cards_in('P1', '手牌'))[:debt]}]}
    world.end_phase()
    assert pending(world, 'P1', sid) is None
    assert len(world.cards_in('P2', '手牌')) == debt


def test_spdiaochan_biyue_draws_min_of_three():
    world = _world([SP_DIAOCHAN] * 4)
    sid = 'limited.SP貂蝉.skill_2'
    _to_play(world)
    world.damage('P1', 'P2', amount=2)
    world.end_phase()
    # 弃牌阶段前把手牌降到体力上限以内，避免额外弃牌干扰断言。
    limit = world.hand_limit('P1')
    extra = list(world.cards_in('P1', '手牌'))[limit:]
    if extra:
        world.move_cards(extra, 'DISCARD_PILE', reason='discard', actor='P1')
    world.start_phase('DISCARD')
    world.end_phase()
    before = len(world.cards_in('P1', '手牌'))
    world._skill_choices = {'P1:' + sid: [{'activate': True}]}
    world.start_phase('FINISH')
    assert len(world.cards_in('P1', '手牌')) == before + 3
