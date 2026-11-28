"""局势叙述：谁对谁用了什么牌、响应者、目标与后果。"""
from types import SimpleNamespace

from 屏幕桥接.situation import SituationLog

PIDS = {'SELF': 'P3', 'RIGHT': 'P4', 'TOP': 'P1', 'LEFT': 'P2'}
FIELDS = ('hp', 'hand_count', 'equipment', 'judge_zone')
ANCHORS = {'TOP': [218, 180], 'LEFT': [78, 375],
           'RIGHT': [360, 375], 'SELF': [361, 673]}


def player(name, hp, hand, equip=(), judge=()):
    return {'general_name': name, 'hp': hp, 'hand_count': hand,
            'equipment': [{'name': item} for item in equip],
            'judge_zone': [{'name': item} for item in judge], 'alive': True}


def board(**kw):
    state = {'SELF': player('大乔', 4, 5), 'RIGHT': player('周瑜', 4, 4),
             'TOP': player('魏延', 4, 5), 'LEFT': player('孙权', 3, 4)}
    for role, values in kw.items():
        state[role] = values
    for role, values in state.items():
        values.setdefault('target', ANCHORS[role])
    return state


def card(name, suit, rank, center=None, status='RECOGNIZED'):
    row = {'name': name, 'suit': suit, 'rank': rank, 'status': status}
    if center is not None:
        row['center'] = list(center)
    return row


def frame(number, cards=(), turn=None, phase=None, targets=(), judgment=None,
          seconds='16:02:00', world_status=None, stage=None, **players):
    row = {'number': number, 'observed_at': f'2026-11-27T{seconds}',
           'board': board(**players),
           'public_cards': list(cards),
           'turn_context': {'turn_seat_role': turn, 'current_phase': phase},
           'selected_targets': list(targets),
           'judgment_panel': judgment}
    if stage is not None:
        row['stage'] = stage
    if world_status is not None:
        row['world_session'] = {'status': world_status}
    return row


def texts(log):
    return [row['text'] for row in log.rows]


def fact(value, status='CONFIRMED'):
    return SimpleNamespace(status=status, value=value)


def snapshot(**roles):
    """构造稳定快照：默认全部 UNKNOWN，只填指定座位的已确认字段。"""
    slots = {pid: SimpleNamespace(fields={name: fact(None, 'UNKNOWN')
                                         for name in FIELDS})
             for pid in ('P1', 'P2', 'P3', 'P4')}
    for role, values in roles.items():
        fields = slots[PIDS[role]].fields
        for name, value in values.items():
            fields[name] = fact(value)
    return SimpleNamespace(slots=slots)


def confirmed(name, hp, hand, equip=(), judge=()):
    return {'hp': hp, 'hand_count': hand,
            'equipment': [dict(item) if isinstance(item, dict) else {'name': item}
                          for item in equip],
            'judge_zone': [dict(item) if isinstance(item, dict) else {'name': item}
                           for item in judge]}


def test_fire_attack_chain_names_actor_target_reveal_and_damage():
    log = SituationLog()
    log.observe(frame(1, [card('火攻', 'heart', 7)],
                      turn='RIGHT', targets=['TOP']))
    assert '2号位·周瑜 对 3号位·魏延 使用【火攻♥7】' in texts(log)
    log.observe(frame(2, [card('青龙偃月刀', 'spade', 5)], turn='RIGHT'))
    assert ('3号位·魏延 展示【青龙偃月刀♠5】响应 2号位·周瑜 的【火攻♥7】'
            in texts(log))
    log.observe(frame(3, turn='RIGHT', TOP=player('魏延', 3, 5)))
    assert any('魏延 受到1点火焰伤害' in text and '火攻♥7' in text
               for text in texts(log))


def test_slash_target_is_backfilled_from_the_response_position():
    log = SituationLog()
    log.observe(frame(1, [card('杀', 'spade', 7)], turn='RIGHT'))
    assert '2号位·周瑜 使用【杀♠7】（目标待确认）' in texts(log)
    # 闪 首次出现在 LEFT 座位附近，说明响应者（也就是目标）是 LEFT。
    log.observe(frame(2, [card('闪', 'diamond', 11, center=(137, 398))],
                      turn='RIGHT'))
    assert ('4号位·孙权 打出【闪♦J】响应 2号位·周瑜 的【杀♠7】'
            in texts(log))
    assert '2号位·周瑜 对 4号位·孙权 使用【杀♠7】' in texts(log)


def test_action_actor_prefers_the_confirmed_turn_over_card_position():
    log = SituationLog()
    log.observe(frame(1, [card('火杀', 'heart', 10, center=(228, 253))],
                      turn='RIGHT'))
    rows = texts(log)
    assert '2号位·周瑜 使用【火杀♥10】（目标待确认）' in rows
    assert not any('3号位·魏延 使用【火杀♥10' in text for text in rows)


def test_card_position_is_used_when_the_turn_is_unknown():
    log = SituationLog()
    log.observe(frame(1, [card('火杀', 'heart', 10, center=(228, 253))]))
    assert '3号位·魏延 使用【火杀♥10】（目标待确认）' in texts(log)


def test_duel_slash_responses_alternate_between_duelists():
    log = SituationLog()
    log.observe(frame(1, [card('决斗', 'club', 1)], turn='RIGHT', targets=['TOP']))
    log.observe(frame(2, [card('杀', 'diamond', 7, center=(218, 175))],
                      turn='RIGHT'))
    assert ('3号位·魏延 打出【杀♦7】响应 2号位·周瑜 的【决斗♣A】'
            in texts(log))
    log.observe(frame(3, [card('杀', 'heart', 8, center=(358, 372))],
                      turn='RIGHT'))
    assert ('2号位·周瑜 打出【杀♥8】响应 2号位·周瑜 的【决斗♣A】'
            in texts(log))


def test_steal_does_not_mistake_the_actors_own_card_cost_for_a_target():
    log = SituationLog()
    log.observe(frame(1, [card('过河拆桥', 'spade', 3)], turn='RIGHT'))
    log.observe(frame(2, turn='RIGHT', RIGHT=player('周瑜', 4, 3)))
    assert not any('失去1张手牌' in text for text in texts(log))


def test_duel_damage_backfills_the_opponent():
    log = SituationLog()
    log.observe(frame(1, [card('决斗', 'club', 1)], turn='LEFT'))
    log.observe(frame(2, turn='LEFT', RIGHT=player('陆逊', 3, 1)))
    rows = texts(log)
    assert '4号位·孙权 对 2号位·陆逊 使用【决斗♣A】' in rows
    assert any('陆逊 受到1点伤害' in text and '决斗♣A' in text for text in rows)


def test_aoe_responses_follow_the_seat_order():
    log = SituationLog()
    log.observe(frame(1, [card('南蛮入侵', 'club', 7)], turn='RIGHT'))
    log.observe(frame(2, [card('杀', 'heart', 9, center=(218, 175))],
                      turn='RIGHT'))
    log.observe(frame(3, [card('杀', 'diamond', 2, center=(78, 372))],
                      turn='RIGHT'))
    rows = texts(log)
    assert ('3号位·魏延 打出【杀♥9】响应 2号位·周瑜 的【南蛮入侵♣7】'
            in rows)
    assert ('4号位·孙权 打出【杀♦2】响应 2号位·周瑜 的【南蛮入侵♣7】'
            in rows)


def test_aoe_damage_is_attributed_to_the_trick():
    log = SituationLog()
    log.observe(frame(1, [card('南蛮入侵', 'club', 7)], turn='RIGHT'),
                snapshot(SELF=confirmed('大乔', 4, 5)))
    log.observe(frame(2, turn='RIGHT'),
                snapshot(SELF=confirmed('大乔', 3, 5)))
    assert any('受到1点伤害' in text and '南蛮入侵♣7' in text
               for text in texts(log))


def test_target_is_backfilled_when_damage_appears():
    log = SituationLog()
    log.observe(frame(1, [card('杀', 'spade', 7)], turn='SELF'))
    assert '1号位·大乔 使用【杀♠7】（目标待确认）' in texts(log)
    log.observe(frame(2, turn='SELF', TOP=player('魏延', 3, 5)))
    assert '1号位·大乔 对 3号位·魏延 使用【杀♠7】' in texts(log)
    assert any('魏延 受到1点伤害' in text and '杀♠7' in text
               for text in texts(log))


def test_fire_reveal_owner_is_filled_after_damage():
    log = SituationLog()
    log.observe(frame(1, [card('火攻', 'club', 3)], turn='RIGHT'))
    log.observe(frame(2, [card('闪', 'diamond', 9)], turn='RIGHT'))
    assert any('展示者待确认' in text for text in texts(log))
    log.observe(frame(3, turn='RIGHT', LEFT=player('孙权', 2, 4)))
    assert any('4号位·孙权 展示【闪♦9】' in text for text in texts(log))


def test_judgment_panel_is_reported_once():
    log = SituationLog()
    panel = {'title': '乐不思蜀', 'result_card': {'name': '桃', 'suit': 'heart', 'rank': 3}}
    log.observe(frame(1, judgment=panel))
    log.observe(frame(2, judgment=panel))
    rows = [text for text in texts(log) if '判定' in text]
    assert rows == ['【判定】乐不思蜀 → 桃♥3']


def test_unknown_face_is_flagged_and_opens_no_window():
    log = SituationLog()
    log.observe(frame(1, [card('乱写的牌', 'spade', 3)], turn='SELF'))
    assert any('规则库无此牌' in text for text in texts(log))
    log.observe(frame(2, [card('闪', 'heart', 2, center=(361, 671))],
                      turn='SELF'))
    assert any('（无对应结算，待确认）' in text for text in texts(log))


def test_lingering_same_face_is_not_narrated_twice():
    log = SituationLog()
    play = card('杀', 'spade', 9, center=(214, 417))
    log.observe(frame(1, [play], turn='SELF'))
    log.observe(frame(2, [], turn='SELF'))
    log.observe(frame(3, [play], turn='SELF'))
    assert len([text for text in texts(log) if '使用【杀♠9】' in text]) == 1


def test_unconfirmed_health_flicker_is_not_reported():
    """逐帧原始体力抖动但快照未确认时，不得报受伤或回复。"""
    log = SituationLog()
    clean = snapshot(TOP=confirmed('魏延', 4, 5), SELF=confirmed('大乔', 4, 5))
    log.observe(frame(1), clean)
    log.observe(frame(2, TOP=player('魏延', 3, 5)), clean)
    assert not any('伤害' in text or '体力' in text or '回复' in text
                   for text in texts(log))


def test_unexplained_health_change_is_silent():
    """没有世界模型来源的体力变化不输出，避免“先受伤再恢复”的假叙事。"""
    log = SituationLog()
    log.observe(frame(1), snapshot(TOP=confirmed('魏延', 4, 5)))
    log.observe(frame(2), snapshot(TOP=confirmed('魏延', 3, 5)))
    assert not any('伤害' in text or '体力' in text or '回复' in text
                   for text in texts(log))


def test_heal_without_a_peach_is_silent():
    log = SituationLog()
    log.observe(frame(1), snapshot(TOP=confirmed('魏延', 3, 5)))
    log.observe(frame(2), snapshot(TOP=confirmed('魏延', 4, 5)))
    assert not any('回复' in text for text in texts(log))


def test_heal_after_peach_is_reported():
    log = SituationLog()
    log.observe(frame(1), snapshot(TOP=confirmed('魏延', 3, 5)))
    log.observe(frame(2, [card('桃', 'heart', 7)]), snapshot(TOP=confirmed('魏延', 3, 5)))
    log.observe(frame(3), snapshot(TOP=confirmed('魏延', 4, 5)))
    assert any('3号位·魏延 回复1点体力' in text for text in texts(log))


def test_confirmed_damage_needs_the_attack_window():
    log = SituationLog()
    first = snapshot(TOP=confirmed('魏延', 4, 5), SELF=confirmed('大乔', 4, 5))
    log.observe(frame(1, [card('杀', 'spade', 7)], turn='SELF'), first)
    second = snapshot(TOP=confirmed('魏延', 3, 5), SELF=confirmed('大乔', 4, 5))
    log.observe(frame(2, turn='SELF'), second)
    assert any('受到1点伤害' in text and '魏延' in text for text in texts(log))


def test_equipment_change_shows_suit_and_rank():
    log = SituationLog()
    log.observe(frame(1), snapshot(TOP=confirmed('魏延', 4, 5, equip=[
        {'name': '麒麟弓', 'suit': 'heart', 'rank': 5, 'slot': 'weapon'}])))
    log.observe(frame(2), snapshot(TOP=confirmed('魏延', 4, 5, equip=[
        {'name': '贯石斧', 'suit': 'diamond', 'rank': 5, 'slot': 'weapon'}])))
    rows = texts(log)
    assert '3号位·魏延 失去【麒麟弓♥5】' in rows
    assert '3号位·魏延 装备了【贯石斧♦5】' in rows


def test_public_equipment_play_is_kept_for_the_display():
    log = SituationLog()
    result = log.observe(frame(1, [card('的卢', 'club', 5)], turn='RIGHT'))
    slot = result['equipment']['RIGHT']['defensive_mount']
    assert slot['name'] == '的卢' and slot['suit'] == 'club' and slot['rank'] == 5


def test_discard_phase_shows_the_discarded_face():
    log = SituationLog()
    log.observe(frame(1, [card('杀', 'spade', 7, center=(100, 640))],
                      turn='SELF', phase='DISCARD'))
    assert '1号位·大乔 弃置【杀♠7】' in texts(log)


def test_judge_zone_gain_uses_the_played_face():
    log = SituationLog()
    log.observe(frame(1, [card('乐不思蜀', 'club', 6)], turn='RIGHT',
                      targets=['TOP']),
                snapshot(TOP=confirmed('魏延', 4, 5, judge=())))
    log.observe(frame(2, turn='RIGHT'),
                snapshot(TOP=confirmed('魏延', 4, 5, judge=['乐不思蜀'])))
    assert ('3号位·魏延 判定区出现【乐不思蜀♣6】（2号位·周瑜 使用）'
            in texts(log))


def test_steal_absorbs_the_removed_card_face():
    log = SituationLog()
    log.observe(frame(1, [card('过河拆桥', 'spade', 3)], turn='RIGHT',
                      targets=['TOP']))
    # 被拆掉的牌出现在 TOP 座位附近，按位置归给目标并显示完整面。
    log.observe(frame(2, [card('八卦阵', 'club', 2, center=(218, 182))],
                      turn='RIGHT'))
    assert ('3号位·魏延 的【八卦阵♣2】被 2号位·周瑜 弃置（过河拆桥）'
            in texts(log))


def test_own_discard_from_the_ledger_shows_the_face():
    log = SituationLog()
    flow = {'transitions': [{
        'sequence': 1, 'clue': 'DISCARD_PHASE', 'owner': 'SELF',
        'card': {'name': '桃', 'suit': 'heart', 'rank': 3}}]}
    log.observe(frame(1), flow=flow)
    log.observe(frame(2), flow=flow)
    rows = [text for text in texts(log) if '弃置【桃♥3】' in text]
    assert rows == ['1号位·大乔 弃置【桃♥3】']


def test_seat_numbers_come_from_the_game_screen():
    """自己的号位来自画面，其他人按座次顺序编号。"""
    log = SituationLog()
    result = log.observe(frame(1, turn='LEFT', phase='PLAY'),
                         turn_order=['SELF', 'RIGHT', 'TOP', 'LEFT'],
                         own_seat=2)
    assert '1号位·孙权' in result['header']


def test_turn_and_phase_milestones_are_logged():
    log = SituationLog()
    log.observe(frame(1, turn='SELF', phase='PREPARE'))
    log.observe(frame(2, turn='SELF', phase='PLAY'))
    log.observe(frame(3, turn='RIGHT', phase='PREPARE'))
    out = texts(log)
    assert out[0] == '游戏开始'
    assert '第1轮 · 1号位·大乔 的回合开始' in out
    assert any('准备阶段' in text for text in out)
    assert any('出牌阶段' in text for text in out)
    assert '第1轮 · 2号位·周瑜 的回合开始' in out


def test_unmatched_response_uses_the_seat_whose_hand_dropped():
    """公共牌位置不明时，用本帧手牌减少确定是谁打出的，不再写“有人”。"""
    log = SituationLog()
    log.observe(frame(1, turn='RIGHT'),
                snapshot(TOP=confirmed('魏延', 4, 5), LEFT=confirmed('孙权', 3, 4),
                         RIGHT=confirmed('周瑜', 4, 4), SELF=confirmed('大乔', 4, 5)))
    log.observe(frame(2, [card('闪', 'heart', 11)], turn='RIGHT'),
                snapshot(TOP=confirmed('魏延', 4, 4), LEFT=confirmed('孙权', 3, 4),
                         RIGHT=confirmed('周瑜', 4, 4), SELF=confirmed('大乔', 4, 5)))
    assert any('3号位·魏延 打出【闪♥J】' in text for text in texts(log))


def test_header_shows_round_number():
    log = SituationLog()
    log.observe(frame(1, turn='SELF', phase='PLAY'))
    log.observe(frame(2, turn='RIGHT', phase='PLAY'))
    result = log.observe(frame(3, turn='SELF', phase='PLAY'))
    assert result['header'].startswith('第2轮')
    assert '出牌阶段' in result['header']


def test_delayed_target_uses_the_last_card_position():
    """延时锦囊没读到判定区时，用它最后停留的位置推断指向。"""
    import time
    log = SituationLog()
    log.observe(frame(1, [card('乐不思蜀', 'spade', 6, center=[360, 375])],
                      turn='RIGHT'))
    log.observe(frame(2, [card('乐不思蜀', 'spade', 6, center=[78, 375])],
                      turn='RIGHT'))
    log.observe(frame(3, turn='RIGHT'))
    time.sleep(0.45)
    log.observe(frame(4, turn='RIGHT'))
    assert any('对 4号位·孙权 使用【乐不思蜀♠6】' in text
               for text in texts(log))


def test_targets_seen_just_before_the_card_are_used():
    """选择环常在出牌前一帧，出牌帧沿用最近的目标选择。"""
    log = SituationLog()
    log.observe(frame(1, turn='RIGHT', targets=['TOP', 'LEFT']))
    log.observe(frame(2, [card('铁索连环', 'club', 11)], turn='RIGHT'))
    assert any('令 3号位·魏延、4号位·孙权 进入连环状态' in text
               for text in texts(log))


def test_tiesuo_without_target_and_a_draw_is_recast():
    log = SituationLog()
    log.observe(frame(1, [card('铁索连环', 'club', 11)], turn='RIGHT'),
                snapshot(RIGHT=confirmed('周瑜', 4, 4)))
    log.observe(frame(2, turn='RIGHT'), snapshot(RIGHT=confirmed('周瑜', 4, 5)))
    assert any('2号位·周瑜 重铸【铁索连环♣J】，获得1张牌' in text
               for text in texts(log))


def test_borrow_target_is_the_only_weapon_holder():
    log = SituationLog()
    log.observe(frame(1, [card('借刀杀人', 'club', 13)], turn='RIGHT'),
                snapshot(TOP=confirmed('魏延', 4, 5, equip=[
                    {'slot': 'weapon', 'name': '古锭刀'}]), RIGHT=confirmed('周瑜', 4, 4)))
    assert any('对 3号位·魏延 使用【借刀杀人♣K】' in text
               for text in texts(log))


def test_delayed_trick_target_backfills_from_judge_zone():
    log = SituationLog()
    log.observe(frame(1, [card('乐不思蜀', 'spade', 6)], turn='RIGHT'))
    assert '2号位·周瑜 使用【乐不思蜀♠6】（目标待确认）' in texts(log)
    log.observe(frame(2, turn='RIGHT'),
                snapshot(SELF=confirmed('大乔', 4, 5,
                                        judge=[{'name': '乐不思蜀',
                                                'suit': 'spade', 'rank': 6}])))
    assert '2号位·周瑜 对 1号位·大乔 使用【乐不思蜀♠6】' in texts(log)


def test_header_lists_loaded_skills():
    """局势头要把已加载的在场武将技能显示出来。"""
    from 屏幕桥接.skill_view import SkillView
    log = SituationLog()
    result = log.observe(frame(1, turn='SELF'),
                         skills=SkillView({'SELF': '标/华/大乔'}))
    assert '技能：' in result['header']
    assert '国色' in result['header']


def test_judgment_panel_reports_fast_consecutive_judgments():
    """判定按面板开合与连续两帧一致判断，不靠固定时长压制。"""
    log = SituationLog()
    first = {'title': '八卦阵', 'result_card': {'name': '闪', 'suit': 'heart', 'rank': 3}}
    second = {'title': '八卦阵', 'result_card': {'name': '桃', 'suit': 'spade', 'rank': 4}}
    log.observe(frame(1, judgment=first))
    log.observe(frame(2, judgment=second))
    log.observe(frame(3, judgment=second))
    log.observe(frame(4))
    log.observe(frame(5))
    log.observe(frame(6, judgment=first))
    rows = [text for text in texts(log) if '【判定】' in text]
    assert rows == ['【判定】八卦阵 → 闪♥3', '【判定】八卦阵 → 桃♠4',
                    '【判定】八卦阵 → 闪♥3']


def test_judgment_face_flicker_with_same_name_is_ignored():
    """同一判定面板里牌名不变、只有花色波动，属于误读，不重复叙述。"""
    log = SituationLog()
    first = {'title': '兵粮寸断', 'result_card': {'name': '雷杀', 'suit': 'club', 'rank': 5}}
    second = {'title': '兵粮寸断', 'result_card': {'name': '雷杀', 'suit': 'spade', 'rank': 5}}
    log.observe(frame(1, judgment=first))
    log.observe(frame(2, judgment=second))
    log.observe(frame(3, judgment=second))
    rows = [text for text in texts(log) if '【判定】' in text]
    assert rows == ['【判定】兵粮寸断 → 雷杀♣5']


def test_seat_name_falls_back_to_confirmed_general():
    """头像名字本帧没读到时，用选将阶段确认的武将名，不写“3号位 ·”。"""
    log = SituationLog()
    log.observe(frame(1, turn='TOP', TOP=player(None, 4, 5)),
                seat_names={'TOP': '甄姬'})
    rows = texts(log)
    assert any('3号位·甄姬 的回合开始' in text for text in rows)
    assert not any('号位 · 准备阶段' in text for text in rows)


def test_judgment_panel_card_is_not_reported_as_a_play():
    """判定框在场时，框里的牌是判定结果，不能写成“使用”。"""
    log = SituationLog()
    log.observe(frame(1, [card('乐不思蜀', 'heart', 6)], turn='RIGHT',
                      judgment={'panel_visible': True, 'title': '乐不思蜀'}))
    rows = texts(log)
    assert not any('使用【乐不思蜀♥6】' in text for text in rows)
    assert '【判定】乐不思蜀 → 乐不思蜀♥6' in rows


def test_target_line_fills_the_missing_target():
    """画面指向线一端连牌、另一端连目标时，直接补全目标。"""
    log = SituationLog()
    log.observe(frame(1, [card('杀', 'spade', 7, center=(215, 410))],
                      turn='RIGHT'),
                target_lines=[{'from': [230, 449], 'to': [322, 604],
                               'length': 176.0}])
    assert '2号位·周瑜 对 1号位·大乔 使用【杀♠7】' in texts(log)


def test_draw_phase_reports_how_many_cards_were_drawn():
    """摸牌阶段按手牌增量累计，写成“摸了N张牌”。"""
    log = SituationLog()
    log.observe(frame(1, turn='RIGHT', phase='DRAW'))
    log.observe(frame(2, turn='RIGHT', phase='DRAW', RIGHT=player('周瑜', 4, 6)))
    log.observe(frame(3, turn='TOP', phase='DRAW', RIGHT=player('周瑜', 4, 6)))
    assert '2号位·周瑜 摸了2张牌（摸牌阶段）' in texts(log)


def test_skill_draw_outside_the_draw_phase_is_still_a_draw():
    """闭月、洛神等技能在别的阶段摸牌，也要作为“摸牌”动作记录下来。"""
    log = SituationLog()
    log.observe(frame(1, turn='RIGHT', phase='FINISH'))
    log.observe(frame(2, turn='RIGHT', phase='FINISH', RIGHT=player('周瑜', 4, 6)))
    log.observe(frame(3, turn='TOP', phase='PREPARE', RIGHT=player('周瑜', 4, 6)))
    assert '2号位·周瑜 摸了2张牌（结束阶段）' in texts(log)


def test_skill_draw_for_a_non_turn_player_is_recorded():
    """遗计等技能会在别人的回合里让自己摸牌，不能因为不是当前回合就漏掉。"""
    log = SituationLog()
    log.observe(frame(1, turn='RIGHT', phase='PLAY'))
    log.observe(frame(2, turn='RIGHT', phase='PLAY', LEFT=player('孙权', 3, 6)))
    log.observe(frame(3, turn='TOP', phase='PREPARE', LEFT=player('孙权', 3, 6)))
    assert '4号位·孙权 摸了2张牌（出牌阶段）' in texts(log)


def test_draw_animation_records_the_draw_without_hand_count():
    """画面上的摸牌动画（牌背盖在行动者头像上）直接写成摸牌，不依赖数字。"""
    log = SituationLog()
    row = frame(1, turn='TOP', phase='DRAW')
    row['draw_motion'] = [{'role': 'TOP', 'cards': None, 'since_turn': 0.4,
                           'kind': 'BACK', 'back': True, 'in_window': True}]
    log.observe(row)
    assert '3号位·魏延 摸了2张牌（摸牌阶段）' in texts(log)


def test_draw_animation_suppresses_the_hand_count_row():
    """同一次摸牌已由动画记录，手牌数随后变大不能再写一条。"""
    log = SituationLog()
    row = frame(1, turn='TOP', phase='DRAW')
    row['draw_motion'] = [{'role': 'TOP', 'cards': None, 'since_turn': 0.3,
                           'kind': 'BACK', 'back': True, 'in_window': True}]
    log.observe(row)
    log.observe(frame(2, turn='TOP', phase='DRAW',
                      TOP=player('魏延', 4, 7)))
    drawn = [text for text in texts(log) if '摸了' in text]
    assert drawn == ['3号位·魏延 摸了2张牌（摸牌阶段）']


def test_hand_count_flicker_does_not_become_a_draw():
    """手牌数只读错一帧又回退时，不能写成摸牌。"""
    log = SituationLog()
    log.observe(frame(1, turn='RIGHT', phase='PLAY'))
    log.observe(frame(2, turn='RIGHT', phase='PLAY', RIGHT=player('周瑜', 4, 5)))
    log.observe(frame(3, turn='TOP', phase='PREPARE'))
    assert not any('摸了' in text for text in texts(log))


def test_skill_draw_then_giving_cards_away_is_still_recorded():
    """遗计这类摸完马上把牌给出去，摸牌动作本身也要先记下来。"""
    log = SituationLog()
    log.observe(frame(1, turn='RIGHT', phase='PLAY', LEFT=player('孙权', 3, 3)))
    log.observe(frame(2, turn='RIGHT', phase='PLAY', LEFT=player('孙权', 3, 5)))
    log.observe(frame(3, turn='RIGHT', phase='PLAY', LEFT=player('孙权', 3, 5)))
    log.observe(frame(4, turn='TOP', phase='PREPARE', LEFT=player('孙权', 3, 3)))
    assert '4号位·孙权 摸了2张牌（出牌阶段）' in texts(log)


def test_pick_overlay_cards_are_revealed_not_played():
    """选牌/展示类大遮挡期间，顶部出现的牌是亮出，不是使用。"""
    log = SituationLog()
    log.observe(frame(1, [card('桃', 'heart', 7, center=(214, 260))],
                      turn='SELF', stage='CARD_PICK'))
    assert any('亮出【桃♥7】（选牌）' in text for text in texts(log))
    assert not any('使用【桃♥7】' in text for text in texts(log))


def test_aoe_nullification_cancels_only_one_target():
    log = SituationLog()
    log.observe(frame(1, [card('南蛮入侵', 'club', 7)], turn='RIGHT'))
    log.observe(frame(2, [card('无懈可击', 'spade', 11, center=(361, 673))],
                      turn='RIGHT'))
    assert any('4号位·孙权' not in text and '效果被无效' in text
               for text in texts(log))
    # 只无效了第一个目标，其他目标仍然要响应。
    log.observe(frame(3, [card('杀', 'heart', 9, center=(78, 375))], turn='RIGHT'))
    assert ('4号位·孙权 打出【杀♥9】响应 2号位·周瑜 的【南蛮入侵♣7】'
            in texts(log))


def test_five_grains_nullification_keeps_the_pool():
    log = SituationLog()
    log.observe(frame(1, [card('五谷丰登', 'heart', 3)], turn='RIGHT'))
    log.observe(frame(2, [card('杀', 'heart', 7, center=(214, 260))], turn='RIGHT'))
    log.observe(frame(3, [card('无懈可击', 'spade', 4, center=(361, 673))],
                      turn='RIGHT'))
    assert log.pool is not None
    assert any('打出【无懈可击♠4】响应 2号位·周瑜 的【五谷丰登♥3】' in text
               for text in texts(log))


def test_huoshou_comes_from_the_loaded_template():
    """技能来自已加载的角色模板，不靠武将名硬编码。"""
    from 屏幕桥接.skill_view import SkillView
    log = SituationLog()
    skills = SkillView({'LEFT': '限定/谋/谋孟获'})
    log.observe(frame(1, [card('南蛮入侵', 'club', 7)], turn='RIGHT',
                      LEFT=player('谋孟获', 4, 4)), skills=skills)
    assert any('祸首：伤害来源 4号位·谋孟获' in text for text in texts(log))


def test_general_name_does_not_override_a_template_without_the_skill():
    """极祝融叫“祝融”但没有巨象，不能按名字触发巨象。"""
    from 屏幕桥接.skill_view import SkillView
    log = SituationLog()
    skills = SkillView({'RIGHT': '极/武/极祝融'})
    result = log.observe(frame(1, [card('南蛮入侵', 'club', 7)], turn='SELF',
                               RIGHT=player('祝融', 4, 4)), skills=skills)
    assert result['skill_moves'] == []


def test_huoshou_is_the_damage_source_for_nanman():
    """场上任何人打出南蛮，祸首持有者都是伤害来源。"""
    log = SituationLog()
    base = snapshot(TOP=confirmed('魏延', 4, 5), LEFT=confirmed('谋孟获', 4, 4),
                    RIGHT=confirmed('周瑜', 4, 4), SELF=confirmed('大乔', 4, 5))
    log.observe(frame(1, [card('南蛮入侵', 'club', 7)], turn='RIGHT',
                      LEFT=player('谋孟获', 4, 4)), base)
    assert any('祸首：伤害来源 4号位·谋孟获' in text for text in texts(log))
    log.observe(frame(2, turn='RIGHT'),
                snapshot(TOP=confirmed('魏延', 3, 5), LEFT=confirmed('谋孟获', 4, 4),
                         RIGHT=confirmed('周瑜', 4, 4), SELF=confirmed('大乔', 4, 5)))
    assert any('3号位·魏延 受到1点伤害（来自 4号位·谋孟获 的【南蛮入侵♣7】·祸首）'
               in text for text in texts(log))


def test_juxiang_records_the_played_nanman_transfer():
    log = SituationLog()
    result = log.observe(frame(1, [card('南蛮入侵', 'club', 7)],
                               turn='SELF', RIGHT=player('祝融', 4, 4)))
    assert any('巨象：这张【南蛮入侵♣7】结算后归 2号位·祝融' in text
               for text in texts(log))
    assert result['skill_moves'][0]['to'] == 'RIGHT'


def test_huoshou_nanman_is_flagged_as_virtual_or_retrieved():
    log = SituationLog()
    log.observe(frame(1, [card('南蛮入侵', 'club', 7)], turn='SELF',
                      SELF=player('谋孟获', 4, 5)))
    assert any('祸首' in text and '南蛮入侵' in text for text in texts(log))


def test_judgment_result_card_is_not_narrated_as_a_play():
    """判定面板的结果牌也会出现在公共区，它只是判定结果。"""
    log = SituationLog()
    result = card('雷杀', 'club', 5)
    panel = {'title': '兵粮寸断', 'result_card': result}
    log.observe(frame(1, [result], turn='SELF', judgment=panel))
    log.observe(frame(2, [result], turn='SELF', judgment=panel))
    assert len([text for text in texts(log) if '【判定】' in text]) == 1
    assert not any('使用【雷杀♣5】' in text for text in texts(log))


def test_ledger_discards_do_not_repeat_a_summary():
    """线索台账已逐张叙述弃牌时，不再补一句“弃置了N张牌”。"""
    log = SituationLog()
    flow = {'transitions': [
        {'sequence': 1, 'clue': 'DISCARD_PHASE', 'owner': 'SELF',
         'card': {'name': '杀', 'suit': 'club', 'rank': 2}},
        {'sequence': 2, 'clue': 'DISCARD_PHASE', 'owner': 'SELF',
         'card': {'name': '杀', 'suit': 'diamond', 'rank': 6}}]}
    log.observe(frame(1, turn='SELF', phase='DISCARD'),
                snapshot(SELF=confirmed('大乔', 4, 5)), flow=flow)
    log.observe(frame(2, turn='SELF', phase='DISCARD'),
                snapshot(SELF=confirmed('大乔', 4, 3)), flow=flow)
    assert not any('弃置了2张牌' in text for text in texts(log))
    assert len([text for text in texts(log) if '弃置【杀' in text]) == 2


def test_mount_play_uses_the_card_position_over_a_stale_turn():
    log = SituationLog()
    result = log.observe(frame(1, [card('赤兔', 'heart', 5, center=(219, 182))],
                              turn='RIGHT'))
    assert '3号位·魏延 装备【赤兔♥5】' in texts(log)
    assert result['equipment']['TOP']['offensive_mount']['name'] == '赤兔'


def test_dodged_slash_does_not_cause_damage():
    log = SituationLog()
    log.observe(frame(1, [card('杀', 'spade', 7)], turn='RIGHT',
                      targets=['TOP']))
    log.observe(frame(2, [card('闪', 'diamond', 6, center=(218, 178))],
                      turn='RIGHT'))
    log.observe(frame(3, turn='RIGHT', TOP=player('魏延', 3, 5)))
    assert not any('受到1点伤害' in text for text in texts(log))


def test_aoe_responder_takes_no_damage():
    log = SituationLog()
    log.observe(frame(1, [card('南蛮入侵', 'club', 7)], turn='RIGHT'),
                snapshot(TOP=confirmed('魏延', 4, 5)))
    log.observe(frame(2, [card('杀', 'heart', 9, center=(218, 178))],
                      turn='RIGHT'),
                snapshot(TOP=confirmed('魏延', 4, 5)))
    log.observe(frame(3, turn='RIGHT'),
                snapshot(TOP=confirmed('魏延', 3, 5)))
    assert not any('受到1点伤害' in text for text in texts(log))


def test_five_grains_reveals_cards_and_counts_pickups_as_gain():
    log = SituationLog()
    log.observe(frame(1, [card('五谷丰登', 'heart', 3)], turn='RIGHT'),
                snapshot(SELF=confirmed('大乔', 4, 5)))
    log.observe(frame(2, [card('杀', 'heart', 7), card('桃', 'diamond', 3)],
                      turn='RIGHT'),
                snapshot(SELF=confirmed('大乔', 4, 5)))
    rows = texts(log)
    assert '亮出【杀♥7】（五谷丰登）' in rows
    assert '亮出【桃♦3】（五谷丰登）' in rows
    assert not any('使用【杀♥7】' in text for text in rows)
    # 桃♦3 被拿走（从亮出区消失），大乔手牌 +1。
    for entry in log.pool['visible'].values():
        entry['last'] -= 2.0
    log.observe(frame(3, [card('杀', 'heart', 7)], turn='RIGHT'),
                snapshot(SELF=confirmed('大乔', 4, 6)))
    assert '1号位·大乔 获得【桃♦3】（五谷丰登）' in texts(log)


def test_draw_phase_card_is_a_reveal_not_a_use():
    log = SituationLog()
    log.observe(frame(1, [card('杀', 'spade', 3)], turn='RIGHT', phase='DRAW'))
    rows = texts(log)
    assert '2号位·周瑜 亮出【杀♠3】（摸牌阶段）' in rows
    assert not any('使用【杀♠3】' in text for text in rows)


def test_steal_counts_the_gainers_hand_as_gain():
    log = SituationLog()
    log.observe(frame(1, [card('顺手牵羊', 'spade', 3)], turn='RIGHT',
                      targets=['TOP']),
                snapshot(TOP=confirmed('魏延', 4, 5), RIGHT=confirmed('周瑜', 4, 4)))
    log.observe(frame(2, [card('桃', 'heart', 3, center=(218, 182))],
                      turn='RIGHT'),
                snapshot(TOP=confirmed('魏延', 4, 4), RIGHT=confirmed('周瑜', 4, 5)))
    rows = texts(log)
    assert '3号位·魏延 的【桃♥3】被 2号位·周瑜 获得（顺手牵羊）' in rows
    assert '2号位·周瑜 获得1张牌（顺手牵羊）' in rows


def test_steal_gain_is_not_mistaken_for_a_draw_when_target_count_is_unread():
    """顺手牵羊的目标手牌读不到时，用牌者手牌 +1 仍然是获得，不是摸牌。"""
    log = SituationLog()
    log.observe(frame(1, [card('顺手牵羊', 'spade', 3)], turn='RIGHT',
                      targets=['TOP']),
                snapshot(TOP=confirmed('魏延', 4, None), RIGHT=confirmed('周瑜', 4, 4)))
    log.observe(frame(2, turn='RIGHT'),
                snapshot(TOP=confirmed('魏延', 4, None), RIGHT=confirmed('周瑜', 4, 5)))
    log.observe(frame(3, turn='TOP'))
    rows = texts(log)
    assert '2号位·周瑜 获得1张牌（顺手牵羊）' in rows
    assert not any('摸了' in text for text in rows)


def test_illegal_slash_is_flagged_by_the_world_model():
    world = SimpleNamespace(
        players={'P4': object(), 'P1': object()},
        slash_reach_ok=lambda pid, tpid, view: False,
        distance=lambda pid, tpid: 3,
        attack_range=lambda pid: 1)
    seat_map = {'RIGHT': 'P4', 'TOP': 'P1'}
    log = SituationLog()
    log.observe(frame(1, [card('杀', 'spade', 7)], turn='RIGHT',
                      targets=['TOP'], world_status='READY'),
                world=world, seat_map=seat_map)
    assert any('世界模型校验' in text and '超过攻击范围' in text
               for text in texts(log))


def test_death_is_logged_even_after_the_slash_was_dodged():
    """体力确认归零就必须写阵亡；不能因为这一下已经被闪响应而静默。"""
    log = SituationLog()
    log.observe(frame(1, [card('杀', 'spade', 7)], turn='RIGHT', targets=['LEFT'],
                      LEFT=player('孙权', 3, 4)))
    log.observe(frame(2, [card('闪', 'diamond', 3, center=(78, 375))],
                      turn='RIGHT', LEFT=player('孙权', 3, 4)))
    log.observe(frame(3, turn='RIGHT', LEFT=player('孙权', 0, 4)))
    rows = texts(log)
    assert any('孙权 阵亡' in text for text in rows)
    assert any('体力 3→0' in text for text in rows)


def test_death_is_not_repeated_across_frames():
    log = SituationLog()
    log.observe(frame(1, turn='RIGHT', LEFT=player('孙权', 1, 4)))
    for number in (2, 3, 4):
        log.observe(frame(number, turn='RIGHT', LEFT=player('孙权', 0, 4)))
    assert sum('阵亡' in text for text in texts(log)) == 1


def test_delayed_trick_opens_a_judge_record_without_the_badge():
    """判定区徽标读不到时，用公共牌落位推断，判定阶段必须留下判定记录。"""
    log = SituationLog()
    log.observe(frame(1, [card('闪电', 'spade', 1)], turn='RIGHT'))
    rows = texts(log)
    assert any('2号位·周瑜 使用【闪电♠A】（进入自己判定区）' in text for text in rows)
    assert any('2号位·周瑜 判定区出现【闪电♠A】（推断' in text for text in rows)
    # 换到自己的新回合（轮次 +1）再转回 RIGHT：新回合的判定阶段应写“有判定牌”。
    log.observe(frame(2, turn='SELF'))
    log.observe(frame(3, turn='RIGHT'))
    rows = texts(log)
    assert any('判定阶段（有判定牌：闪电｜推断）' in text for text in rows)
    assert any('判定结果未观察到' in text for text in rows)


def test_round_does_not_jump_inside_one_turn():
    log = SituationLog()
    first = frame(1, [card('桃', 'heart', 5)], turn='RIGHT', phase='PLAY')
    first['turn_context']['round'] = 3
    log.observe(first)
    second = frame(2, turn='RIGHT', phase='PLAY')
    second['turn_context']['round'] = 4     # 画面轮次标签提前跳变
    log.observe(second)
    turn_rows = [row for row in log.rows if row['kind'] != 'TURN']
    assert turn_rows and {row['round'] for row in turn_rows} == {3}


def test_same_physical_face_is_never_settled_twice(monkeypatch):
    import 屏幕桥接.situation as situation_module
    clock = {'now': 0.0}
    monkeypatch.setattr(situation_module.time, 'monotonic', lambda: clock['now'])
    log = SituationLog()
    clock['now'] = 100.0
    log.observe(frame(1, [card('杀', 'spade', 7)], turn='RIGHT'))
    clock['now'] = 130.0
    log.observe(frame(2, turn='RIGHT'))
    clock['now'] = 160.0
    log.observe(frame(3, [card('杀', 'spade', 7, center=(361, 671))], turn='RIGHT'))
    rows = texts(log)
    assert any('忽略疑似重复实体牌【杀♠7】' in text for text in rows)
    assert sum('使用【杀♠7】' in text for text in rows) == 1


def test_target_backfill_appends_a_patch_instead_of_rewriting():
    log = SituationLog()
    log.observe(frame(1, [card('杀', 'spade', 7)], turn='RIGHT'))
    original = dict(log.rows[-1])
    assert '（目标待确认）' in original['text']
    log.observe(frame(2, [card('闪', 'diamond', 11, center=(137, 398))], turn='RIGHT'))
    # 旧行原文不变，更正作为补丁行追加。
    kept = next(row for row in log.rows if row['sequence'] == original['sequence'])
    assert kept['text'] == original['text']
    patch = next(row for row in log.rows if row.get('supersedes') == original['sequence'])
    assert patch['revision'] == 2
    assert '对 4号位·孙权 使用【杀♠7】' in patch['text']


def test_each_match_starts_with_its_own_header():
    log = SituationLog()
    log.observe(frame(1, turn='SELF'))
    assert texts(log)[0] == '游戏开始'
    log.reset()
    log.observe(frame(2, turn='SELF'))
    assert texts(log)[0] == '游戏开始（本会话第2局）'


def test_rows_are_append_only_so_the_written_log_matches_memory():
    """逐条日志是即时追加写的：后续补全只能新增行，不能改旧行文本。"""
    log = SituationLog()
    log.observe(frame(1, [card('决斗', 'club', 1)], turn='LEFT'))
    snapshot_rows = [dict(row) for row in log.rows]
    log.observe(frame(2, turn='LEFT', RIGHT=player('陆逊', 3, 1)))
    by_sequence = {row['sequence']: row for row in log.rows}
    for saved in snapshot_rows:
        assert by_sequence[saved['sequence']]['text'] == saved['text']

def test_unexplained_hp_drop_then_recover_is_not_narrated():
    """没有伤害来源的掉血/回血不能写进日志（识别抖动）。"""
    log = SituationLog()
    log.observe(frame(1, turn='RIGHT'))
    log.observe(frame(2, turn='RIGHT', TOP=player('魏延', 3, 5)))
    log.observe(frame(3, turn='RIGHT', TOP=player('魏延', 4, 5)))
    rows = texts(log)
    assert not any('受到' in text for text in rows)
    assert not any('回复' in text for text in rows)
    assert log.hp_jitter_dropped >= 1 or log.hp_unexplained >= 1


def test_single_peach_explains_only_one_heal_row():
    """一次桃只能解释一次回复；没有新的桃/酒时，后续回血不写日志。"""
    log = SituationLog()
    log.observe(frame(1, seconds='16:02:00'), snapshot(TOP=confirmed('魏延', 3, 5)))
    log.observe(frame(2, [card('桃', 'heart', 7, center=(218, 180))],
                      seconds='16:02:01'), snapshot(TOP=confirmed('魏延', 3, 5)))
    log.observe(frame(3, seconds='16:02:02'), snapshot(TOP=confirmed('魏延', 4, 5)))
    log.observe(frame(4, seconds='16:02:03'), snapshot(TOP=confirmed('魏延', 5, 5)))
    heal_rows = [text for text in texts(log) if '回复' in text]
    assert len(heal_rows) == 1
    assert '魏延 回复1点体力' in heal_rows[0]


def test_thunder_slash_damage_is_labelled_thunder():
    log = SituationLog()
    log.observe(frame(1, [card('雷杀', 'club', 6)], turn='RIGHT', targets=['TOP']))
    log.observe(frame(2, turn='RIGHT', TOP=player('魏延', 3, 5)))
    rows = texts(log)
    assert any('受到1点雷电伤害' in text and '雷杀♣6' in text for text in rows)


def test_fire_attack_target_is_backfilled_from_reveal():
    """火攻使用行没读到指向时，由“被亮牌的人”补全目标（追加更正行）。"""
    log = SituationLog()
    log.observe(frame(1, [card('火攻', 'heart', 7)], turn='RIGHT'))
    assert any('目标待确认' in text for text in texts(log))
    log.observe(frame(2, [card('青龙偃月刀', 'spade', 5, center=(218, 180))],
                      turn='RIGHT', stage='SKILL_PROMPT'))
    rows = texts(log)
    assert any('魏延' in text and '火攻♥7' in text and '对 ' in text for text in rows), rows

def test_self_target_is_rejected_for_duel():
    """决斗不能对自己使用：推断出的自标必须丢弃，不能编出“对自己决斗”。"""
    log = SituationLog()
    log.observe(frame(1, [card('决斗', 'spade', 1)], turn='RIGHT', targets=['RIGHT']))
    rows = texts(log)
    assert any('使用【决斗♠A】（目标待确认）' in text for text in rows), rows
    assert not any('周瑜 对 2号位·周瑜' in text for text in rows)
    assert log.target_rejected_self >= 1


def test_fire_reveal_by_actor_does_not_fabricate_target():
    """火攻目标未知、亮牌者又解析成使用者自己时，不能把自己补成目标。"""
    log = SituationLog()
    log.observe(frame(1, [card('火攻', 'heart', 7)], turn='SELF'))
    assert any('使用【火攻♥7】（目标待确认）' in text for text in texts(log))
    log.observe(frame(2, [card('青龙偃月刀', 'spade', 5, center=(361, 673))],
                      turn='SELF', stage='SKILL_PROMPT'))
    rows = texts(log)
    assert not any('对 1号位·大乔 使用【火攻♥7】' in text for text in rows), rows
    assert not any('响应 1号位·大乔 的【火攻♥7】' in text for text in rows), rows
    assert any('展示【青龙偃月刀♠5】' in text for text in rows), rows


def test_target_is_backfilled_from_hand_loss_of_a_unique_steal_action():
    """某座位“失去1张手牌”是过河拆桥/顺手牵羊目标的唯一可核实证据。"""
    log = SituationLog()
    log.observe(frame(1, [card('过河拆桥', 'spade', 3)], turn='RIGHT'),
                snapshot(LEFT=confirmed('孙权', 3, 4)))
    assert any('使用【过河拆桥♠3】（目标待确认）' in text for text in texts(log))
    log.observe(frame(2, turn='RIGHT'), snapshot(LEFT=confirmed('孙权', 3, 3)))
    rows = texts(log)
    assert any('对 4号位·孙权 使用【过河拆桥♠3】' in text for text in rows), rows
    patch = next(row for row in log.rows if row.get('supersedes') is not None)
    assert patch['target_source'] == 'HAND_LOSS'


def test_target_is_backfilled_from_the_flash_responder():
    """杀的目标可由“谁打出闪”确认，且补丁行带 target_source。"""
    log = SituationLog()
    log.observe(frame(1, [card('杀', 'spade', 7)], turn='RIGHT'))
    log.observe(frame(2, [card('闪', 'diamond', 11, center=(137, 398))], turn='RIGHT'))
    patch = next(row for row in log.rows if row.get('supersedes') is not None)
    assert '对 4号位·孙权 使用【杀♠7】' in patch['text']
    assert patch['target_source'] == 'RESPONDER'


def test_self_target_cards_never_show_pending_target():
    """酒/无中生有/闪电按规则指向自己，不写“目标待确认”。"""
    log = SituationLog()
    log.observe(frame(1, [card('无中生有', 'heart', 8)], turn='RIGHT'))
    log.observe(frame(2, [card('酒', 'spade', 9)], turn='RIGHT'))
    rows = texts(log)
    assert not any('（目标待确认）' in text for text in rows), rows
    targets = [row.get('target') for row in log.rows if row.get('card') in ('无中生有', '酒')]
    assert targets and all(target == 'RIGHT' for target in targets), targets


def test_aoe_and_equipment_do_not_require_target():
    log = SituationLog()
    log.observe(frame(1, [card('南蛮入侵', 'spade', 11)], turn='RIGHT'))
    log.observe(frame(2, [card('青釭剑', 'spade', 6)], turn='RIGHT'))
    rows = texts(log)
    assert not any('（目标待确认）' in text for text in rows), rows
    assert any('（对所有其他角色）' in text for text in rows)


def test_two_ambiguous_line_candidates_keep_target_pending():
    """两条线分别指向两个座位时不回填，保持待确认并给原因码。"""
    log = SituationLog()
    log.observe(frame(1, [card('杀', 'spade', 7)], turn='RIGHT'))
    lines = [
        {'kind': 'LINE', 'from': [218, 250], 'to': [218, 180], 'length': 70.0,
         'confidence': 0.8},
        {'kind': 'LINE', 'from': [218, 250], 'to': [78, 375], 'length': 190.0,
         'confidence': 0.8},
    ]
    log.observe(frame(2, turn='RIGHT'), target_lines=lines)
    rows = texts(log)
    assert any('使用【杀♠7】（目标待确认）' in text for text in rows)
    assert not any('对 3号位' in text or '对 4号位' in text for text in rows)
    action = next(row for row in log.rows if '使用【杀♠7】' in (row.get('text') or ''))
    assert action['target_reason'] in ('NO_SIGNAL_YET', 'AMBIGUOUS',
                                       'UNIQUE_CANDIDATE_UNVERIFIED')


def test_dead_seat_cannot_be_backfilled_as_target():
    log = SituationLog()
    dead = dict(player('孙权', 3, 4), alive=False)
    log.observe(frame(1, [card('杀', 'spade', 7)], turn='RIGHT', targets=[]))
    log.observe(frame(2, [card('闪', 'diamond', 11, center=(137, 398))],
                      turn='RIGHT', LEFT=dead))
    rows = texts(log)
    assert not any('对 4号位·孙权 使用【杀♠7】' in text for text in rows), rows
    assert log.target_stats['rejected_dead'] >= 1


def test_target_stats_report_creation_and_backfill_counts():
    log = SituationLog()
    log.observe(frame(1, [card('杀', 'spade', 7)], turn='RIGHT'))
    log.observe(frame(2, [card('闪', 'diamond', 11, center=(137, 398))], turn='RIGHT'))
    stats = log.target_stats
    assert stats['actions'] >= 1
    assert stats['backfilled'] >= 1

# ---- task-19：阶段纠正 / 行级结构化字段 / 落点回填 ----------------

def test_action_rows_never_keep_discard_phase():
    """弃牌阶段不可能“使用/装备/响应”：行阶段按行的画面事实纠正为 PLAY。"""
    log = SituationLog()
    log.observe(frame(1, turn='RIGHT', phase='PLAY', stage='PLAY'))
    log.observe(frame(2, turn='RIGHT', phase='DISCARD',
                      stage='DISCARD_SELECTION'))
    assert log.observed_phase == 'DISCARD'
    action = log._add('4号位·吕布 使用【杀♠7】（目标待确认）',
                      kind='ATTACK', role='RIGHT', phase=None)
    assert action['phase'] == 'PLAY'
    discard = log._add('4号位·吕布 弃置【闪♦3】', kind='DISCARD', role='RIGHT')
    assert discard['phase'] == 'DISCARD'


def test_situation_reports_observed_phase_and_round():
    log = SituationLog()
    result = log.observe(frame(1, turn='RIGHT', phase='PLAY'))
    assert result['phase']['code'] in ('PREPARE', 'JUDGE', 'DRAW', 'PLAY',
                                       'DISCARD', 'FINISH')
    assert isinstance(result['round'], int) and result['round'] >= 1


def test_every_row_carries_target_source_evidence_and_reason():
    log = SituationLog()
    log.observe(frame(1, [card('杀', 'spade', 7)], turn='RIGHT'))
    pending = next(row for row in log.rows
                   if '使用【杀♠7】' in (row.get('text') or ''))
    for field in ('target', 'source', 'evidence_frame', 'reason'):
        assert field in pending, field
    assert pending['target'] is None
    assert pending['source'] is None
    assert pending['reason'] == 'NO_SIGNAL_YET'
    assert pending['evidence_frame'] == 1
    log.observe(frame(2, [card('闪', 'diamond', 11, center=(137, 398))],
                      turn='RIGHT'))
    patch = next(row for row in log.rows
                 if row.get('supersedes') == pending['sequence'])
    assert patch['target'] == 'LEFT'
    assert patch['source'] == 'RESPONDER'
    assert patch['evidence_frame'] == 2
    assert patch['reason'] is None


def test_landing_backfill_from_card_flight(monkeypatch):
    """牌从中央飞向目标、最后落点在头像锚点上 → 按落点补目标。"""
    import 屏幕桥接.situation as situation_module
    clock = {'now': 0.0}
    monkeypatch.setattr(situation_module.time, 'monotonic',
                        lambda: clock['now'])
    log = SituationLog()
    clock['now'] = 10.0
    log.observe(frame(1, [card('杀', 'spade', 7, center=(214, 412))],
                      turn='RIGHT', phase='PLAY', stage='PLAY'))
    clock['now'] = 10.3
    log.observe(frame(2, [card('杀', 'spade', 7, center=(150, 390))],
                      turn='RIGHT', phase='PLAY', stage='PLAY'))
    clock['now'] = 10.6
    log.observe(frame(3, [card('杀', 'spade', 7, center=(96, 380))],
                      turn='RIGHT', phase='PLAY', stage='PLAY'))
    clock['now'] = 11.0
    log.observe(frame(4, turn='RIGHT', phase='PLAY', stage='PLAY'))
    clock['now'] = 11.6
    log.observe(frame(5, turn='RIGHT', phase='PLAY', stage='PLAY'))
    patch = next(row for row in log.rows if row.get('supersedes') is not None)
    assert '对 4号位·孙权 使用【杀♠7】' in patch['text']
    assert '按落点推断' in patch['text']
    assert patch['target_source'] == 'CARD_LANDING'


def test_ambiguous_card_flight_keeps_target_pending(monkeypatch):
    import 屏幕桥接.situation as situation_module
    clock = {'now': 0.0}
    monkeypatch.setattr(situation_module.time, 'monotonic',
                        lambda: clock['now'])
    log = SituationLog()
    clock['now'] = 10.0
    log.observe(frame(1, [card('杀', 'spade', 7, center=(214, 412))],
                      turn='RIGHT', phase='PLAY', stage='PLAY'))
    clock['now'] = 10.4
    log.observe(frame(2, [card('杀', 'spade', 7, center=(210, 405))],
                      turn='RIGHT', phase='PLAY', stage='PLAY'))
    clock['now'] = 11.0
    log.observe(frame(3, turn='RIGHT', phase='PLAY', stage='PLAY'))
    clock['now'] = 11.6
    log.observe(frame(4, turn='RIGHT', phase='PLAY', stage='PLAY'))
    assert not any(row.get('supersedes') is not None for row in log.rows)
    assert any('（目标待确认）' in (row.get('text') or '') for row in log.rows)


def test_self_target_cards_do_not_repeat_seat_name():
    log = SituationLog()
    log.observe(frame(1, [card('酒', 'diamond', 9)], turn='RIGHT',
                      phase='PLAY', stage='PLAY'))
    row = next(row for row in log.rows if '【酒♦9】' in (row.get('text') or ''))
    assert '（对自己）' in row['text']
    assert '对 4号位' not in row['text']

# ---- task-22：目标转移类技能（流离 / 天香 / 铁索传导） ----------------

def _inject_skill(log, skill, actor, cards=None, frame=2):
    from 屏幕桥接 import skill_events as se
    log.skills.events.append({
        'event': se.SKILL_USE, 'status': 'CONFIRMED', 'skill': skill,
        'actor': actor, 'evidence': {'frame': frame}, 'payload': {}})
    if cards:
        log.skills.events.append({
            'event': se.SKILL_COST, 'skill': skill, 'actor': actor,
            'payload': {'cards': cards}, 'evidence': {'frame': frame}})


def test_liuli_redirect_writes_canonical_transfer_row():
    """流离：原位（大乔）→ 转移后目标（魏延），保留原目标并写规范转移行。"""
    from 屏幕桥接 import skill_events as se
    log = SituationLog()
    log.observe(frame(1, [card('雷杀', 'spade', 4)], turn='RIGHT'))
    _inject_skill(log, '流离', 'SELF',
                  cards=[{'name': '藤甲', 'suit': 'club', 'rank': 2}], frame=2)
    log.observe(frame(2, turn='RIGHT', TOP=player('魏延', 3, 5)))
    rows = texts(log)
    redirect_text = next((text for text in rows if '技能【流离】将【雷杀♠4】' in text),
                         None)
    assert redirect_text, rows
    assert '大乔' in redirect_text and '魏延' in redirect_text
    assert '转移给' in redirect_text
    assert '弃置 藤甲♣2' in redirect_text
    redirect_row = next(row for row in log.rows
                        if '技能【流离】将【雷杀♠4】' in row['text'])
    assert redirect_row['kind'] == 'SKILL_REDIRECT'
    assert redirect_row['target_original'] == 'SELF'
    assert redirect_row['target'] == 'TOP'
    redirect = redirect_row['redirect']
    assert redirect['from_target'] == 'SELF' and redirect['to_target'] == 'TOP'
    assert redirect['card']['name'] == '雷杀'
    assert redirect['cost_card']['name'] == '藤甲'
    patch = next(row for row in log.rows
                 if row.get('supersedes') is not None)
    assert patch['target'] == 'TOP'
    assert patch['target_original'] == 'SELF'
    events = [row for row in log.skills.events
              if row.get('event') == se.SKILL_REDIRECT]
    assert events and events[-1]['skill'] == '流离'


def test_liuli_without_transfer_evidence_writes_pending_not_guess(monkeypatch):
    import 屏幕桥接.situation as situation_module
    clock = {'now': 0.0}
    monkeypatch.setattr(situation_module.time, 'monotonic',
                        lambda: clock['now'])
    log = SituationLog()
    clock['now'] = 10.0
    log.observe(frame(1, [card('杀', 'club', 3)], turn='RIGHT'))
    _inject_skill(log, '流离', 'SELF', frame=2)
    for number in range(2, 50):
        clock['now'] = 10.0 + number * 0.3
        log.observe(frame(number, turn='RIGHT'))
    rows = texts(log)
    pending = [text for text in rows if '技能【流离】转移待确认' in text]
    assert pending, rows
    assert not any('技能【流离】将【' in text for text in rows), rows
    pending_row = next(row for row in log.rows
                       if '技能【流离】转移待确认' in row['text'])
    assert pending_row['redirect']['to_target'] is None
    assert pending_row['redirect']['reason']


def test_tianxiang_transfers_damage_to_second_victim():
    """天香：同一来源同一数值的伤害出现在另一座位 → 伤害转移行。"""
    log = SituationLog()
    log.observe(frame(1, [card('南蛮入侵', 'spade', 7)], turn='RIGHT',
                      stage='PLAY'))
    _inject_skill(log, '天香', 'SELF', frame=2)
    log.observe(frame(2, turn='RIGHT', SELF=player('大乔', 3, 5)))
    log.observe(frame(3, turn='RIGHT', SELF=player('大乔', 3, 5),
                      TOP=player('魏延', 3, 5)))
    rows = texts(log)
    transfer = [text for text in rows if '技能【天香】将【南蛮入侵' in text]
    assert transfer, rows
    assert '转移给' in transfer[0] and '魏延' in transfer[0]
    row = next(row for row in log.rows
               if '技能【天香】将【南蛮入侵' in row['text'])
    assert row['redirect']['type'] == 'DAMAGE'
    assert row['redirect']['from_target'] == 'SELF'
    assert row['redirect']['to_target'] == 'TOP'
    assert row['target_original'] == 'SELF'


def test_chain_conduction_between_chained_seats():
    """铁索连环：横置座位受到属性伤害后传导给另一横置座位。"""
    log = SituationLog()
    log.observe(frame(1, [card('铁索连环', 'club', 12)], turn='RIGHT',
                      targets=['TOP', 'SELF']))
    log._note_damage_redirect('SELF', 2, '雷电',
                              {'name': '雷杀', 'suit': 'spade', 'rank': 4,
                               'face': '雷杀♠4'}, None)
    log._note_damage_redirect('TOP', 2, '雷电',
                              {'name': '雷杀', 'suit': 'spade', 'rank': 4,
                               'face': '雷杀♠4'}, None)
    rows = texts(log)
    chain = [text for text in rows if text.startswith('铁索连环传导：')]
    assert chain, rows
    assert '【雷杀♠4】' in chain[0] and '从 ' in chain[0] and '传导给' in chain[0]
    row = next(row for row in log.rows
               if row['text'].startswith('铁索连环传导：'))
    assert row['redirect']['type'] == 'CHAIN'
    assert row['redirect']['from_target'] == 'SELF'
    assert row['redirect']['to_target'] == 'TOP'
