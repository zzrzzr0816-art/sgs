"""自研规则引擎 Phase 2 测试：IR 加载 + 确定性 + 基本规则正确性。"""
from sgs_rules.ir import load_assets
import pytest

from sgs_rules.engine import CardInstance, Game, RuleError


def _fixed_game(seed=7):
    assets = load_assets()
    generals = [gid for gid in ('guanyu', 'zhaoyun', 'xuchu', 'luxun')
                if gid in assets.generals]
    if len(generals) < 4:
        generals = list(assets.generals)[:4]
    return Game(seed=seed, general_ids=generals)


def test_assets_ir_loads_and_is_consistent():
    assets = load_assets()
    coverage = assets.coverage()
    assert coverage['cards'] >= 150
    assert coverage['generals'] >= 500
    assert coverage['skills'] >= 3500
    problems = assets.problems()
    assert isinstance(problems, list)
    # 引用缺失率必须很低（Phase 1 报告 ~0.5%）
    total_refs = len(assets.cards) + sum(len(g.skills) for g in assets.generals.values())
    assert len(problems) <= total_refs * 0.02


def test_engine_initial_state_is_deterministic():
    first = _fixed_game(seed=42)
    second = _fixed_game(seed=42)
    assert first.digest() == second.digest()
    for player in first.players:
        assert len(player.hand) == 4
        assert player.hp == player.max_hp


def test_slash_damages_and_kills():
    game = _fixed_game(seed=3)
    attacker = game.player(1)
    target = game.player(2)
    game.phase = 'PLAY'
    game.current = 1
    attacker.hand = [CardInstance('slash', 'spade', 7)]
    target.hand = []
    target.hp = 1
    game.play_card(1, 'slash', 2)
    assert target.hp == 0
    assert target.alive is False
    # 只死了 1 人，队伍未全灭 → 游戏未结束
    assert game.winner_team is None


def test_jink_responds_prevents_damage():
    game = _fixed_game(seed=4)
    attacker = game.player(1)
    target = game.player(2)
    game.phase = 'PLAY'
    game.current = 1
    attacker.hand = [CardInstance('slash', 'spade', 7)]
    target.hand = [CardInstance('jink', 'heart', 3)]
    hp_before = target.hp
    game.play_card(1, 'slash', 2)
    assert target.hp == hp_before
    assert not target.hand


def test_peach_cannot_exceed_max_hp():
    game = _fixed_game(seed=5)
    player = game.player(1)
    game.phase = 'PLAY'
    game.current = 1
    player.hand = [CardInstance('peach', 'heart', 9)]
    player.hp = player.max_hp
    game.play_card(1, 'peach')
    assert player.hp == player.max_hp


def test_full_game_runs_to_completion():
    game = _fixed_game(seed=11)

    def policy(g):
        seat = g.current
        me = g.player(seat)
        # 简单确定性策略：有杀就砍血最少的对手，否则结束
        slash = g.find_card(me, 'slash')
        opponents = g.opponents_of(seat)
        if slash >= 0 and opponents:
            target = min(opponents, key=lambda p: (p.hp, p.seat))
            return ('play', 'slash', target.seat)
        peach = g.find_card(me, 'peach')
        if peach >= 0 and me.hp < me.max_hp:
            return ('play', 'peach', None)
        return ('end',)

    result = game.run(policy, max_turns=200)
    assert result['winner'] in (1, 2) or game.phase == 'TIMEOUT'
    assert result['turns'] >= 1
    # 同一 seed 重跑结果一致
    again = _fixed_game(seed=11).run(policy, max_turns=200)
    assert again['digest'] == result['digest']


def test_illegal_action_is_recorded_not_crash():
    game = _fixed_game(seed=6)
    game.phase = 'PLAY'
    game.current = 1
    try:
        game.play_card(2, 'slash', 1)
    except RuleError as error:
        assert '出牌阶段' in str(error)
    else:
        raise AssertionError('应当拒绝非当前玩家出牌')


def _game_with_skill(skill_id: str, seed=21):
    game = _fixed_game(seed=seed)
    game.grant_skill(1, skill_id)
    game.phase = 'PLAY'
    game.current = 1
    return game


def test_wusheng_red_card_as_slash():
    game = _game_with_skill('wusheng')
    attacker = game.player(1)
    target = game.player(2)
    attacker.hand = [CardInstance('peach', 'heart', 6)]
    target.hand = []
    hp_before = target.hp
    assert game.convert_card(1, 'peach') == 'slash'
    game.play_skill_card(1, 'peach', 2)
    assert target.hp == hp_before - 1


def test_qingguo_black_card_converts_to_jink():
    game = _game_with_skill('qingguo')
    game.player(1).hand = [CardInstance('slash', 'spade', 5)]
    assert game.convert_card(1, 'slash') == 'jink'


def test_longdan_swaps_slash_and_jink():
    game = _game_with_skill('longdan')
    attacker = game.player(1)
    target = game.player(2)
    attacker.hand = [CardInstance('jink', 'heart', 4)]
    target.hand = []
    assert game.convert_card(1, 'jink') == 'slash'
    hp_before = target.hp
    game.play_skill_card(1, 'jink', 2)
    assert target.hp == hp_before - 1


def test_paoxiao_allows_two_slashes():
    game = _game_with_skill('paoxiao')
    attacker = game.player(1)
    target = game.player(2)
    target.hand = []
    attacker.hand = [CardInstance('slash', 'spade', 3),
                     CardInstance('slash', 'spade', 4)]
    game.play_card(1, 'slash', 2)
    game.play_card(1, 'slash', 2)
    assert target.hp == target.max_hp - 2


def test_without_paoxiao_second_slash_rejected():
    game = _fixed_game(seed=23)
    game.phase = 'PLAY'
    game.current = 1
    attacker = game.player(1)
    attacker.hand = [CardInstance('slash', 'spade', 3),
                     CardInstance('slash', 'spade', 4)]
    game.player(2).hand = []
    game.play_card(1, 'slash', 2)
    with pytest.raises(RuleError):
        game.play_card(1, 'slash', 2)


def _damaged_setup(skill_id: str):
    game = _fixed_game(seed=31)
    game.grant_skill(2, skill_id)
    game.phase = 'PLAY'
    game.current = 1
    attacker = game.player(1)
    target = game.player(2)
    attacker.hand = [CardInstance('slash', 'spade', 7)]
    target.hand = []
    return game, attacker, target


def test_jianxiong_gains_damage_card():
    game, attacker, target = _damaged_setup('jianxiong')
    game.play_card(1, 'slash', 2)
    assert len(target.hand) == 1  # 获得造成伤害的【杀】
    assert target.hand[0].card_id == 'slash'


def test_fankui_steals_from_damage_source():
    game, attacker, target = _damaged_setup('fankui')
    attacker.hand = [CardInstance('slash', 'spade', 7),
                     CardInstance('peach', 'heart', 3)]
    game.play_card(1, 'slash', 2)
    assert len(target.hand) == 1
    assert len(attacker.hand) == 0  # 桃子被反馈拿走


def test_yiji_draws_after_damage():
    game, attacker, target = _damaged_setup('yiji')
    hand_before = len(target.hand)
    game.play_card(1, 'slash', 2)
    assert len(target.hand) == hand_before + 2


def test_ganglie_punishes_attacker():
    game, attacker, target = _damaged_setup('ganglie')
    hp_before = attacker.hp
    game.play_card(1, 'slash', 2)
    assert attacker.hp == hp_before - 1


def test_distance_ring():
    game = _fixed_game(seed=41)
    assert game.distance(1, 2) == 1
    assert game.distance(1, 4) == 1
    assert game.distance(1, 3) == 2
    assert game.distance(2, 4) == 2


def test_slash_out_of_range_rejected():
    game = _fixed_game(seed=42)
    game.phase = 'PLAY'
    game.current = 1
    attacker = game.player(1)
    attacker.hand = [CardInstance('slash', 'spade', 7)]
    with pytest.raises(RuleError):
        game.play_card(1, 'slash', 3)  # 距离 2 > 攻击范围 1


def test_weapon_extends_attack_range():
    game = _fixed_game(seed=43)
    game.phase = 'PLAY'
    game.current = 1
    attacker = game.player(1)
    target = game.player(3)
    target.hand = []
    attacker.hand = [CardInstance('kylin_bow', 'spade', 5),
                     CardInstance('slash', 'club', 11)]
    game.play_card(1, 'kylin_bow')
    assert game.attack_range(1) == 5
    hp_before = target.hp
    game.play_card(1, 'slash', 3)
    assert target.hp == hp_before - 1


def _active_game(skill_id: str, seed=51):
    game = _fixed_game(seed=seed)
    game.grant_skill(1, skill_id)
    game.phase = 'PLAY'
    game.current = 1
    return game


def test_zhiheng_discard_then_draw():
    game = _active_game('zhiheng')
    player = game.player(1)
    player.hand = [CardInstance('peach', 'heart', 2),
                   CardInstance('peach', 'heart', 3)]
    deck_before = len(game.deck)
    result = game.use_active_skill(1, 'zhiheng', cards=['peach', 'peach'])
    assert result['ok']
    assert len(player.hand) == 2          # 弃 2 摸 2
    assert len(game.deck) == deck_before - 2
    with pytest.raises(RuleError):        # 每回合限一次
        game.use_active_skill(1, 'zhiheng', cards=['peach'])


def test_qingnang_heals_target():
    game = _active_game('qingnang')
    player = game.player(1)
    player.hand = [CardInstance('peach', 'heart', 2)]
    target = game.player(3)
    target.hp = 2
    game.use_active_skill(1, 'qingnang', cards=['peach'], target_seat=3)
    assert target.hp == 3
    assert not player.hand


def test_qixi_black_card_as_dismantlement():
    game = _fixed_game(seed=52)
    game.grant_skill(1, 'qixi')
    game.phase = 'PLAY'
    game.current = 1
    attacker = game.player(1)
    target = game.player(2)
    attacker.hand = [CardInstance('slash', 'spade', 5)]
    target.hand = [CardInstance('peach', 'heart', 3)]
    assert game.convert_card(1, 'slash') == 'dismantlement'
    game.play_skill_card(1, 'slash', 2)
    assert not target.hand  # 目标被拆掉一张


def test_kurou_loses_hp_and_draws():
    game = _active_game('kurou', seed=61)
    player = game.player(1)
    player.hand = []
    hp_before = player.hp
    deck_before = len(game.deck)
    game.use_active_skill(1, 'kurou')
    assert player.hp == hp_before - 1
    assert len(player.hand) == 2
    assert len(game.deck) == deck_before - 2


def test_lianying_draws_when_last_hand_card_lost():
    game = _fixed_game(seed=62)
    game.grant_skill(2, 'lianying')
    game.phase = 'PLAY'
    game.current = 1
    attacker = game.player(1)
    target = game.player(2)
    attacker.hand = [CardInstance('snatch', 'spade', 3)]
    target.hand = [CardInstance('peach', 'heart', 4)]
    game.play_card(1, 'snatch', 2)
    # 连营：失去最后手牌 → 摸 1，再被顺手牵羊拿走 1 张？实际顺序：先被牵走→触发连营摸1
    assert len(target.hand) >= 1


def test_fanjian_gives_card_and_damages():
    game = _active_game('fanjian', seed=71)
    player = game.player(1)
    target = game.player(2)
    player.hand = [CardInstance('peach', 'heart', 5)]
    target.hand = []
    hp_before = target.hp
    game.use_active_skill(1, 'fanjian', cards=['peach'], target_seat=2)
    assert len(target.hand) == 1          # 给出了一张牌
    assert not player.hand
    # 引擎确定性猜测与实际花色不同 → 目标受 1 点伤害
    assert target.hp == hp_before - 1


def _victim_skill_game(skill_id: str, seed=81):
    game = _fixed_game(seed=seed)
    game.grant_skill(2, skill_id)
    game.phase = 'PLAY'
    game.current = 1
    attacker = game.player(1)
    target = game.player(2)
    attacker.hand = [CardInstance('slash', 'spade', 7)]
    target.hand = []
    return game, attacker, target


def test_yajiao_counters_slash_attacker():
    game, attacker, target = _victim_skill_game('yajiao')
    hp_before = attacker.hp
    game.play_card(1, 'slash', 2)
    assert attacker.hp == hp_before - 1


def test_juechou_makes_attacker_lose_hp():
    game, attacker, target = _victim_skill_game('juechou', seed=82)
    hp_before = attacker.hp
    game.play_card(1, 'slash', 2)
    assert attacker.hp == hp_before - 1


def test_chenglie_discards_source_and_draws():
    game, attacker, target = _victim_skill_game('chenglie', seed=83)
    attacker.hand = [CardInstance('slash', 'spade', 7),
                     CardInstance('peach', 'heart', 3)]
    game.play_card(1, 'slash', 2)
    assert len(target.hand) == 1   # 称烈摸 1


def test_jiwu_draws_after_slash_hit():
    game = _fixed_game(seed=84)
    game.grant_skill(1, 'jiwu')
    game.phase = 'PLAY'
    game.current = 1
    attacker = game.player(1)
    target = game.player(2)
    target.hand = []
    attacker.hand = [CardInstance('slash', 'spade', 7)]
    game.play_card(1, 'slash', 2)
    assert len(attacker.hand) == 1   # 集武摸 1


def test_kenshang_prevents_damage_once():
    game, attacker, target = _victim_skill_game('kenshang', seed=85)
    hp_before = target.hp
    game.play_card(1, 'slash', 2)
    assert target.hp == hp_before       # 伤害被防止
    assert len(target.hand) == 1        # 摸 1


def test_mashu_reduces_distance_and_danji_extends_range():
    game = _fixed_game(seed=86)
    game.grant_skill(1, 'mashu')
    assert game.distance(1, 3) == 1     # 2 - 1（马术）
    game2 = _fixed_game(seed=87)
    game2.grant_skill(1, 'danji')
    assert game2.attack_range(1) == 2   # 1 + 1


def test_mengjin_discards_target_after_jink():
    game = _fixed_game(seed=91)
    game.grant_skill(1, 'mengjin')
    game.phase = 'PLAY'
    game.current = 1
    attacker = game.player(1)
    target = game.player(2)
    attacker.hand = [CardInstance('slash', 'spade', 7)]
    target.hand = [CardInstance('jink', 'diamond', 3),
                   CardInstance('peach', 'heart', 4)]
    game.play_card(1, 'slash', 2)
    assert len(target.hand) == 0      # 闪被消耗 + 猛进再弃一张


def test_chongzhen_gains_card_on_slash_damage():
    game = _fixed_game(seed=92)
    game.grant_skill(1, 'chongzhen')
    game.phase = 'PLAY'
    game.current = 1
    attacker = game.player(1)
    target = game.player(2)
    attacker.hand = [CardInstance('slash', 'spade', 7)]
    target.hand = [CardInstance('peach', 'heart', 4)]
    game.play_card(1, 'slash', 2)
    assert any(c.card_id == 'peach' for c in attacker.hand)


def test_quhu_makes_attacker_discard():
    game, attacker, target = _victim_skill_game('quhu', seed=93)
    attacker.hand = [CardInstance('slash', 'spade', 7),
                     CardInstance('peach', 'heart', 3)]
    game.play_card(1, 'slash', 2)
    assert len(attacker.hand) == 0    # 屈虎令来源弃一张


def test_zhaxiang_buffs_next_slash():
    game = _fixed_game(seed=94)
    game.grant_skill(1, 'zhaxiang')
    game.phase = 'PLAY'
    game.current = 1
    target = game.player(2)
    game._slash_bonus = {1: 0}
    game._trigger('Damaged', game.player(1), {'source': target, 'cards': []})
    assert game._slash_bonus.get(1) == 1   # 诈降触发后杀伤害 +1


def test_zhongyi_heals_ally():
    game = _fixed_game(seed=95)
    game.grant_skill(2, 'zhongyi')  # seat2 team1; 盟友 seat3
    game.phase = 'PLAY'
    game.current = 1
    attacker = game.player(1)
    target = game.player(2)
    ally = game.player(3)
    ally.hp = 2
    attacker.hand = [CardInstance('slash', 'spade', 7)]
    target.hand = []
    game.play_card(1, 'slash', 2)
    assert ally.hp == 3               # 忠义治疗友方


def _judge_game(judge_id, reveal_card, seed=101):
    game = _fixed_game(seed=seed)
    player = game.player(1)
    player.judge = [CardInstance(judge_id, 'spade', 1)]
    game.deck = [reveal_card]
    game.current = 1
    return game, player


def test_indulgence_skips_play_phase():
    game, player = _judge_game('indulgence',
                               CardInstance('slash', 'spade', 5))
    hand_before = len(player.hand)
    game.start_turn()
    assert game._skip_play is True
    # 乐不思蜀判定为黑桃：跳过出牌阶段，但仍摸牌
    assert len(player.hand) == hand_before + 2


def test_indulgence_heart_does_not_skip():
    game, player = _judge_game('indulgence',
                               CardInstance('peach', 'heart', 5))
    game.start_turn()
    assert game._skip_play is False


def test_supply_shortage_skips_draw():
    game, player = _judge_game('supply_shortage',
                               CardInstance('slash', 'spade', 5))
    hand_before = len(player.hand)
    game.start_turn()
    assert len(player.hand) == hand_before   # 兵粮寸断：不摸牌


def test_lightning_judges_damage():
    game, player = _judge_game('lightning',
                               CardInstance('slash', 'spade', 5))
    hp_before = player.hp
    game.start_turn()
    assert player.hp == hp_before - 3


def test_judge_card_goes_to_judge_zone():
    game = _fixed_game(seed=102)
    game.phase = 'PLAY'
    game.current = 1
    player = game.player(1)
    player.hand = [CardInstance('indulgence', 'spade', 3)]
    target = game.player(2)
    game.play_card(1, 'indulgence', 2)
    assert any(c.card_id == 'indulgence' for c in target.judge)
    assert not any(c.card_id == 'indulgence' for c in game.discard)


def test_eight_diagram_red_judge_counts_as_jink():
    game = _fixed_game(seed=111)
    game.phase = 'PLAY'
    game.current = 1
    attacker = game.player(1)
    target = game.player(2)
    attacker.hand = [CardInstance('slash', 'spade', 7)]
    target.hand = []
    target.equipment = [CardInstance('eight_diagram', 'spade', 2)]
    game.deck = [CardInstance('peach', 'heart', 9)]
    hp_before = target.hp
    game.play_card(1, 'slash', 2)
    assert target.hp == hp_before     # 八卦阵判定红桃 → 视为闪


def test_axe_forces_damage_after_jink():
    game = _fixed_game(seed=112)
    game.phase = 'PLAY'
    game.current = 1
    attacker = game.player(1)
    target = game.player(2)
    attacker.hand = [CardInstance('slash', 'spade', 7),
                     CardInstance('peach', 'heart', 2),
                     CardInstance('peach', 'heart', 3)]
    attacker.equipment = [CardInstance('axe', 'spade', 5)]
    target.hand = [CardInstance('jink', 'diamond', 4)]
    hp_before = target.hp
    game.play_card(1, 'slash', 2)
    assert target.hp == hp_before - 1   # 贯石斧强命
    assert len(attacker.hand) == 0      # 弃两张牌


def test_tiandu_gains_judge_card():
    game = _fixed_game(seed=113)
    game.grant_skill(1, 'tiandu')
    player = game.player(1)
    player.judge = [CardInstance('indulgence', 'spade', 1)]
    # 牌堆顺序（pop 取末尾）：先判定牌，再两张摸牌
    game.deck = [CardInstance('peach', 'heart', 2),
                 CardInstance('peach', 'heart', 3),
                 CardInstance('slash', 'spade', 5)]
    hand_before = len(player.hand)
    game.start_turn()
    assert len(player.hand) == hand_before + 1 + 2  # 判定牌 + 摸牌


def test_wine_buffs_next_slash():
    game = _fixed_game(seed=121)
    game.phase = 'PLAY'
    game.current = 1
    attacker = game.player(1)
    target = game.player(2)
    target.hand = []
    attacker.hand = [CardInstance('analeptic', 'spade', 3),
                     CardInstance('slash', 'spade', 7)]
    hp_before = target.hp
    game.play_card(1, 'analeptic')
    game.play_card(1, 'slash', 2)
    assert target.hp == hp_before - 2   # 酒：伤害 +1


def test_vine_blocks_normal_slash_but_not_fire():
    game = _fixed_game(seed=122)
    game.phase = 'PLAY'
    game.current = 1
    attacker = game.player(1)
    target = game.player(2)
    target.hand = []
    target.equipment = [CardInstance('vine', 'spade', 2)]
    attacker.hand = [CardInstance('slash', 'spade', 7)]
    hp_before = target.hp
    game.play_card(1, 'slash', 2)
    assert target.hp == hp_before        # 藤甲：普通杀无效
    attacker.hand = [CardInstance('fire__slash', 'heart', 8)]
    game.slash_used_turn = 0   # 测试第二张杀：跳过出杀次数限制
    game.play_card(1, 'fire__slash', 2)
    assert target.hp == hp_before - 2    # 藤甲：火杀 +1


def test_nioh_shield_blocks_black_slash():
    game = _fixed_game(seed=123)
    game.phase = 'PLAY'
    game.current = 1
    attacker = game.player(1)
    target = game.player(2)
    target.hand = []
    target.equipment = [CardInstance('nioh_shield', 'club', 2)]
    attacker.hand = [CardInstance('slash', 'spade', 7)]
    hp_before = target.hp
    game.play_card(1, 'slash', 2)
    assert target.hp == hp_before        # 仁王盾：黑杀无效
    attacker.hand = [CardInstance('slash', 'heart', 9)]
    game.slash_used_turn = 0
    game.play_card(1, 'slash', 2)
    assert target.hp == hp_before - 1    # 红杀有效


def test_nullification_cancels_duel():
    game = _fixed_game(seed=131)
    game.phase = 'PLAY'
    game.current = 1
    attacker = game.player(1)
    target = game.player(2)
    enemy_ally = game.player(3)   # 与 seat2 同队，持无懈
    attacker.hand = [CardInstance('duel', 'spade', 1)]
    target.hand = []
    enemy_ally.hand = [CardInstance('nullification', 'heart', 4)]
    hp_before = target.hp
    result = game.play_card(1, 'duel', 2)
    assert result.get('nullified') is True
    assert target.hp == hp_before
    assert not enemy_ally.hand


def test_ally_nullification_not_used():
    game = _fixed_game(seed=132)
    game.phase = 'PLAY'
    game.current = 1
    attacker = game.player(1)
    target = game.player(2)
    ally = game.player(4)         # 与 seat1 同队
    attacker.hand = [CardInstance('duel', 'spade', 1)]
    target.hand = []
    ally.hand = [CardInstance('nullification', 'heart', 4)]
    hp_before = target.hp
    result = game.play_card(1, 'duel', 2)
    assert not result.get('nullified')
    assert target.hp == hp_before - 1


def test_iron_chain_toggles_chained():
    game = _fixed_game(seed=133)
    game.phase = 'PLAY'
    game.current = 1
    attacker = game.player(1)
    target = game.player(2)
    attacker.hand = [CardInstance('iron_chain', 'spade', 2)]
    game.play_card(1, 'iron_chain', 2)
    assert target.chained is True
    attacker.hand = [CardInstance('iron_chain', 'club', 2)]
    game.play_card(1, 'iron_chain', 2)
    assert target.chained is False


def test_chain_propagates_elemental_damage():
    game = _fixed_game(seed=134)
    game.phase = 'PLAY'
    game.current = 1
    attacker = game.player(1)
    target = game.player(2)
    other = game.player(3)
    attacker.hand = [CardInstance('fire__slash', 'heart', 8)]
    target.hand = []
    other.hand = []
    target.chained = True
    other.chained = True
    hp2, hp3 = target.hp, other.hp
    game.play_card(1, 'fire__slash', 2)
    assert target.hp == hp2 - 1
    assert other.hp == hp3 - 1      # 铁索传导
    assert target.chained is False and other.chained is False


def test_nullification_counter_chain():
    game = _fixed_game(seed=141)
    game.phase = 'PLAY'
    game.current = 1
    attacker = game.player(1)
    target = game.player(2)
    enemy = game.player(3)     # 敌对：先无懈
    ally = game.player(4)      # 友方：反无懈
    attacker.hand = [CardInstance('duel', 'spade', 1)]
    target.hand = []
    enemy.hand = [CardInstance('nullification', 'heart', 4)]
    ally.hand = [CardInstance('nullification', 'club', 5)]
    hp_before = target.hp
    result = game.play_card(1, 'duel', 2)
    # 无懈被反无懈 → 锦囊最终生效
    assert not result.get('nullified')
    assert target.hp == hp_before - 1
    assert not enemy.hand
    # 盟友消耗了反无懈（可能因连营摸牌，故只校验无懈牌已不在手）
    assert all(c.card_id != 'nullification' for c in ally.hand)


def test_collateral_makes_holder_slash():
    game = _fixed_game(seed=151)
    game.phase = 'PLAY'
    game.current = 1
    actor = game.player(1)
    holder = game.player(2)
    victim = game.player(3)
    actor.hand = [CardInstance('collateral', 'spade', 1)]
    holder.hand = [CardInstance('slash', 'spade', 7)]
    holder.equipment = [CardInstance('axe', 'club', 5)]
    victim.hand = []
    hp_before = victim.hp
    game.play_collateral(1, 2, 3)
    assert victim.hp == hp_before - 1


def test_collateral_takes_weapon_when_no_slash():
    game = _fixed_game(seed=152)
    game.phase = 'PLAY'
    game.current = 1
    actor = game.player(1)
    holder = game.player(2)
    victim = game.player(3)
    actor.hand = [CardInstance('collateral', 'spade', 1)]
    holder.hand = []
    holder.equipment = [CardInstance('axe', 'club', 5)]
    game.play_collateral(1, 2, 3)
    assert any(c.card_id == 'axe' for c in actor.hand)
    assert not holder.equipment


def test_fire_attack_same_suit_damages():
    game = _fixed_game(seed=153)
    game.phase = 'PLAY'
    game.current = 1
    actor = game.player(1)
    target = game.player(2)
    actor.hand = [CardInstance('fire_attack', 'spade', 3),
                  CardInstance('slash', 'spade', 9)]
    target.hand = [CardInstance('peach', 'spade', 4)]
    hp_before = target.hp
    game.play_fire_attack(1, 2)
    assert target.hp == hp_before - 1


def test_fire_attack_no_match_no_damage():
    game = _fixed_game(seed=154)
    game.phase = 'PLAY'
    game.current = 1
    actor = game.player(1)
    target = game.player(2)
    actor.hand = [CardInstance('fire_attack', 'spade', 3),
                  CardInstance('slash', 'heart', 9)]
    target.hand = [CardInstance('peach', 'spade', 4)]
    hp_before = target.hp
    game.play_fire_attack(1, 2)
    assert target.hp == hp_before


def test_yingzi_draws_three():
    game = _fixed_game(seed=161)
    game.grant_skill(1, 'yingzi')
    player = game.player(1)
    hand_before = len(player.hand)
    game.deck = [CardInstance('peach', 'heart', i + 2) for i in range(3)]
    game.start_turn()
    assert len(player.hand) == hand_before + 3


def test_biyue_draws_at_turn_end():
    game = _fixed_game(seed=162)
    game.grant_skill(1, 'biyue')
    game.phase = 'PLAY'
    game.current = 1
    player = game.player(1)
    player.hand = []
    game.deck = [CardInstance('peach', 'heart', 2)]
    game.end_turn()
    assert len(player.hand) >= 1    # 闭月摸 1（随后弃牌阶段保留）


def test_keji_skips_discard_without_slash():
    game = _fixed_game(seed=163)
    game.grant_skill(1, 'keji')
    game.phase = 'PLAY'
    game.current = 1
    player = game.player(1)
    player.hp = 1
    player.hand = [CardInstance('peach', 'heart', 2) for _ in range(4)]
    game.end_turn()
    assert len(player.hand) == 4    # 克己：未出杀，跳过弃牌


def test_kongcheng_blocks_slash_when_no_hand():
    game = _fixed_game(seed=164)
    game.grant_skill(2, 'kongcheng')
    game.phase = 'PLAY'
    game.current = 1
    attacker = game.player(1)
    target = game.player(2)
    target.hand = []
    attacker.hand = [CardInstance('slash', 'spade', 7)]
    hp_before = target.hp
    game.play_card(1, 'slash', 2)
    assert target.hp == hp_before


def test_wushuang_requires_two_jinks():
    game = _fixed_game(seed=165)
    game.grant_skill(1, 'wushuang')
    game.phase = 'PLAY'
    game.current = 1
    attacker = game.player(1)
    target = game.player(2)
    target.hand = [CardInstance('jink', 'diamond', 3)]
    attacker.hand = [CardInstance('slash', 'spade', 7)]
    hp_before = target.hp
    game.play_card(1, 'slash', 2)
    assert target.hp == hp_before - 1   # 只有一张闪，不足以抵消


def test_tieqi_red_judge_disables_jink():
    game = _fixed_game(seed=166)
    game.grant_skill(1, 'tieqi')
    game.phase = 'PLAY'
    game.current = 1
    attacker = game.player(1)
    target = game.player(2)
    target.hand = [CardInstance('jink', 'diamond', 3)]
    attacker.hand = [CardInstance('slash', 'spade', 7)]
    game.deck = [CardInstance('peach', 'heart', 9)]   # 判定为红
    hp_before = target.hp
    game.play_card(1, 'slash', 2)
    assert target.hp == hp_before - 1
    assert len(target.hand) == 1   # 闪没有被使用


def test_tuxi_steals_instead_of_full_draw():
    game = _fixed_game(seed=171)
    game.grant_skill(1, 'tuxi')
    for seat in (1, 2, 3, 4):
        game.player(seat).hand = []
    player = game.player(1)
    targets = [game.player(2), game.player(3)]
    for target in targets:
        target.hand = [CardInstance('peach', 'heart', 2),
                       CardInstance('peach', 'heart', 3)]
    game.deck = [CardInstance('peach', 'heart', 4),
                 CardInstance('peach', 'heart', 5)]
    game.start_turn()
    assert len(player.hand) == 3          # 摸 1 + 突袭 2 张
    assert all(len(t.hand) == 1 for t in targets)


def test_dying_saved_by_ally_peach():
    game = _fixed_game(seed=181)
    game.phase = 'PLAY'
    game.current = 1
    attacker = game.player(1)
    target = game.player(2)
    ally = game.player(4)      # 与 seat2 不同队？team1=[1,4]；这里用 seat3 同队
    ally = game.player(3)
    target.hp = 1
    target.hand = []
    attacker.hand = [CardInstance('slash', 'spade', 7)]
    ally.hand = [CardInstance('peach', 'heart', 3)]
    game.play_card(1, 'slash', 2)
    assert target.alive is True
    assert target.hp == 1          # 被桃救回
    assert not ally.hand           # 桃被消耗


def test_dying_death_without_peach():
    game = _fixed_game(seed=182)
    game.phase = 'PLAY'
    game.current = 1
    attacker = game.player(1)
    target = game.player(2)
    for seat in (2, 3, 4):
        game.player(seat).hand = []
    target.hp = 1
    attacker.hand = [CardInstance('slash', 'spade', 7)]
    game.play_card(1, 'slash', 2)
    assert target.alive is False


def test_luoyi_draw_less_but_slash_bonus():
    game = _fixed_game(seed=191)
    game.grant_skill(1, 'luoyi')
    player = game.player(1)
    player.hand = []
    game.deck = [CardInstance('peach', 'heart', 2)]
    game.start_turn()
    assert len(player.hand) == 1        # 少摸一张（2-1）
    target = game.player(2)
    target.hand = []
    hp_before = target.hp
    player.hand = [CardInstance('slash', 'spade', 7)]
    game.play_card(1, 'slash', 2)
    assert target.hp == hp_before - 2   # 裸衣伤害 +1


def test_jushou_draws_three_discards_one():
    game = _fixed_game(seed=192)
    game.grant_skill(1, 'jushou')
    player = game.player(1)
    player.hp = 4
    player.hand = []
    game.deck = [CardInstance('peach', 'heart', i + 2) for i in range(4)]
    game.phase = 'PLAY'
    game.current = 1
    game.end_turn()
    assert len(player.hand) == 2        # 摸 3 弃 1


def test_fangzhu_ally_draws_lost_hp():
    game = _fixed_game(seed=193)
    game.grant_skill(2, 'fangzhu')
    game.phase = 'PLAY'
    game.current = 1
    attacker = game.player(1)
    target = game.player(2)
    ally = game.player(3)
    target.hp = 2                    # 已损失 2
    target.hand = []
    ally.hand = []
    attacker.hand = [CardInstance('slash', 'spade', 7)]
    game.deck = [CardInstance('peach', 'heart', i + 2) for i in range(4)]
    game.play_card(1, 'slash', 2)
    # 放逐：盟友摸 X（=已损失体力，受伤后 2 损失）
    assert len(ally.hand) >= 1


def test_beige_heart_heals_damaged_owner():
    game = _fixed_game(seed=194)
    game.grant_skill(2, 'beige')
    game.phase = 'PLAY'
    game.current = 1
    attacker = game.player(1)
    target = game.player(2)
    target.hp = 3
    target.hand = [CardInstance('peach', 'club', 9)]
    attacker.hand = [CardInstance('slash', 'spade', 7)]
    game.deck = [CardInstance('peach', 'heart', 5)]
    game.play_card(1, 'slash', 2)
    # 悲歌判定红桃：回复 1（受伤 -1 后回到 3）
    assert target.hp == 3
    assert not target.hand


def test_duanchang_strips_killer_skills():
    game = _fixed_game(seed=195)
    game.grant_skill(1, 'wusheng')
    game.grant_skill(2, 'duanchang')
    game.phase = 'PLAY'
    game.current = 1
    attacker = game.player(1)
    target = game.player(2)
    for seat in (2, 3, 4):
        game.player(seat).hand = []
    target.hp = 1
    attacker.hand = [CardInstance('slash', 'spade', 7)]
    game.play_card(1, 'slash', 2)
    assert target.alive is False
    assert not game.player(1).skills
    assert 1 not in game.skills_by_seat


def test_xingshang_gains_dead_player_cards():
    game = _fixed_game(seed=196)
    game.grant_skill(1, 'xingshang')
    game.phase = 'PLAY'
    game.current = 1
    attacker = game.player(1)
    target = game.player(2)
    for seat in (3, 4):
        game.player(seat).hand = []
    target.hp = 1
    target.hand = [CardInstance('peach', 'heart', 3),
                   CardInstance('peach', 'club', 6)]
    attacker.hand = [CardInstance('slash', 'spade', 7)]
    game.play_card(1, 'slash', 2)
    assert target.alive is False
    assert len(attacker.hand) == 2      # 行殇获得死者两张牌


def test_luoshen_gains_black_until_red():
    game = _fixed_game(seed=201)
    game.grant_skill(1, 'luoshen')
    player = game.player(1)
    player.hand = []
    # 牌堆 pop 取末尾：先两张黑，再红停止，然后摸牌阶段两张
    game.deck = [CardInstance('peach', 'heart', 2),
                 CardInstance('peach', 'heart', 3),
                 CardInstance('slash', 'heart', 4),
                 CardInstance('slash', 'club', 5),
                 CardInstance('slash', 'spade', 6)]
    game.start_turn()
    assert len(player.hand) == 4        # 洛神 2 张 + 摸牌 2 张
    assert any(c.suit in ('spade', 'club') for c in player.hand)


def test_qianxun_blocks_snatch():
    game = _fixed_game(seed=202)
    game.grant_skill(2, 'qianxun')
    game.phase = 'PLAY'
    game.current = 1
    actor = game.player(1)
    target = game.player(2)
    actor.hand = [CardInstance('snatch', 'spade', 3)]
    target.hand = [CardInstance('peach', 'heart', 4)]
    target_count = len(target.hand)
    game.play_card(1, 'snatch', 2)
    assert len(target.hand) == target_count
    assert not actor.hand


def test_weimu_blocks_black_tricks_only():
    game = _fixed_game(seed=203)
    game.grant_skill(2, 'weimu')
    game.phase = 'PLAY'
    game.current = 1
    actor = game.player(1)
    target = game.player(2)
    target.hand = [CardInstance('peach', 'heart', 4)]
    actor.hand = [CardInstance('dismantlement', 'spade', 3)]
    result = game.play_card(1, 'dismantlement', 2)
    assert result.get('blocked') is True
    assert len(target.hand) == 1
    # 红色锦囊不受影响
    actor.hand = [CardInstance('dismantlement', 'diamond', 3)]
    result = game.play_card(1, 'dismantlement', 2)
    assert not result.get('blocked')
    assert len(target.hand) == 0


def test_jizhi_draws_after_trick():
    game = _fixed_game(seed=204)
    game.grant_skill(1, 'jizhi')
    game.phase = 'PLAY'
    game.current = 1
    actor = game.player(1)
    target = game.player(2)
    actor.hand = [CardInstance('dismantlement', 'spade', 3)]
    target.hand = [CardInstance('peach', 'heart', 4)]
    game.deck = [CardInstance('peach', 'heart', 9)]
    game.play_card(1, 'dismantlement', 2)
    assert len(actor.hand) == 1         # 用掉 1 张 + 集智摸 1 张


def _game_with(generals, seed=211):
    return Game(seed=seed, general_ids=generals)


def test_jieyin_discards_two_heals_two():
    game = _game_with(['sunshangxiang', 'guanyu', 'zhaoyun', 'luxun'])
    game.grant_skill(1, 'jieyin')
    game.phase = 'PLAY'
    game.current = 1
    player = game.player(1)
    target = game.player(3)
    target.hp = 2
    player.hand = [CardInstance('peach', 'heart', 2),
                   CardInstance('peach', 'heart', 3)]
    game.use_active_skill(1, 'jieyin', cards=['peach', 'peach'],
                          target_seat=3)
    assert target.hp == 4
    assert not player.hand


def test_hujia_borrows_ally_jink():
    game = _game_with(['caocao', 'guanyu', 'zhaoyun', 'xuchu'], seed=212)
    game.grant_skill(1, 'hujia')
    game.phase = 'PLAY'
    game.current = 2
    attacker = game.player(2)
    target = game.player(1)      # 曹操（魏）被 2 号攻击
    ally = game.player(4)        # 许褚（魏，同队）
    target.hand = []
    ally.hand = [CardInstance('jink', 'diamond', 3)]
    attacker.hand = [CardInstance('slash', 'spade', 7)]
    hp_before = target.hp
    game.play_card(2, 'slash', 1)
    assert target.hp == hp_before        # 护驾借到闪
    assert not ally.hand


def test_jiuyuan_peach_heals_extra():
    game = _game_with(['sunquan', 'guanyu', 'zhaoyun', 'luxun'], seed=213)
    game.grant_skill(1, 'jiuyuan')
    game.phase = 'PLAY'
    game.current = 1
    player = game.player(1)
    player.hp = 2
    player.hand = [CardInstance('peach', 'heart', 2)]
    game.play_card(1, 'peach')
    assert player.hp == 4                # 桃 +1，救援再 +1


def test_benghuai_loses_hp_at_turn_end():
    game = _game_with(['dongzhuo', 'guanyu', 'zhaoyun', 'luxun'], seed=214)
    game.grant_skill(1, 'benghuai')
    game.phase = 'PLAY'
    game.current = 1
    player = game.player(1)
    player.hp = 4                        # 其他人 hp 更少
    for seat in (2, 3, 4):
        game.player(seat).hp = 2
    game.end_turn()
    assert player.hp == 3


def test_tianxiang_transfers_damage():
    game = _fixed_game(seed=221)
    game.grant_skill(2, 'tianxiang')
    game.phase = 'PLAY'
    game.current = 1
    attacker = game.player(1)
    target = game.player(2)
    friend = game.player(3)
    receiver = game.player(4)      # 体力最低，作为转移对象
    target.hand = [CardInstance('peach', 'heart', 3)]
    friend.hand = []
    receiver.hand = []
    receiver.hp = 3
    attacker.hand = [CardInstance('slash', 'spade', 7)]
    hp_target = target.hp
    hp_receiver = receiver.hp
    game.play_card(1, 'slash', 2)
    assert target.hp == hp_target          # 天香：伤害被转移
    assert not target.hand
    assert receiver.hp == hp_receiver - 1  # 转移对象受伤
    assert len(receiver.hand) == 1         # 转移后摸 1（已损体力）


def test_liegong_prevents_jink_when_target_hand_ge_hp():
    game = _fixed_game(seed=231)
    game.grant_skill(1, 'liegong')
    game.phase = 'PLAY'
    game.current = 1
    attacker = game.player(1)     # hp 4
    target = game.player(2)
    target.hand = [CardInstance('jink', 'diamond', 3) for _ in range(4)]
    attacker.hand = [CardInstance('slash', 'spade', 7)]
    hp_before = target.hp
    game.play_card(1, 'slash', 2)
    assert target.hp == hp_before - 1      # 烈弓：不能出闪
    assert len(target.hand) == 4           # 闪未使用


def test_lijian_duel_between_two_others():
    game = _fixed_game(seed=232)
    game.grant_skill(1, 'lijian')
    game.phase = 'PLAY'
    game.current = 1
    player = game.player(1)
    player.hand = [CardInstance('peach', 'heart', 2)]
    first = game.player(2)
    second = game.player(3)
    first.hand = []
    second.hand = []
    hp_first, hp_second = first.hp, second.hp
    game.use_active_skill(1, 'lijian')
    assert (first.hp < hp_first) or (second.hp < hp_second)


def test_liuli_transfers_slash():
    game = _fixed_game(seed=233)
    game.grant_skill(2, 'liuli')
    game.phase = 'PLAY'
    game.current = 1
    attacker = game.player(1)
    target = game.player(2)
    receiver = game.player(4)
    target.hand = [CardInstance('peach', 'heart', 3)]
    receiver.hand = []
    receiver.hp = 2
    attacker.hand = [CardInstance('slash', 'spade', 7)]
    hp_target = target.hp
    hp_receiver = receiver.hp
    game.play_card(1, 'slash', 2)
    assert target.hp == hp_target
    assert receiver.hp == hp_receiver - 1
    assert not target.hand


def test_qiangxi_loses_hp_and_damages():
    game = _fixed_game(seed=234)
    game.grant_skill(1, 'qiangxi')
    game.phase = 'PLAY'
    game.current = 1
    player = game.player(1)
    target = game.player(2)
    player.hp = 3
    target.hand = []
    hp_target = target.hp
    game.use_active_skill(1, 'qiangxi', target_seat=2)
    assert player.hp == 2
    assert target.hp == hp_target - 1


def test_tuntian_gains_black_judge_card():
    game = _fixed_game(seed=235)
    game.grant_skill(1, 'tuntian')
    game.phase = 'PLAY'
    game.current = 1
    player = game.player(1)
    player.hp = 2
    player.hand = [CardInstance('peach', 'heart', 2)]
    game.deck = [CardInstance('slash', 'spade', 5)]
    game.play_card(1, 'peach')
    assert len(player.hand) == 1            # 桃用完，屯田获得黑色判定牌
    assert player.hand[0].suit == 'spade'


def test_guanxing_reorders_priority_cards():
    game = _fixed_game(seed=241)
    game.grant_skill(1, 'guanxing')
    player = game.player(1)
    for seat in (1, 2, 3, 4):
        game.player(seat).hand = []
    game.deck = [CardInstance('iron_chain', 'club', 11),
                 CardInstance('lightning', 'spade', 1),
                 CardInstance('peach', 'heart', 3),
                 CardInstance('jink', 'diamond', 4),
                 CardInstance('slash', 'spade', 5)]
    game.start_turn()
    drawn = {c.card_id for c in player.hand}
    assert 'peach' in drawn and 'jink' in drawn


def test_songwei_lord_draws_on_wei_black_judge():
    game = _game_with(['caopi', 'xuchu', 'guanyu', 'luxun'], seed=242)
    game.grant_skill(1, 'songwei')
    player2 = game.player(2)
    lord = game.player(1)
    lord.hand = []
    game.current = 2
    player2.judge = [CardInstance('indulgence', 'spade', 1)]
    # pop 取末尾：先判定黑桃（黑），再摸到桃
    game.deck = [CardInstance('peach', 'heart', 6),
                 CardInstance('slash', 'spade', 5)]
    game.start_turn()
    assert len(lord.hand) >= 1     # 颂威：魏将黑判定，主公摸 1


def test_jieming_refills_ally():
    game = _fixed_game(seed=243)
    game.grant_skill(2, 'jieming')
    game.phase = 'PLAY'
    game.current = 1
    attacker = game.player(1)
    target = game.player(2)
    ally = game.player(3)
    ally.hand = [CardInstance('peach', 'heart', 2)]
    target.hand = []
    attacker.hand = [CardInstance('slash', 'spade', 7)]
    game.deck = [CardInstance('peach', 'heart', i + 3) for i in range(5)]
    game.play_card(1, 'slash', 2)
    assert len(ally.hand) == ally.max_hp   # 补至体力上限


def test_rende_gives_cards_and_heals():
    game = _fixed_game(seed=244)
    game.grant_skill(1, 'rende')
    game.phase = 'PLAY'
    game.current = 1
    player = game.player(1)
    ally = game.player(4)
    player.hp = 3
    player.hand = [CardInstance('peach', 'heart', 2),
                   CardInstance('peach', 'heart', 3)]
    ally.hand = []
    game.deck = []
    game.use_active_skill(1, 'rende', cards=['peach', 'peach'],
                          target_seat=4)
    assert len(ally.hand) == 2
    assert player.hp == 4          # 给出第二张牌回复 1 点


def test_xiaoji_draws_when_equipment_lost():
    game = _fixed_game(seed=251)
    game.grant_skill(2, 'xiaoji')
    game.phase = 'PLAY'
    game.current = 1
    actor = game.player(1)
    target = game.player(2)
    actor.hand = [CardInstance('snatch', 'spade', 3)]
    target.hand = []
    target.equipment = [CardInstance('axe', 'club', 5)]
    game.deck = [CardInstance('peach', 'heart', i + 2) for i in range(3)]
    game.play_card(1, 'snatch', 2)
    assert len(target.hand) == 2        # 枭姬：失去装备摸 2


def test_buqu_survives_dying_with_unique_rank():
    game = _fixed_game(seed=252)
    game.grant_skill(2, 'buqu')
    game.phase = 'PLAY'
    game.current = 1
    attacker = game.player(1)
    target = game.player(2)
    for seat in (2, 3, 4):
        game.player(seat).hand = []
    target.hp = 1
    attacker.hand = [CardInstance('slash', 'spade', 7)]
    game.deck = [CardInstance('peach', 'heart', 5)]
    game.play_card(1, 'slash', 2)
    assert target.alive is True
    assert target.hp == 1


def test_hongyan_treats_spade_as_heart():
    game = _game_with(['xiaoqiao', 'guanyu', 'zhaoyun', 'luxun'], seed=253)
    game.grant_skill(1, 'hongyan')
    game.phase = 'PLAY'
    game.current = 1
    attacker = game.player(1)
    target = game.player(2)
    target.hand = []
    target.equipment = [CardInstance('nioh_shield', 'club', 2)]
    attacker.hand = [CardInstance('slash', 'spade', 7)]
    hp_before = target.hp
    game.play_card(1, 'slash', 2)
    assert target.hp == hp_before - 1   # 黑桃视为红桃，仁王盾不挡


def test_duanliang_black_card_as_supply_shortage():
    game = _fixed_game(seed=254)
    game.grant_skill(1, 'duanliang')
    game.phase = 'PLAY'
    game.current = 1
    player = game.player(1)
    target = game.player(2)
    player.hand = [CardInstance('slash', 'spade', 7)]
    game.play_skill_card(1, 'slash', 2)
    assert any(c.card_id == 'supply_shortage' for c in target.judge)


def test_shensu_skips_draw_and_virtual_slash():
    game = _fixed_game(seed=261)
    game.grant_skill(1, 'shensu')
    player = game.player(1)
    player.hand = []
    enemy = game.player(2)
    enemy.hand = []
    hp_before = enemy.hp
    game.deck = [CardInstance('peach', 'heart', i + 2) for i in range(3)]
    game.start_turn()
    assert enemy.hp == hp_before - 1   # 神速视为使用杀
    assert len(player.hand) == 0       # 跳过摸牌


def test_jijiang_borrows_slash_from_shu_ally():
    game = _game_with(['liubei', 'caocao', 'zhaoyun', 'guanyu'], seed=262)
    game.grant_skill(1, 'jijiang')
    game.phase = 'PLAY'
    game.current = 2
    attacker = game.player(2)      # 曹操使用南蛮入侵
    lord = game.player(1)          # 刘备（激将）
    shu_ally = game.player(4)      # 关羽（蜀，同队）
    other = game.player(3)
    lord.hand = []
    shu_ally.hand = [CardInstance('slash', 'spade', 7)]
    other.hand = []
    attacker.hand = [CardInstance('savage_assault', 'spade', 1)]
    hp_lord = lord.hp
    game.play_card(2, 'savage_assault')
    assert lord.hp == hp_lord      # 激将借到杀，无伤
    assert not shu_ally.hand


def test_shuangxiong_discard_then_duel():
    game = _game_with(['yanliangwenchou', 'guanyu', 'zhaoyun', 'luxun'], seed=263)
    game.grant_skill(1, 'shuangxiong')
    game.phase = 'PLAY'
    game.current = 1
    player = game.player(1)
    target = game.player(2)
    player.hand = [CardInstance('peach', 'heart', 2)]
    target.hand = []
    hp_before = target.hp
    game.use_active_skill(1, 'shuangxiong', target_seat=2)
    assert target.hp == hp_before - 1
    assert not player.hand


def test_kuanggu_heals_on_nearby_damage():
    game = _fixed_game(seed=271)
    game.grant_skill(1, 'kuanggu')
    game.phase = 'PLAY'
    game.current = 1
    attacker = game.player(1)
    target = game.player(2)
    attacker.hp = 3
    target.hand = []
    attacker.hand = [CardInstance('slash', 'spade', 7)]
    game.play_card(1, 'slash', 2)
    assert attacker.hp == 4            # 狂骨回复 1


def test_jiang_draws_on_red_slash():
    game = _fixed_game(seed=272)
    game.grant_skill(1, 'jiang')
    game.phase = 'PLAY'
    game.current = 1
    player = game.player(1)
    target = game.player(2)
    target.hand = []
    player.hand = [CardInstance('slash', 'heart', 7)]
    game.deck = [CardInstance('peach', 'heart', 9)]
    game.play_card(1, 'slash', 2)
    assert len(player.hand) == 1       # 用掉红杀后激昂摸 1


def test_zhengu_makes_ally_hand_equal_hp():
    game = _fixed_game(seed=273)
    game.grant_skill(1, 'zhengu')
    game.phase = 'PLAY'
    game.current = 1
    player = game.player(1)
    ally = game.player(4)
    ally.hp = 2
    ally.hand = [CardInstance('peach', 'heart', 2),
                 CardInstance('peach', 'heart', 3),
                 CardInstance('peach', 'heart', 4)]
    player.hand = []
    game.end_turn()
    assert len(ally.hand) == 2


def test_zaoxian_awaken_reduces_max_hp():
    game = _fixed_game(seed=274)
    game.grant_skill(1, 'zaoxian')
    player = game.player(1)
    player.hand = []
    max_hp_before = player.max_hp
    game._tian_counts = {1: 3}
    game.deck = [CardInstance('peach', 'heart', i + 2) for i in range(3)]
    game.start_turn()
    assert player.max_hp == max_hp_before - 1
