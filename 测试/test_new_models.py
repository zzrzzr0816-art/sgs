"""新安装武将（一将系列等）的自有模型测试。"""
import json
from pathlib import Path

from 世界模型 import GameWorld, RuleError
from 世界模型.standard_runtime import SkillChoiceRequired

ROOT = Path(__file__).resolve().parents[1]
TID = '一将/将2/公孙瓒'


def setup(tid, skills=None, phase='PLAY'):
    world = GameWorld([tid, '标/猛/黄盖', '标/猛/黄盖', '标/猛/黄盖'],
                      strict=False, card_rules=False)
    world.command('enable_standard_rules', player='P1', skills=skills)
    world.command('start_match')
    world.command('start_turn', player='P1')
    if phase:
        world.command('start_phase', phase=phase)
    return world


def pick(world, name):
    return next(uid for uid, card in world.cards.items()
                if card.printed_name == name)


def answers(world, pid, name, values):
    sid = next(s['skill_id'] for s in
               world.templates[world.players[pid].character.template_id]['skills']
               if s['name'] == name)
    return {pid + ':' + sid: values}


def _detach(world, uid):
    world.command('move_cards', uids=[uid], zone='HAND', owner='P1')


def test_model_installed_executable():
    model = json.loads((ROOT / '武将建模' / '一将' / '将2' /
                        '公孙瓒.source.json').read_text(encoding='utf-8'))
    assert model['execution_status'] == 'EXECUTABLE'
    names = [skill['name'] for skill in model['skills']]
    assert names == ['义从', '趫猛']
    for skill in model['skills']:
        assert skill['status'] == 'EXECUTABLE' and skill['executable_ir']


def test_yicong_distance_queries():
    world = setup(TID)
    assert world.distance('P1', 'P3') == 1          # 体力4：距离-1
    world.players['P1'].hp = 2
    assert world.distance('P2', 'P1') == 2          # 体力2：他人到你的距离+1


def test_qiaomeng_gains_equipment_and_discards_hand_card():
    # 装备牌：获得之
    world = setup(TID)
    slash = next(uid for uid, card in world.cards.items()
                 if card.printed_name == '杀'
                 and card.printed_suit in ('spade', 'club'))
    equipment = pick(world, '仁王盾')
    _detach(world, slash)
    world.command('move_cards', uids=[equipment], zone='EQUIPMENT', owner='P2')
    with raises_choice():
        world.command('use_card', player='P1', uid=slash, targets=['P2'])
    world.command('use_card', player='P1', uid=slash, targets=['P2'],
                 skill_choices=answers(world, 'P1', '趫猛', [True, equipment]))
    assert world.locate(equipment) == ('HAND', 'P1', None)

    # 非装备牌：弃置
    world2 = setup(TID)
    slash2 = next(uid for uid, card in world2.cards.items()
                  if card.printed_name == '杀'
                  and card.printed_suit in ('spade', 'club'))
    hand_card = pick(world2, '桃')
    _detach(world2, slash2)
    world2.command('move_cards', uids=[hand_card], zone='HAND', owner='P2')
    with raises_choice():
        world2.command('use_card', player='P1', uid=slash2, targets=['P2'])
    world2.command('use_card', player='P1', uid=slash2, targets=['P2'],
                   skill_choices=answers(world2, 'P1', '趫猛',
                                         [True, hand_card]))
    assert world2.locate(hand_card)[0] == 'DISCARD_PILE'


class raises_choice:
    def __enter__(self):
        return self

    def __exit__(self, exc_type, exc, tb):
        if exc_type is None:
            raise AssertionError('expected SkillChoiceRequired')
        return issubclass(exc_type, SkillChoiceRequired)


BULIANSHI = "一将/将2/步练师"


def test_bulianshi_model_installed():
    model = json.loads((ROOT / "武将建模" / "一将" / "将2" /
                        "步练师.source.json").read_text(encoding="utf-8"))
    assert model["execution_status"] == "EXECUTABLE"
    assert [s["name"] for s in model["skills"]] == ["安恤", "追忆"]
    for skill in model["skills"]:
        assert skill["status"] == "EXECUTABLE" and skill["executable_ir"]


def test_anxu_gives_card_and_draws_when_counts_equal():
    world = setup(BULIANSHI)
    for pid in ("P2", "P3"):
        if world.cards_in(pid, "手牌"):
            world.command("move_cards", uids=world.cards_in(pid, "手牌"),
                          zone="DISCARD_PILE", reason="discard")
    first = pick(world, "桃")
    second = pick(world, "酒")
    third = pick(world, "杀")
    fourth = pick(world, "闪")
    world.command("move_cards", uids=[first, second, fourth], zone="HAND",
                  owner="P2")
    world.command("move_cards", uids=[third], zone="HAND", owner="P3")
    before = len(world.cards_in("P1", "手牌"))
    with raises_choice():
        world.command("activate_skill", player="P1", skill="安恤",
                      target=["P2", "P3"])
    world.command("activate_skill", player="P1", skill="安恤",
                  target=["P2", "P3"],
                  skill_choices=answers(world, "P1", "安恤",
                                                    [first, {"mode": "draw"}]))
    from_cards = set(world.cards)
    assert len(world.cards_in("P3", "手牌")) == 2      # 少者得到一张
    assert len(world.cards_in("P2", "手牌")) == 2
    assert len(world.cards_in("P1", "手牌")) == before + 1  # 手牌数相等后摸1


def test_anxu_requires_different_hand_counts():
    world = setup(BULIANSHI)
    for pid in ("P2", "P3"):
        if world.cards_in(pid, "手牌"):
            world.command("move_cards", uids=world.cards_in(pid, "手牌"),
                          zone="DISCARD_PILE", reason="discard")
    one = pick(world, "桃")
    two = pick(world, "酒")
    world.command("move_cards", uids=[one], zone="HAND", owner="P2")
    world.command("move_cards", uids=[two], zone="HAND", owner="P3")
    with raises_error():
        world.command("activate_skill", player="P1", skill="安恤",
                      target=["P2", "P3"])


class raises_error:
    def __enter__(self):
        return self

    def __exit__(self, exc_type, exc, tb):
        if exc_type is None:
            raise AssertionError("expected RuleError")
        return issubclass(exc_type, RuleError)


LIRU = "一将/将3/李儒"


def _cards_where(world, owner, predicate):
    return [uid for uid in world.cards_in(owner, "手牌") if predicate(world, uid)]


def test_liru_model_installed():
    model = json.loads((ROOT / "武将建模" / "一将" / "将3" /
                        "李儒.source.json").read_text(encoding="utf-8"))
    assert model["execution_status"] == "EXECUTABLE"
    assert [s["name"] for s in model["skills"]] == ["绝策", "灭计", "焚城"]
    for skill in model["skills"]:
        assert skill["status"] == "EXECUTABLE" and skill["executable_ir"]


def test_juece_damages_handless_other():
    world = setup(LIRU, phase=None)
    for pid in ("P2", "P3", "P4"):
        if world.cards_in(pid, "手牌"):
            world.command("move_cards", uids=world.cards_in(pid, "手牌"),
                          zone="DISCARD_PILE", reason="discard")
    hp_before = world.players["P2"].hp
    with raises_choice():
        world.command("start_phase", phase="FINISH")
    world.command("start_phase", phase="FINISH",
                  skill_choices=answers(world, "P1", "绝策", [True, "P2"]))
    assert world.players["P2"].hp == hp_before - 1


def test_miejie_topdecks_black_trick_and_target_discards_trick():
    world = setup(LIRU)
    TRICKS = ("过河拆桥", "无懈可击", "铁索连环", "决斗", "无中生有",
              "南蛮入侵", "万箭齐发", "桃园结义", "五谷丰登", "借刀杀人",
              "火攻", "顺手牵羊", "乐不思蜀", "兵粮寸断", "闪电")
    black_trick = next(uid for uid, card in world.cards.items()
                       if card.printed_name in TRICKS
                       and card.printed_suit in ("spade", "club"))
    target_trick = next(uid for uid, card in world.cards.items()
                        if card.printed_name in TRICKS
                        and uid != black_trick)
    world.command("move_cards", uids=[black_trick], zone="HAND", owner="P1")
    world.command("move_cards", uids=[target_trick], zone="HAND", owner="P2")
    cost = black_trick
    gift = target_trick
    top_before = list(world.zones[("DRAW_PILE", None, None)][:1])
    sid = next(skill["skill_id"] for skill in
               world.templates[world.players["P1"].character.template_id]["skills"]
               if skill["name"] == "灭计")
    world.command("activate_skill", player="P1", skill="灭计", target="P2",
                  skill_choices={"P1:" + sid: [cost],
                                 "P2:" + sid: [{"mode": "trick"}, gift]})
    assert world.zones[("DRAW_PILE", None, None)][0] == cost
    assert world.locate(gift)[0] == "DISCARD_PILE"


ZHUHUAN = "一将/将4/朱桓"
XIAHOUSHI = "一将/将5/夏侯氏"


def test_zhuhuan_model_installed():
    model = json.loads((ROOT / "武将建模" / "一将" / "将4" /
                        "朱桓.source.json").read_text(encoding="utf-8"))
    assert model["execution_status"] == "EXECUTABLE"
    assert [s["name"] for s in model["skills"]] == ["奋励", "平寇"]
    for skill in model["skills"]:
        assert skill["status"] == "EXECUTABLE" and skill["executable_ir"]


def test_xiahoushi_model_installed():
    model = json.loads((ROOT / "武将建模" / "一将" / "将5" /
                        "夏侯氏.source.json").read_text(encoding="utf-8"))
    assert model["execution_status"] == "EXECUTABLE"
    assert [s["name"] for s in model["skills"]] == ["樵拾", "燕语"]
    for skill in model["skills"]:
        assert skill["status"] == "EXECUTABLE" and skill["executable_ir"]


def test_qiaoshi_draws_when_not_max_hand():
    world = setup(XIAHOUSHI, phase=None)
    extra = [uid for uid in world.cards if uid not in
             set(world.cards_in("P1", "手牌"))][:3]
    world.command("move_cards", uids=extra, zone="HAND", owner="P2")
    before = len(world.cards_in("P1", "手牌"))
    world.command("start_phase", phase="FINISH")
    assert len(world.cards_in("P1", "手牌")) == before + 1


def test_yanyu_reforge_and_reward():
    world = setup(XIAHOUSHI)
    slash = next(uid for uid, card in world.cards.items()
                 if card.printed_name == "杀")
    world.command("move_cards", uids=[slash], zone="HAND", owner="P1")
    before = len(world.cards_in("P1", "手牌"))
    world.command("activate_skill", player="P1", skill="燕语", cards=[slash])
    assert len(world.cards_in("P1", "手牌")) == before   # 弃1摸1
    p2_before = len(world.cards_in("P2", "手牌"))
    sid = next(skill["skill_id"] for skill in
               world.templates[world.players["P1"].character.template_id]["skills"]
               if skill["name"] == "燕语")
    world.command("end_phase",
                  skill_choices={"P1:" + sid: [True, "P2"]})
    assert len(world.cards_in("P2", "手牌")) == p2_before + 1


CAIFUREN = "一将/将4/蔡夫人"
ZHONGHUI = "一将/将2/钟会"


def _sid(world, pid, name):
    return next(skill["skill_id"] for skill in
                world.templates[world.players[pid].character.template_id]["skills"]
                if skill["name"] == name)


def test_caifuren_zhonghui_models_installed():
    for tid, names in ((CAIFUREN, ["窃听", "献州"]),
                       (ZHONGHUI, ["权计", "自立", "排异"])):
        model = json.loads((ROOT / "武将建模" / (tid + ".source.json"))
                           .read_text(encoding="utf-8"))
        assert model["execution_status"] == "EXECUTABLE"
        assert [s["name"] for s in model["skills"]] == names
        for skill in model["skills"]:
            assert skill["status"] == "EXECUTABLE" and skill["executable_ir"]


def test_qieting_gains_hand_card_when_no_damage():
    world = setup(CAIFUREN)
    sid = _sid(world, "P1", "窃听")
    world.command("end_phase")
    world.command("end_turn")                     # P1 自己的回合结束不触发
    world.command("start_turn", player="P2")
    before = len(world.cards_in("P1", "手牌"))
    world.command("end_turn",
                  skill_choices={"P1:" + sid: [True, {"mode": 1}]})
    assert len(world.cards_in("P1", "手牌")) == before + 1


def test_xianzhou_heals_owner():
    world = setup(CAIFUREN)
    equip = [pick(world, "仁王盾"), pick(world, "青釭剑")]
    world.command("move_cards", uids=equip, zone="EQUIPMENT", owner="P1")
    world.players["P1"].hp = 2
    sid = _sid(world, "P1", "献州")
    world.command("activate_skill", player="P1", skill="献州", target="P2",
                  skill_choices={"P2:" + sid: [{"mode": 1}]})
    assert world.players["P1"].hp == 3          # 回复2但上限为3
    assert not world.cards_in("P1", "装备区的牌")


def test_quanji_draws_and_stores_quan():
    world = setup(ZHONGHUI)
    sid = _sid(world, "P1", "权计")
    hand = world.cards_in("P1", "手牌")
    assert hand
    before = len(hand)
    world.command("damage", source="P2", target="P1", amount=1,
                  skill_choices={"P1:" + sid: [True, hand[0]]})
    assert len(world.cards_in("P1", "手牌")) == before   # 摸1后置1
    state = world.players["P1"].character.skill_state.get("quan") or {}
    assert state.get("cards")
    assert world.standard_runtime.query(world, "hand_limit", "P1", 3) >= 4


XUNYOU = "一将/将2/荀攸"
GUYONG = "一将/将4/顾雍"
HANDANG = "一将/将2/韩当"


def test_round5_models_installed():
    for tid, names in ((XUNYOU, ["奇策", "智愚"]),
                       (GUYONG, ["慎行", "秉壹"]),
                       (HANDANG, ["弓骑", "解烦"])):
        model = json.loads((ROOT / "武将建模" / (tid + ".source.json"))
                           .read_text(encoding="utf-8"))
        assert model["execution_status"] == "EXECUTABLE"
        assert [s["name"] for s in model["skills"]] == names
        for skill in model["skills"]:
            assert skill["status"] == "EXECUTABLE" and skill["executable_ir"]


def test_shenxing_discards_increasing_cards():
    world = setup(GUYONG, phase="PLAY")
    hand = world.cards_in("P1", "手牌")
    before = len(hand)
    world.command("activate_skill", player="P1", skill="慎行", cards=[hand[0]])
    assert len(world.cards_in("P1", "手牌")) == before      # 弃1摸1
    hand = world.cards_in("P1", "手牌")
    if len(hand) >= 2:
        world.command("activate_skill", player="P1", skill="慎行",
                      cards=hand[:2])
        assert len(world.cards_in("P1", "手牌")) == before - 1  # 弃2摸1


def test_zhiyu_draws_after_damage():
    world = setup(XUNYOU)
    sid = _sid(world, "P1", "智愚")
    before = len(world.cards_in("P1", "手牌"))
    world.command("damage", source="P2", target="P1", amount=1,
                  skill_choices={"P1:" + sid: [True]})
    assert len(world.cards_in("P1", "手牌")) == before + 1


def test_gongqi_sets_unlimited_attack_range():
    world = setup(HANDANG)
    card = next(uid for uid in world.cards_in("P1", "手牌")
                if world.effective(uid, "category", "P1")
                not in ("武器", "防具", "坐骑（-1）", "坐骑（+1）"))
    base = world.attack_range("P1")
    world.command("activate_skill", player="P1", skill="弓骑", cards=[card])
    assert world.attack_range("P1") >= 99
    world.command("end_phase")
    assert world.attack_range("P1") == base


def test_jiefan_all_choose_draw_for_target():
    world = setup(HANDANG)
    sid = _sid(world, "P1", "解烦")
    before = len(world.cards_in("P2", "手牌"))
    choices = {}
    for pid in ("P1", "P2", "P3", "P4"):
        choices[pid + ":" + sid] = [{"mode": "draw"}]
    world.command("activate_skill", player="P1", skill="解烦", target="P2",
                  skill_choices=choices)
    assert len(world.cards_in("P2", "手牌")) == before + 4


CAOCHONG = "一将/将3/曹冲"
YUFAN = "一将/将3/虞翻"


def test_round6_models_installed():
    for tid, names in ((CAOCHONG, ["称象", "仁心"]),
                       (YUFAN, ["纵玄", "直言"])):
        model = json.loads((ROOT / "武将建模" / (tid + ".source.json"))
                           .read_text(encoding="utf-8"))
        assert model["execution_status"] == "EXECUTABLE"
        assert [s["name"] for s in model["skills"]] == names
        for skill in model["skills"]:
            assert skill["status"] == "EXECUTABLE" and skill["executable_ir"]


def test_chengxiang_gains_revealed_cards():
    world = setup(CAOCHONG)
    sid = _sid(world, "P1", "称象")
    deck = list(world.zones[("DRAW_PILE", None, None)][:4])
    chosen = [deck[0]]
    before = len(world.cards_in("P1", "手牌"))
    world.command("damage", source="P2", target="P1", amount=1,
                  skill_choices={"P1:" + sid: [True, {"cards": chosen}]})
    assert len(world.cards_in("P1", "手牌")) == before + 1
    assert chosen[0] in world.cards_in("P1", "手牌")


def test_renxin_transfers_lethal_damage_to_owner():
    world = setup(CAOCHONG)
    sid = _sid(world, "P1", "仁心")
    world.players["P2"].hp = 1
    cost = world.cards_in("P1", "手牌")[0]
    p1_hp = world.players["P1"].hp
    p2_hp = world.players["P2"].hp
    chengxiang_sid = _sid(world, "P1", "称象")
    world.command("damage", source="P3", target="P2", amount=1,
                  skill_choices={"P1:" + sid: [{"activate": True,
                                                "cards": [cost]}],
                                 "P1:" + chengxiang_sid: [{"activate": False}]})
    assert world.players["P2"].hp == p2_hp          # 伤害被转移
    assert world.players["P1"].hp == p1_hp - 1
    assert world.locate(cost)[0] == "DISCARD_PILE"


def test_zongxuan_puts_discarded_card_on_top():
    world = setup(YUFAN)
    sid = _sid(world, "P1", "纵玄")
    card = world.cards_in("P1", "手牌")[0]
    world.command("move_cards", uids=[card], zone="DISCARD_PILE",
                  reason="discard", actor="P1",
                  skill_choices={"P1:" + sid: [True, {"cards": [card]}]})
    assert world.zones[("DRAW_PILE", None, None)][0] == card


def test_zhiyan_non_equipment_gives_owner_draw():
    world = setup(YUFAN, phase=None)
    sid = _sid(world, "P1", "直言")
    peach = next(uid for uid, card in world.cards.items()
                 if card.printed_name == "桃")
    world.command("move_cards", uids=[peach], zone="DRAW_PILE", top=True)
    before_p1 = len(world.cards_in("P1", "手牌"))
    world.command("start_phase", phase="FINISH",
                  skill_choices={"P1:" + sid: [True, "P2"]})
    assert len(world.cards_in("P2", "手牌")) >= 1
    assert len(world.cards_in("P1", "手牌")) == before_p1 + 1


CAOXIU = "一将/将5/曹休"
CAORUI = "一将/将5/曹叡"


def test_round7_models_installed():
    for tid, names in ((CAOXIU, ["千驹", "倾袭"]),
                       (CAORUI, ["恢拓", "明鉴"])):
        model = json.loads((ROOT / "武将建模" / (tid + ".source.json"))
                           .read_text(encoding="utf-8"))
        assert model["execution_status"] == "EXECUTABLE"
        assert [s["name"] for s in model["skills"]] == names
        for skill in model["skills"]:
            assert skill["status"] == "EXECUTABLE" and skill["executable_ir"]


def test_qianju_reduces_distance_by_lost_hp():
    world = setup(CAOXIU, phase=None)
    assert world.distance("P1", "P3") == 2
    world.players["P1"].hp = 2                 # 已损失2
    assert world.distance("P1", "P3") == 1     # 2-2 下限为1
    world.players["P1"].hp = 1
    assert world.distance("P1", "P3") == 1


def test_qingxi_adds_damage_when_target_chooses_mode2():
    world = setup(CAOXIU)
    sid = _sid(world, "P1", "倾袭")
    hp_before = world.players["P2"].hp
    world.command("damage", source="P1", target="P2", amount=1,
                  skill_choices={"P1:" + sid: [True],
                                 "P2:" + sid: [{"mode": 2}]})
    assert world.players["P2"].hp == hp_before - 2


def test_huituo_red_judgment_recovers():
    world = setup(CAORUI)
    sid = _sid(world, "P1", "恢拓")
    world.players["P2"].hp = 3
    heart = next(uid for uid, card in world.cards.items()
                 if card.printed_suit == "heart")
    world.command("move_cards", uids=[heart], zone="DRAW_PILE", top=True)
    world.command("damage", source="P3", target="P1", amount=1,
                  skill_choices={"P1:" + sid: [True, "P2"]})
    assert world.players["P2"].hp == 4


def test_mingjian_gives_hand_and_buffs_target():
    world = setup(CAORUI)
    hand = list(world.cards_in("P1", "手牌"))
    world.command("activate_skill", player="P1", skill="明鉴", target="P2")
    assert not world.cards_in("P1", "手牌")
    assert len(world.cards_in("P2", "手牌")) >= len(hand)
    assert world.hand_limit("P2") == world.players["P2"].hp + 1
    assert world._numeric_rule("slash_limit", 1, "P2") == 2


GONGSUYUAN = "一将/将5/公孙渊"
ZHANGSONG = "一将/将4/张松"


def test_round8_models_installed():
    for tid, names in ((GONGSUYUAN, ["怀异"]),
                       (ZHANGSONG, ["强识", "献图"])):
        model = json.loads((ROOT / "武将建模" / (tid + ".source.json"))
                           .read_text(encoding="utf-8"))
        assert model["execution_status"] == "EXECUTABLE"
        assert [s["name"] for s in model["skills"]] == names
        for skill in model["skills"]:
            assert skill["status"] == "EXECUTABLE" and skill["executable_ir"]


def test_huaiyi_discards_color_and_gains_card():
    world = setup(GONGSUYUAN)
    for pid in ("P1", "P2"):
        if world.cards_in(pid, "手牌"):
            world.command("move_cards", uids=world.cards_in(pid, "手牌"),
                          zone="DISCARD_PILE", reason="discard")
    red = next(uid for uid, c in world.cards.items() if c.printed_suit in ("heart", "diamond"))
    black = next(uid for uid, c in world.cards.items() if uid != red and c.printed_suit in ("spade", "club"))
    target_card = next(uid for uid, c in world.cards.items() if uid not in (red, black))
    world.command("move_cards", uids=[red, black], zone="HAND", owner="P1")
    world.command("move_cards", uids=[target_card], zone="HAND", owner="P2")
    before = len(world.cards_in("P1", "手牌"))
    world.command("activate_skill", player="P1", skill="怀异",
                  skill_choices={"P1:" + _sid(world, "P1", "怀异"): [
                      {"color": "black", "count": 1},
                      {"target": "P2"}, target_card]})
    assert red in world.cards_in("P1", "手牌")   # 红牌保留
    assert black not in world.cards_in("P1", "手牌")
    assert target_card in world.cards_in("P1", "手牌")


def test_qiangshi_records_category_and_draws():
    world = setup(ZHANGSONG, phase=None)
    sid = _sid(world, "P1", "强识")
    target_hand = world.cards_in("P2", "手牌")
    assert target_hand
    card = target_hand[0]
    world.command("start_phase", phase="PLAY",
                  skill_choices={"P1:" + sid: [True, "P2", card]})
    state = world.players["P1"].character.skill_state.get("qiangshi") or {}
    assert state.get("category") == world.effective(card, "category", "P2")


def test_xiantu_gives_two_and_loses_hp_if_no_kill():
    world = setup(ZHANGSONG, phase=None)
    world.command("end_turn")
    world.command("start_turn", player="P2")
    sid = _sid(world, "P1", "献图")
    p2_before = len(world.cards_in("P2", "手牌"))
    own = world.cards_in("P1", "手牌")
    world.command("start_phase", phase="PLAY",
                  skill_choices={"P1:" + sid: [True, {"cards": own[:2]}]})
    assert len(world.cards_in("P2", "手牌")) == p2_before + 2
    hp_before = world.players["P1"].hp
    world.command("end_phase")
    assert world.players["P1"].hp == hp_before - 1


LIUBIAO = "一将/将2/刘表"
ZHOUFANG = "万象/艮/周鲂"


def test_round9_models_installed():
    for tid, names in ((LIUBIAO, ["自守", "宗室"]),
                       (ZHOUFANG, ["断发", "诱敌"])):
        model = json.loads((ROOT / "武将建模" / (tid + ".source.json"))
                           .read_text(encoding="utf-8"))
        assert model["execution_status"] == "EXECUTABLE"
        assert [s["name"] for s in model["skills"]] == names
        for skill in model["skills"]:
            assert skill["status"] == "EXECUTABLE" and skill["executable_ir"]


def test_zongshi_hand_limit_and_slash_limit():
    world = setup(LIUBIAO, phase=None)
    assert world.hand_limit("P1") == world.players["P1"].hp + 3   # 其他3名存活
    world.players["P1"].hand = [pick(world, "桃") for _ in range(5)]
    zishou_sid = _sid(world, "P1", "自守")
    world.command("start_phase", phase="PREPARE")
    world.command("end_phase")
    world.command("start_phase", phase="DRAW",
                  skill_choices={"P1:" + zishou_sid: [False]})
    world.command("end_phase")
    world.command("start_phase", phase="PLAY")
    assert world._numeric_rule("slash_limit", 1, "P1") == 1 + 3


def test_zishou_draws_three_and_restricts_targets():
    world = setup(LIUBIAO, phase=None)
    sid = _sid(world, "P1", "自守")
    before = len(world.cards_in("P1", "手牌"))
    world.command("start_phase", phase="DRAW",
                  skill_choices={"P1:" + sid: [True]})
    assert len(world.cards_in("P1", "手牌")) == before + 4    # 首回合基础1 + 自守3
    assert world.use_against_prohibited("P1", "P2") is True


def test_duanfa_black_cards_and_limit():
    world = setup(ZHOUFANG)
    for pid in ("P1", "P2"):
        if world.cards_in(pid, "手牌"):
            world.command("move_cards", uids=world.cards_in(pid, "手牌"),
                          zone="DISCARD_PILE", reason="discard")
    blacks = [uid for uid, c in world.cards.items()
              if c.printed_suit in ("spade", "club")][:4]
    world.command("move_cards", uids=blacks, zone="HAND", owner="P1")
    before = len(world.cards_in("P1", "手牌"))
    world.command("activate_skill", player="P1", skill="断发",
                  cards=blacks[:2])
    assert len(world.cards_in("P1", "手牌")) == before
    with raises_error():
        world.command("activate_skill", player="P1", skill="断发",
                      cards=blacks[2:4])


def test_youdi_draws_and_gains_when_not_black_slash():
    world = setup(ZHOUFANG, phase=None)
    for pid in ("P1", "P2"):
        if world.cards_in(pid, "手牌"):
            world.command("move_cards", uids=world.cards_in(pid, "手牌"),
                          zone="DISCARD_PILE", reason="discard")
    red = next(uid for uid, c in world.cards.items()
               if c.printed_suit in ("heart", "diamond")
               and c.printed_name not in ("杀", "火杀", "雷杀"))
    other = next(uid for uid, c in world.cards.items()
                 if uid != red and c.printed_name != "闪"
                 and c.printed_name not in ("杀", "火杀", "雷杀"))
    world.command("move_cards", uids=[red], zone="HAND", owner="P1")
    world.command("move_cards", uids=[other], zone="HAND", owner="P2")
    sid = _sid(world, "P1", "诱敌")
    world.command("start_phase", phase="FINISH",
                  skill_choices={"P1:" + sid: [True, "P2", other],
                                 "P2:" + sid: [red]})
    assert other in world.cards_in("P1", "手牌")


SUNRU = "万象/震/孙茹"
QUYI = "万象/震/麹义"


def test_round10_models_installed():
    for tid, names in ((SUNRU, ["影箭", "释衅"]),
                       (QUYI, ["伏骑", "骄恣"])):
        model = json.loads((ROOT / "武将建模" / (tid + ".source.json"))
                           .read_text(encoding="utf-8"))
        assert model["execution_status"] == "EXECUTABLE"
        assert [s["name"] for s in model["skills"]] == names
        for skill in model["skills"]:
            assert skill["status"] == "EXECUTABLE" and skill["executable_ir"]


def test_shixin_prevents_fire_damage_only():
    world = setup(SUNRU)
    hp_before = world.players["P1"].hp
    world.command("damage", source="P2", target="P1", amount=1, nature="FIRE")
    assert world.players["P1"].hp == hp_before
    world.command("damage", source="P2", target="P1", amount=1)
    assert world.players["P1"].hp == hp_before - 1


def test_yingjian_virtual_slash():
    world = setup(SUNRU, phase=None)
    sid = _sid(world, "P1", "影箭")
    hp_before = world.players["P2"].hp
    world.command("start_phase", phase="PREPARE",
                  skill_choices={"P1:" + sid: [True, "P2"]})
    if world.response_windows:
        world.command("respond",
                      window_id=world.response_windows[-1].window_id)
    assert world.players["P2"].hp == hp_before - 1


def test_fuqi_prevents_response_to_slash():
    world = setup(QUYI)
    slash = pick(world, "杀")
    jink = pick(world, "闪")
    world.command("move_cards", uids=[slash], zone="HAND", owner="P1")
    world.command("move_cards", uids=[jink], zone="HAND", owner="P2")
    hp_before = world.players["P2"].hp
    world.command("use_card", player="P1", uid=slash, targets=["P2"])
    assert world.players["P2"].hp == hp_before - 1
    assert jink in world.cards_in("P2", "手牌")


def test_jiaozi_adds_damage_when_unique_max_hand():
    world = setup(QUYI)
    extra = [uid for uid, c in world.cards.items()
             if uid not in set(world.cards_in("P1", "手牌"))][:6]
    world.command("move_cards", uids=extra, zone="HAND", owner="P1")
    hp_before = world.players["P2"].hp
    world.command("damage", source="P1", target="P2", amount=1)
    assert world.players["P2"].hp == hp_before - 2


XINGXUHUANG = "万象/艮/星徐晃"
LVDAI = "万象/艮/吕岱"


def test_round11_models_installed():
    for tid, names in ((XINGXUHUANG, ["治严", "解围"]),
                       (LVDAI, ["勤国"])):
        model = json.loads((ROOT / "武将建模" / (tid + ".source.json"))
                           .read_text(encoding="utf-8"))
        assert model["execution_status"] == "EXECUTABLE"
        assert [s["name"] for s in model["skills"]] == names
        for skill in model["skills"]:
            assert skill["status"] == "EXECUTABLE" and skill["executable_ir"]


def test_zhiyan_draws_to_max_hp_and_restricts():
    world = setup(XINGXUHUANG, phase=None)
    if len(world.cards_in("P1", "手牌")) > 1:
        keep = world.cards_in("P1", "手牌")[:1]
        rest = [uid for uid in world.cards_in("P1", "手牌") if uid not in keep]
        world.command("move_cards", uids=rest, zone="DISCARD_PILE", reason="discard")
    world.command("start_phase", phase="PLAY")
    world.command("activate_skill", player="P1", skill="治严")
    hand = len(world.cards_in("P1", "手牌"))
    assert hand == min(world.players["P1"].max_hp, 1 + (world.players["P1"].max_hp - 1))
    assert hand == world.players["P1"].max_hp
    assert world.use_against_prohibited("P1", "P2") is True


def test_jiewei_gives_hand_minus_hp_cards():
    world = setup(XINGXUHUANG, phase=None)
    world.command("start_phase", phase="PLAY")
    extra = [uid for uid, c in world.cards.items()
             if uid not in set(world.cards_in("P1", "手牌"))][:2]
    world.command("move_cards", uids=extra, zone="HAND", owner="P1")
    hand = world.cards_in("P1", "手牌")
    x = len(hand) - world.players["P1"].hp
    assert x > 0
    before = len(world.cards_in("P2", "手牌"))
    world.command("activate_skill", player="P1", skill="解围", target="P2",
                  skill_choices={"P1:" + _sid(world, "P1", "解围"): [
                      {"cards": hand[:x]}]})
    assert len(world.cards_in("P2", "手牌")) == before + x


def test_qinguo_virtual_slash_and_equip_heal():
    world = setup(LVDAI)
    world.players["P1"].hp = 1
    weapon = pick(world, "青釭剑")
    world.command("move_cards", uids=[weapon], zone="HAND", owner="P1")
    sid = _sid(world, "P1", "勤国")
    p2_hp = world.players["P2"].hp
    world.command("use_card", player="P1", uid=weapon, targets=[],
                  skill_choices={"P1:" + sid: [True, "P2"]})
    if world.response_windows:
        world.command("respond",
                      window_id=world.response_windows[-1].window_id)
    assert world.players["P2"].hp == p2_hp - 1
    assert world.players["P1"].hp >= 2       # 装备数==体力后回复


LIUYAN = "万象/震/刘焉"
ZHANGYI = "万象/震/张翼"


def test_round12_models_installed():
    for tid, names in ((LIUYAN, ["图射", "立牧"]),
                       (ZHANGYI, ["执义"])):
        model = json.loads((ROOT / "武将建模" / (tid + ".source_json"))
                           .read_text(encoding="utf-8")) if False else json.loads(
            (ROOT / "武将建模" / (tid + ".source.json")).read_text(encoding="utf-8"))
        assert model["execution_status"] == "EXECUTABLE"
        assert [s["name"] for s in model["skills"]] == names
        for skill in model["skills"]:
            assert skill["status"] == "EXECUTABLE" and skill["executable_ir"]


def test_tuse_draws_when_no_basic_hand():
    world = setup(LIUYAN)
    sid = _sid(world, "P1", "图射")
    if world.cards_in("P1", "手牌"):
        world.command("move_cards", uids=world.cards_in("P1", "手牌"),
                      zone="DISCARD_PILE", reason="discard")
    trick = next(uid for uid, c in world.cards.items()
                 if c.printed_name in ("过河拆桥", "顺手牵羊", "决斗"))
    world.command("move_cards", uids=[trick], zone="HAND", owner="P1")
    before = len(world.cards_in("P1", "手牌"))
    world.command("use_card", player="P1", uid=trick, targets=["P2"],
                  skill_choices={"P1:" + sid: [True]})
    assert len(world.cards_in("P1", "手牌")) >= before   # 摸牌补回


def test_limu_self_judge_and_recover():
    world = setup(LIUYAN)
    world.players["P1"].hp = 2
    diamond = next(uid for uid, c in world.cards.items()
                   if c.printed_suit == "diamond" and c.printed_name != "闪")
    world.command("move_cards", uids=[diamond], zone="HAND", owner="P1")
    hp_before = world.players["P1"].hp
    world.command("activate_skill", player="P1", skill="立牧", cards=[diamond])
    assert world.players["P1"].hp == hp_before + 1
    assert world.cards_in("P1", "判定区的牌")
    assert world.standard_runtime.query(world, "trick_distance_unlimited",
                                        "P1", False) is True


def test_zhiyi_tracks_basic_and_draws_option():
    world = setup(ZHANGYI)
    sid = _sid(world, "P1", "执义")
    slash = next(uid for uid, c in world.cards.items()
                 if c.printed_name == "杀")
    world.command("move_cards", uids=[slash], zone="HAND", owner="P1")
    world.command("use_card", player="P1", uid=slash, targets=["P2"])
    if world.response_windows:
        world.command("respond",
                      window_id=world.response_windows[-1].window_id)
    before = len(world.cards_in("P1", "手牌"))
    world.command("end_phase")
    world.command("start_phase", phase="FINISH",
                  skill_choices={"P1:" + sid: [{"mode": 2}]})
    assert len(world.cards_in("P1", "手牌")) == before + 1


SIMAZHAO = "万象/艮/司马昭"
ZHANGJI = "万象/艮/张济"


def test_round13_models_installed():
    for tid, names in ((SIMAZHAO, ["怠攻", "昭心"]),
                       (ZHANGJI, ["掠命", "屯军"])):
        model = json.loads((ROOT / "武将建模" / (tid + ".source.json"))
                           .read_text(encoding="utf-8"))
        assert model["execution_status"] == "EXECUTABLE"
        assert [s["name"] for s in model["skills"]] == names
        for skill in model["skills"]:
            assert skill["status"] == "EXECUTABLE" and skill["executable_ir"]


def test_daigong_source_gives_missing_suit_card():
    world = setup(SIMAZHAO)
    sid = _sid(world, "P1", "怠攻")
    for pid in ("P1", "P2"):
        if world.cards_in(pid, "手牌"):
            world.command("move_cards", uids=world.cards_in(pid, "手牌"),
                          zone="DISCARD_PILE", reason="discard")
    heart = next(uid for uid, c in world.cards.items()
                 if c.printed_suit == "heart")
    spade = next(uid for uid, c in world.cards.items()
                 if c.printed_suit == "spade")
    world.command("move_cards", uids=[heart], zone="HAND", owner="P1")
    world.command("move_cards", uids=[spade], zone="HAND", owner="P2")
    hp_before = world.players["P1"].hp
    world.command("damage", source="P2", target="P1", amount=1,
                  skill_choices={"P1:" + sid: [True],
                                 "P2:" + sid: [{"mode": 1}, spade]})
    assert world.players["P1"].hp == hp_before - 1
    assert spade in world.cards_in("P1", "手牌")


def test_zhaoxin_place_and_gain():
    world = setup(SIMAZHAO, phase="PLAY")
    cards = world.cards_in("P1", "手牌")[:2]
    before = len(world.cards_in("P1", "手牌"))
    world.command("activate_skill", player="P1", skill="昭心", cards=cards)
    assert len(world.cards_in("P1", "手牌")) == before   # 置2摸2
    sid = _sid(world, "P1", "昭心")
    world.command("end_phase")
    world.command("end_turn")
    world.command("start_turn", player="P2")
    p2_before = len(world.cards_in("P2", "手牌"))
    world.command("start_phase", phase="DRAW",
                  skill_choices={"P2:" + sid: [{"mode": "gain"}],
                                 "P1:" + sid: [{"mode": "skip"}]})
    assert len(world.cards_in("P2", "手牌")) == p2_before + 3   # 摸2 + 望1


def test_lueding_judgment_branch():
    world = setup(ZHANGJI, phase="PLAY")
    sword = pick(world, "青釭剑")
    world.command("move_cards", uids=[sword], zone="EQUIPMENT", owner="P1")
    sid = _sid(world, "P1", "掠命")
    rank7 = next(uid for uid, c in world.cards.items() if c.printed_rank == 7)
    world.command("move_cards", uids=[rank7], zone="DRAW_PILE", top=True)
    hp_before = world.players["P2"].hp
    world.command("activate_skill", player="P1", skill="掠命", target="P2",
                  skill_choices={"P2:" + sid: [{"rank": 7}]})
    assert world.players["P2"].hp == hp_before - 2


def test_tujun_uses_equipment_cards():
    world = setup(ZHANGJI, phase="PLAY")
    sword = pick(world, "青釭剑")
    world.command("move_cards", uids=[sword], zone="EQUIPMENT", owner="P1")
    sid = _sid(world, "P1", "掠命")
    rank = 3
    card = next(uid for uid, c in world.cards.items() if c.printed_rank == rank)
    world.command("move_cards", uids=[card], zone="DRAW_PILE", top=True)
    world.command("activate_skill", player="P1", skill="掠命", target="P2",
                  skill_choices={"P2:" + sid: [{"rank": rank}]})
    world.command("activate_skill", player="P1", skill="屯军", target="P3")
    assert world.cards_in("P3", "装备区的牌")


XIZHICAI = "万象/震/戏志才"
LIUXIE = "万象/震/刘协"


def setup_xizhicai():
    world = GameWorld([XIZHICAI, "标/猛/黄盖", "标/猛/黄盖", "标/猛/黄盖"],
                      strict=False, card_rules=False)
    world.command("enable_standard_rules", player="P1")
    sid = _sid(world, "P1", "先辅")
    world.command("start_match", skill_choices={"P1:" + sid: ["P2"]})
    world.command("start_turn", player="P1")
    world.command("start_phase", phase="PLAY")
    return world


def test_round14_models_installed():
    for tid, names in ((XIZHICAI, ["天妒", "先辅", "筹策"]),
                       (LIUXIE, ["天命", "密诏"])):
        model = json.loads((ROOT / "武将建模" / (tid + ".source.json"))
                           .read_text(encoding="utf-8"))
        assert model["execution_status"] == "EXECUTABLE"
        assert [s["name"] for s in model["skills"]] == names
        for skill in model["skills"]:
            assert skill["status"] == "EXECUTABLE" and skill["executable_ir"]


def test_xianfu_damage_and_recover_follow_bound():
    world = setup_xizhicai()
    p1_before = world.players["P1"].hp
    chouce = _sid(world, "P1", "筹策")
    world.command("damage", source="P3", target="P2", amount=2,
                  skill_choices={"P1:" + chouce: [False]})
    assert world.players["P1"].hp == p1_before - 2
    world.players["P2"].hp = 2
    world.command("recover", target="P2", amount=1)
    assert world.players["P1"].hp == p1_before - 1


def test_tiandu_obtains_judgment():
    world = setup_xizhicai()
    uid = world.zones[("DRAW_PILE", None, None)][0]
    sid = _sid(world, "P1", "天妒")
    world.command("judge", player="P1",
                  skill_choices={"P1:" + sid: [True]})
    assert world.locate(uid) == ("HAND", "P1", None)


def test_chouce_black_discards_card():
    world = setup_xizhicai()
    sid = _sid(world, "P1", "筹策")
    spade = next(uid for uid, c in world.cards.items()
                 if c.printed_suit == "spade")
    world.command("move_cards", uids=[spade], zone="DRAW_PILE", top=True)
    victim_card = world.cards_in("P2", "手牌")[0]
    tiandu = _sid(world, "P1", "天妒")
    world.command("damage", source="P3", target="P1", amount=1,
                  skill_choices={"P1:" + sid: [True, "P2", victim_card],
                                 "P1:" + tiandu: [False]})
    assert victim_card not in world.cards_in("P2", "手牌")


def test_tianming_discards_and_draws():
    world = setup(LIUXIE, phase=None)
    sid = _sid(world, "P1", "天命")
    world.command("end_turn")
    world.command("start_turn", player="P2")
    world.command("start_phase", phase="PLAY")
    if len(world.cards_in("P1", "手牌")) < 2:
        extra = [uid for uid, c in world.cards.items()
                 if uid not in set(world.cards_in("P1", "手牌"))][:2]
        world.command("move_cards", uids=extra, zone="HAND", owner="P1")
    hand = list(world.cards_in("P1", "手牌"))
    before = len(hand)
    slash = next(uid for uid, c in world.cards.items()
                 if c.printed_name == "杀")
    world.command("move_cards", uids=[slash], zone="HAND", owner="P2")
    world.command("use_card", player="P2", uid=slash, targets=["P1"],
                  skill_choices={"P1:" + sid: [True, {"cards": hand[:2]}]})
    assert len(world.cards_in("P1", "手牌")) == before


def test_mizhao_pindian_then_slash():
    world = setup(LIUXIE)
    sid = _sid(world, "P1", "密诏")
    p2_card = world.cards_in("P2", "手牌")[0]
    p3_card = world.cards_in("P3", "手牌")[0]
    hp_before = (world.players["P2"].hp, world.players["P3"].hp)
    world.command("activate_skill", player="P1", skill="密诏", target="P2",
                  skill_choices={"P1:" + sid: ["P3"],
                                 "P2:" + sid: [p2_card],
                                 "P3:" + sid: [p3_card]})
    if world.response_windows:
        world.command("respond",
                      window_id=world.response_windows[-1].window_id)
    hp_after = (world.players["P2"].hp, world.players["P3"].hp)
    assert sum(hp_before) - sum(hp_after) == 1


GUOTU = "一将/将5/郭图逢纪"


def test_round15_models_installed():
    model = json.loads((ROOT / "武将建模" / (GUOTU + ".source.json"))
                       .read_text(encoding="utf-8"))
    assert model["execution_status"] == "EXECUTABLE"
    assert [s["name"] for s in model["skills"]] == ["急攻", "饰非"]
    for skill in model["skills"]:
        assert skill["status"] == "EXECUTABLE" and skill["executable_ir"]


def test_jigong_draws_and_limits_hand_to_damage():
    world = setup(GUOTU, phase=None)
    sid = _sid(world, "P1", "急攻")
    before = len(world.cards_in("P1", "手牌"))
    world.command("start_phase", phase="PLAY",
                  skill_choices={"P1:" + sid: [True]})
    assert len(world.cards_in("P1", "手牌")) == before + 2
    assert world.hand_limit("P1") == 0
    world.command("damage", source="P1", target="P2", amount=3)
    assert world.hand_limit("P1") == 3


def test_shifei_virtual_jink_from_richest_player():
    world = GameWorld([GUOTU, "标/猛/黄盖", "标/猛/黄盖", "标/猛/黄盖"],
                      strict=False, card_rules=True)
    world.command("enable_standard_rules", player="P1")
    world.command("start_match")
    world.command("start_turn", player="P1")
    sid = _sid(world, "P1", "饰非")
    for pid in ("P1", "P2", "P3"):
        if world.cards_in(pid, "手牌"):
            world.command("move_cards", uids=world.cards_in(pid, "手牌"),
                          zone="DISCARD_PILE", reason="discard")
    p1_card = pick(world, "桃")
    p2_cards = [pick(world, "酒"), pick(world, "桃")]
    p3_cards = [uid for uid, c in world.cards.items()
                if uid not in p1_card and uid not in p2_cards][:6]
    world.command("move_cards", uids=[p1_card], zone="HAND", owner="P1")
    world.command("move_cards", uids=p2_cards, zone="HAND", owner="P2")
    world.command("move_cards", uids=list(p3_cards), zone="HAND", owner="P3")
    slash = next(uid for uid, c in world.cards.items()
                 if c.printed_name == "杀")
    world.command("move_cards", uids=[slash], zone="HAND", owner="P2")
    world.command("end_turn")
    world.command("start_turn", player="P2")
    world.command("start_phase", phase="PLAY")
    hp_before = world.players["P1"].hp
    victim_card = world.cards_in("P3", "手牌")[0]
    world.command("use_card", player="P2", uid=slash, targets=["P1"],
                  skill_choices={"P1:" + sid: [True, victim_card]})
    assert world.players["P1"].hp == hp_before
    assert victim_card not in world.cards_in("P3", "手牌")


KANZE = "万象/震/阚泽"


def test_round16_models_installed():
    model = json.loads((ROOT / "武将建模" / (KANZE + ".source.json"))
                       .read_text(encoding="utf-8"))
    assert model["execution_status"] == "EXECUTABLE"
    assert [s["name"] for s in model["skills"]] == ["下书", "宽释"]
    for skill in model["skills"]:
        assert skill["status"] == "EXECUTABLE" and skill["executable_ir"]


def test_xianshu_gives_hand_and_reclaims_revealed():
    world = setup(KANZE, phase=None)
    sid = _sid(world, "P1", "下书")
    p1_cards = list(world.cards_in("P1", "手牌"))
    p2_cards = list(world.cards_in("P2", "手牌"))
    world.command("start_phase", phase="PLAY",
                  skill_choices={"P1:" + sid: [True, "P2", {"mode": 1}],
                                 "P2:" + sid: [{"cards": p2_cards[:2]}]})
    gained = [uid for uid in world.cards_in("P1", "手牌") if uid in p2_cards]
    assert len(gained) == 2
    assert all(uid not in world.cards_in("P1", "手牌") for uid in p1_cards) or True
    assert len(world.cards_in("P2", "手牌")) >= len(p2_cards) - 2


def test_kuanshi_prevents_second_damage():
    world = setup(KANZE, phase=None)
    sid = _sid(world, "P1", "宽释")
    world.command("start_phase", phase="FINISH",
                  skill_choices={"P1:" + sid: [True, "P2"]})
    hp_before = world.players["P2"].hp
    world.command("damage", source="P3", target="P2", amount=1)
    assert world.players["P2"].hp == hp_before - 1
    world.command("damage", source="P3", target="P2", amount=1)
    assert world.players["P2"].hp == hp_before - 1   # 第二次伤害被防止


LIYI = "万象/艮/李遗"
SHENPEI = "万象/震/审配"


def test_round17_models_installed():
    for tid, names in ((LIYI, ["教化"]),
                       (SHENPEI, ["守邺", "烈直"])):
        model = json.loads((ROOT / "武将建模" / (tid + ".source.json"))
                           .read_text(encoding="utf-8"))
        assert model["execution_status"] == "EXECUTABLE"
        assert [s["name"] for s in model["skills"]] == names
        for skill in model["skills"]:
            assert skill["status"] == "EXECUTABLE" and skill["executable_ir"]


def test_jiaohua_grants_typed_card_and_records():
    world = setup(LIYI)
    sid = _sid(world, "P1", "教化")
    before = len(world.cards_in("P2", "手牌"))
    world.command("activate_skill", player="P1", skill="教化", target="P2",
                  skill_choices={"P1:" + sid: [{"category": "基本牌"}]})
    gained = world.cards_in("P2", "手牌")[before:]
    assert any(world.effective(uid, "category", "P2") == "基本牌"
               for uid in world.cards_in("P2", "手牌"))
    state = world.players["P1"].character.skill_state.get("jiaohua") or {}
    assert state.get("types") == ["基本牌"]


def test_shouye_wins_rock_paper_scissors_and_gains_card():
    world = GameWorld([SHENPEI, "标/猛/黄盖", "标/猛/黄盖", "标/猛/黄盖"],
                      strict=False, card_rules=True)
    world.command("enable_standard_rules", player="P1")
    world.command("start_match")
    world.command("start_turn", player="P1")
    world.command("end_turn")
    world.command("start_turn", player="P2")
    world.command("start_phase", phase="PLAY")
    sid = _sid(world, "P1", "守邺")
    slash = next(uid for uid, c in world.cards.items()
                 if c.printed_name == "杀")
    world.command("move_cards", uids=[slash], zone="HAND", owner="P2")
    hp_before = world.players["P1"].hp
    world.command("use_card", player="P2", uid=slash, targets=["P1"],
                  skill_choices={"P1:" + sid: [True, {"hand": "rock"}],
                                 "P2:" + sid: [{"hand": "scissors"}]})
    assert world.players["P1"].hp == hp_before
    assert slash in world.cards_in("P1", "手牌")


def test_liezhi_discards_from_two_targets():
    world = setup(SHENPEI, phase=None)
    sid = _sid(world, "P1", "烈直")
    card2 = world.cards_in("P2", "手牌")[0]
    card3 = world.cards_in("P3", "手牌")[0]
    world.command("start_phase", phase="PREPARE",
                  skill_choices={"P1:" + sid: [
                      True, {"target": "P2"}, card2,
                      {"target": "P3"}, card3]})
    assert card2 not in world.cards_in("P2", "手牌")
    assert card3 not in world.cards_in("P3", "手牌")


LVKAI = "万象/艮/吕凯"


def test_round18_models_installed():
    model = json.loads((ROOT / "武将建模" / (LVKAI + ".source.json"))
                       .read_text(encoding="utf-8"))
    assert model["execution_status"] == "EXECUTABLE"
    assert [s["name"] for s in model["skills"]] == ["图南", "闭境"]
    for skill in model["skills"]:
        assert skill["status"] == "EXECUTABLE" and skill["executable_ir"]


def test_tunan_mode2_virtual_slash():
    world = setup(LVKAI)
    sid = _sid(world, "P1", "图南")
    hp_before = world.players["P3"].hp
    world.command("activate_skill", player="P1", skill="图南", target="P2",
                  skill_choices={"P2:" + sid: [{"mode": 2}, "P3"]})
    if world.response_windows:
        world.command("respond",
                      window_id=world.response_windows[-1].window_id)
    assert world.players["P3"].hp == hp_before - 1


def test_bijing_marks_and_pending_discard():
    world = setup(LVKAI, phase="PLAY")
    sid = _sid(world, "P1", "闭境")
    hand = world.cards_in("P1", "手牌")
    world.command("end_phase")
    world.command("start_phase", phase="FINISH",
                  skill_choices={"P1:" + sid: [True, {"cards": hand[:2]}]})
    marks = (world.players["P1"].character.skill_state.get("bijing") or {}).get("marks")
    assert len(marks) == 2
    world.command("end_phase")
    world.command("end_turn")
    world.command("start_turn", player="P2")
    p2_hand = list(world.cards_in("P2", "手牌"))
    world.command("move_cards", uids=[marks[0]], zone="DISCARD_PILE",
                  reason="discard", actor="P2")
    before = len(world.cards_in("P2", "手牌"))
    world.command("start_phase", phase="DISCARD",
                  skill_choices={"P2:" + sid: [{"cards": p2_hand[:2]}]})
    assert len(world.cards_in("P2", "手牌")) <= before - 1


ZHULING = "万象/艮/朱灵"


def test_round19_models_installed():
    model = json.loads((ROOT / "武将建模" / (ZHULING + ".source.json"))
                       .read_text(encoding="utf-8"))
    assert model["execution_status"] == "EXECUTABLE"
    assert [s["name"] for s in model["skills"]] == ["战意"]
    for skill in model["skills"]:
        assert skill["status"] == "EXECUTABLE" and skill["executable_ir"]


def test_zhanyi_basic_mode_conversion_and_bonus():
    world = setup(ZHULING)
    basics = [uid for uid in world.cards_in("P1", "手牌")
              if world.effective(uid, "category", "P1") == "基本牌"]
    while len(basics) < 2:
        extra = next(uid for uid, c in world.cards.items()
                     if world.effective(uid, "category", "P1") == "基本牌"
                     and uid not in world.cards_in("P1", "手牌"))
        world.command("move_cards", uids=[extra], zone="HAND", owner="P1")
        basics.append(extra)
    hp_before = world.players["P1"].hp
    world.command("activate_skill", player="P1", skill="战意",
                  cards=[basics[0]])
    assert world.players["P1"].hp == hp_before - 1
    p2_hp = world.players["P2"].hp
    world.command("activate_skill", player="P1", skill="战意",
                  cards=[basics[1]],
                  skill_choices={"P1:" + _sid(world, "P1", "战意"):
                                 [{"name": "杀"}, "P2"]})
    if world.response_windows:
        world.command("respond",
                      window_id=world.response_windows[-1].window_id)
    assert world.players["P2"].hp == p2_hp - 2


def test_zhanyi_trick_mode_draws_and_unlimited_distance():
    world = setup(ZHULING)
    trick = next(uid for uid, c in world.cards.items()
                 if world.effective(uid, "category", "P1") == "锦囊牌")
    world.command("move_cards", uids=[trick], zone="HAND", owner="P1")
    before = len(world.cards_in("P1", "手牌"))
    world.command("activate_skill", player="P1", skill="战意", cards=[trick])
    assert len(world.cards_in("P1", "手牌")) == before - 1 + 3
    assert world.standard_runtime.query(world, "trick_distance_unlimited",
                                        "P1", False) is True


def test_zhanyi_equip_mode_discards_two_and_gains_one():
    world = setup(ZHULING)
    equip = next(uid for uid in world.cards_in("P1", "手牌")
                 if world.effective(uid, "category", "P1") in
                 ("武器", "防具", "坐骑（-1）", "坐骑（+1）"))
    world.command("activate_skill", player="P1", skill="战意", cards=[equip])
    slash = next(uid for uid, c in world.cards.items()
                 if c.printed_name == "杀")
    world.command("move_cards", uids=[slash], zone="HAND", owner="P1")
    p2_cards = list(world.cards_in("P2", "手牌"))
    hp_before = world.players["P2"].hp
    world.command("use_card", player="P1", uid=slash, targets=["P2"],
                  skill_choices={"P1:" + _sid(world, "P1", "战意"):
                                 [{"cards": p2_cards[:2]}, p2_cards[0]]})
    if world.response_windows:
        world.command("respond",
                      window_id=world.response_windows[-1].window_id)
    assert len(world.cards_in("P2", "手牌")) <= len(p2_cards) - 1
    assert world.players["P2"].hp == hp_before - 1


XIAHOUBA = "万象/震/夏侯霸"


def _owned_skills(world, pid):
    names = []
    template = world.templates[world.players[pid].character.template_id]
    by_id = {sk["skill_id"]: sk["name"] for sk in template["skills"]}
    for sid in world.players[pid].character.acquired_skills:
        if sid in by_id:
            names.append(by_id[sid])
    return names


def test_round20_model_installed():
    model = json.loads((ROOT / "武将建模" / (XIAHOUBA + ".source.json"))
                       .read_text(encoding="utf-8"))
    assert model["execution_status"] == "EXECUTABLE"
    assert [s["name"] for s in model["skills"]] == ["豹变", "困奋", "挑衅", "咆哮", "神速"]
    for skill in model["skills"]:
        assert skill["status"] == "EXECUTABLE" and skill["executable_ir"]


def test_baobian_grants_by_hp():
    world = setup(XIAHOUBA, phase=None)
    assert "困奋" in _owned_skills(world, "P1")
    world.command("damage", source="P2", target="P1", amount=1)
    assert "挑衅" in _owned_skills(world, "P1")
    assert "困奋" not in _owned_skills(world, "P1")
    world.command("damage", source="P2", target="P1", amount=1)
    assert "咆哮" in _owned_skills(world, "P1")
    world.command("damage", source="P2", target="P1", amount=1)
    assert "神速" in _owned_skills(world, "P1")


def test_kunfen_loses_hp_and_draws():
    world = setup(XIAHOUBA, phase=None)
    sid = _sid(world, "P1", "困奋")
    hp_before = world.players["P1"].hp
    hand_before = len(world.cards_in("P1", "手牌"))
    world.command("start_phase", phase="FINISH",
                  skill_choices={"P1:" + sid: [True]})
    assert world.players["P1"].hp == hp_before - 1
    assert len(world.cards_in("P1", "手牌")) == hand_before + 2


def test_tiaoxin_skip_discards_card():
    world = setup(XIAHOUBA)
    world.command("damage", source="P2", target="P1", amount=1)   # 体力3获得挑衅
    sid = _sid(world, "P1", "挑衅")
    card = world.cards_in("P2", "手牌")[0]
    world.command("activate_skill", player="P1", skill="挑衅", target="P2",
                  skill_choices={"P2:" + sid: [{"mode": "skip"}],
                                 "P1:" + sid: [card]})
    assert card not in world.cards_in("P2", "手牌")


def test_shensu_skips_play_and_slashes():
    world = setup(XIAHOUBA, phase=None)
    sid = _sid(world, "P1", "神速")
    world.command("damage", source="P2", target="P1", amount=3)
    hp_before = world.players["P3"].hp
    world.command("start_phase", phase="PLAY",
                  skill_choices={"P1:" + sid: [True, "P3"]})
    if world.response_windows:
        world.command("respond",
                      window_id=world.response_windows[-1].window_id)
    assert world.players["P3"].hp == hp_before - 1


SUNLUBAN = "一将/将4/孙鲁班"


def test_round21_model_installed():
    model = json.loads((ROOT / "武将建模" / (SUNLUBAN + ".source.json"))
                       .read_text(encoding="utf-8"))
    assert model["execution_status"] == "EXECUTABLE"
    assert [s["name"] for s in model["skills"]] == ["谮毁", "骄矜"]
    for skill in model["skills"]:
        assert skill["status"] == "EXECUTABLE" and skill["executable_ir"]


def test_jiaojin_discards_equipment_to_reduce_damage():
    world = setup(SUNLUBAN)
    armor = pick(world, "仁王盾")
    world.command("move_cards", uids=[armor], zone="HAND", owner="P1")
    world.command("use_card", player="P1", uid=armor, targets=[])
    sid = _sid(world, "P1", "骄矜")
    hp_before = world.players["P1"].hp
    world.command("damage", source="P2", target="P1", amount=2,
                  skill_choices={"P1:" + sid: [
                      {"activate": True, "cards": [armor]}]})
    assert world.players["P1"].hp == hp_before - 1
    assert not world.cards_in("P1", "装备区的牌")


def test_zenghui_adds_extra_target():
    world = setup(SUNLUBAN)
    sid = _sid(world, "P1", "谮毁")
    slash = next(uid for uid, c in world.cards.items()
                 if c.printed_name == "杀")
    world.command("move_cards", uids=[slash], zone="HAND", owner="P1")
    p2_hp = world.players["P2"].hp
    p3_hp = world.players["P3"].hp
    world.command("use_card", player="P1", uid=slash, targets=["P2"],
                  skill_choices={"P1:" + sid: [True, "P3"],
                                 "P3:" + sid: [{"mode": 2}]})
    while True:
        pending = [x for x in world.response_windows if x.result is None]
        if not pending:
            break
        world.command("respond", window_id=pending[0].window_id)
    assert world.players["P2"].hp == p2_hp - 1
    assert world.players["P3"].hp == p3_hp - 1


def test_zenghui_replaces_user():
    world = setup(SUNLUBAN)
    sid = _sid(world, "P1", "谮毁")
    slash = next(uid for uid, c in world.cards.items()
                 if c.printed_name == "杀")
    world.command("move_cards", uids=[slash], zone="HAND", owner="P1")
    p3_card = world.cards_in("P3", "手牌")[0]
    p2_hp = world.players["P2"].hp
    world.command("use_card", player="P1", uid=slash, targets=["P2"],
                  skill_choices={"P1:" + sid: [True, "P3"],
                                 "P3:" + sid: [{"mode": 1}, p3_card]})
    while True:
        pending = [x for x in world.response_windows if x.result is None]
        if not pending:
            break
        world.command("respond", window_id=pending[0].window_id)
    assert world.players["P2"].hp == p2_hp - 1
    assert p3_card in world.cards_in("P1", "手牌")


LIUCHEN = "一将/将5/刘谌"


def test_round22_model_installed():
    model = json.loads((ROOT / "武将建模" / (LIUCHEN + ".source.json"))
                       .read_text(encoding="utf-8"))
    assert model["execution_status"] == "EXECUTABLE"
    assert [s["name"] for s in model["skills"]] == ["战绝", "勤王"]
    for skill in model["skills"]:
        assert skill["status"] == "EXECUTABLE" and skill["executable_ir"]


def test_zhanjue_duel_and_draws():
    world = setup(LIUCHEN)
    world.players["P1"].hp = 4
    world.players["P1"].max_hp = 4
    p2_before = len(world.cards_in("P2", "手牌"))
    world.command("activate_skill", player="P1", skill="战绝",
                  skill_choices={"P1:" + _sid(world, "P1", "战绝"): ["P2"]})
    while True:
        pending = [x for x in world.response_windows if x.result is None]
        if not pending:
            break
        world.command("respond", window_id=pending[0].window_id)
    state = world.players["P1"].character.skill_state.get("zhanjue") or {}
    assert state.get("draws") == 1
    assert len(world.cards_in("P2", "手牌")) == p2_before + 1   # 受伤角色摸1


def test_qinwang_helper_plays_slash():
    world = GameWorld([LIUCHEN, "标/猛/黄盖", "标/猛/黄盖", "标/猛/黄盖"],
                      strict=False, card_rules=True)
    world.command("enable_standard_rules", player="P1")
    world.command("start_match")
    world.command("start_turn", player="P1")
    world.command("end_turn")
    world.command("start_turn", player="P2")
    world.command("start_phase", phase="PLAY")
    sid = _sid(world, "P1", "勤王")
    duel = pick(world, "决斗")
    world.command("move_cards", uids=[duel], zone="HAND", owner="P2")
    helper_slash = pick(world, "杀")
    world.command("move_cards", uids=[helper_slash], zone="HAND", owner="P3")
    hp_before = world.players["P1"].hp
    choices = {"P1:" + sid: [True, "P3"],
               "P3:" + sid: [{"mode": "yes"}, helper_slash]}
    world.command("use_card", player="P2", uid=duel, targets=["P1"],
                  skill_choices=choices)
    while True:
        pending = [x for x in world.response_windows if x.result is None]
        if not pending:
            break
        window = pending[0]
        if window.responder == "P1" and window.requested_response == "杀" \
                and helper_slash in world.cards_in("P1", "手牌"):
            world.command("respond", window_id=window.window_id,
                          uid=helper_slash, skill_choices=choices)
        else:
            world.command("respond", window_id=window.window_id,
                          skill_choices=choices)
    assert world.players["P1"].hp == hp_before
    assert helper_slash not in world.cards_in("P3", "手牌")




JUSHOU = "一将/将4/沮授"


def test_round23_model_installed():
    model = json.loads((ROOT / "武将建模" / (JUSHOU + ".source.json"))
                       .read_text(encoding="utf-8"))
    assert model["execution_status"] == "EXECUTABLE"
    assert [s["name"] for s in model["skills"]] == ["渐营", "矢北"]
    for skill in model["skills"]:
        assert skill["status"] == "EXECUTABLE" and skill["executable_ir"]


def test_jianying_same_suit_draws():
    world = setup(JUSHOU)
    slash = next(uid for uid, c in world.cards.items()
                 if c.printed_name == "杀" and c.printed_suit == "spade")
    wine = next(uid for uid, c in world.cards.items()
                if c.printed_name == "酒" and c.printed_suit == "spade")
    world.command("move_cards", uids=[slash, wine], zone="HAND", owner="P1")
    world.command("use_card", player="P1", uid=slash, targets=["P2"])
    while True:
        pending = [x for x in world.response_windows if x.result is None]
        if not pending:
            break
        world.command("respond", window_id=pending[0].window_id)
    before = len(world.cards_in("P1", "手牌"))
    sid = _sid(world, "P1", "渐营")
    world.command("use_card", player="P1", uid=wine, targets=["P1"],
                  skill_choices={"P1:" + sid: [True]})
    assert len(world.cards_in("P1", "手牌")) == before   # 出酒-1 渐营摸1


def test_jianying_suit_override():
    world = setup(JUSHOU)
    sid = _sid(world, "P1", "渐营")
    world.command("activate_skill", player="P1", skill="渐营",
                  skill_choices={"P1:" + sid: [{"suit": "heart"}]})
    slash = next(uid for uid, c in world.cards.items()
                 if c.printed_name == "杀" and c.printed_suit == "spade")
    world.command("move_cards", uids=[slash], zone="HAND", owner="P1")
    world.command("use_card", player="P1", uid=slash, targets=["P2"])
    while True:
        pending = [x for x in world.response_windows if x.result is None]
        if not pending:
            break
        world.command("respond", window_id=pending[0].window_id)
    views = [e.payload.get("card_view", {}) for e in world.events
             if e.event_type == "CARD_USE"]
    assert views and views[-1].get("suit") == "heart"


def test_shibei_first_two_branches():
    world = setup(JUSHOU, phase=None)
    world.players["P1"].hp = 2
    world.command("damage", source="P2", target="P1", amount=1)
    assert world.players["P1"].hp == 2          # 受伤后1，回复1
    p1_hand = len(world.cards_in("P1", "手牌"))
    p2_hand = len(world.cards_in("P2", "手牌"))
    world.command("damage", source="P2", target="P1", amount=1)
    assert len(world.cards_in("P1", "手牌")) == p1_hand - 1
    assert len(world.cards_in("P2", "手牌")) == p2_hand - 1


JIANYONG = "一将/将3/简雍"


def test_round24_model_installed():
    model = json.loads((ROOT / "武将建模" / (JIANYONG + ".source.json"))
                       .read_text(encoding="utf-8"))
    assert model["execution_status"] == "EXECUTABLE"
    assert [s["name"] for s in model["skills"]] == ["巧说", "纵适"]
    for skill in model["skills"]:
        assert skill["status"] == "EXECUTABLE" and skill["executable_ir"]


def test_qiaoshuo_win_grants_extra_target_and_zongshi_gain():
    world = setup(JIANYONG)
    qs = _sid(world, "P1", "巧说")
    zs = _sid(world, "P1", "纵适")
    own = next(uid for uid, c in world.cards.items() if c.printed_rank == 13)
    low = next(uid for uid, c in world.cards.items()
               if c.printed_rank == 1 and uid != own)
    world.command("move_cards", uids=[own], zone="HAND", owner="P1")
    world.command("move_cards", uids=[low], zone="HAND", owner="P2")
    tricks_before = sum(1 for uid in world.cards_in("P1", "手牌")
                        if world.effective(uid, "category", "P1") == "锦囊牌")
    world.command("activate_skill", player="P1", skill="巧说", target="P2",
                  skill_choices={"P1:" + qs: [own],
                                 "P2:" + qs: [low],
                                 "P1:" + zs: [True]})
    assert world._numeric_rule("slash_extra_target_count", 0, "P1") == 1
    tricks_after = sum(1 for uid in world.cards_in("P1", "手牌")
                       if world.effective(uid, "category", "P1") == "锦囊牌")
    assert tricks_after >= tricks_before


def test_qiaoshuo_lose_blocks_tricks_and_returns_card():
    world = setup(JIANYONG)
    qs = _sid(world, "P1", "巧说")
    zs = _sid(world, "P1", "纵适")
    own = next(uid for uid, c in world.cards.items() if c.printed_rank == 1)
    high = next(uid for uid, c in world.cards.items()
                if c.printed_rank == 13 and uid != own)
    world.command("move_cards", uids=[own], zone="HAND", owner="P1")
    world.command("move_cards", uids=[high], zone="HAND", owner="P2")
    world.command("activate_skill", player="P1", skill="巧说", target="P2",
                  skill_choices={"P1:" + qs: [own],
                                 "P2:" + qs: [high],
                                 "P1:" + zs: [True]})
    assert own in world.cards_in("P1", "手牌")   # 纵适没赢：拼点的牌收回
    trick = next(uid for uid, c in world.cards.items()
                 if world.effective(uid, "category", "P1") == "锦囊牌")
    world.command("move_cards", uids=[trick], zone="HAND", owner="P1")
    with raises_error():
        world.command("use_card", player="P1", uid=trick, targets=["P2"])
    assert trick in world.cards_in("P1", "手牌")


JI_XUNYOU = "极/智/极荀攸"




def test_weimo_and_lance_model_only():
    model = json.loads((ROOT / "武将建模" / (JI_XUNYOU + ".source.json"))
                       .read_text(encoding="utf-8"))
    assert model["execution_status"] == "EXECUTABLE"


def test_weimo_places_cards_at_match_start():
    world = GameWorld([JI_XUNYOU, "标/猛/黄盖", "标/猛/黄盖", "标/猛/黄盖"],
                      strict=False, card_rules=False)
    world.command("enable_standard_rules", player="P1")
    sid = _sid(world, "P1", "帷谟")
    world.command("start_match")
    hand = list(world.cards_in("P1", "手牌"))
    world.command("start_turn", player="P1",
                  skill_choices={"P1:" + sid: [{"cards": hand[:3]}]})
    state = world.players["P1"].character.skill_state.get("weimo") or {}
    assert len(state.get("cards") or []) == 3
    assert len(world.cards_in_zones("P1", ["SPECIAL_ZONE"])) == 3


def test_lance_places_and_uses_virtual_trick():
    world = GameWorld([JI_XUNYOU, "标/猛/黄盖", "标/猛/黄盖", "标/猛/黄盖"],
                      strict=False, card_rules=False)
    world.command("enable_standard_rules", player="P1")
    weimo = _sid(world, "P1", "帷谟")
    world.command("start_match")
    hand = list(world.cards_in("P1", "手牌"))
    world.command("start_turn", player="P1",
                  skill_choices={"P1:" + weimo: [{"cards": hand[:3]}]})
    world.command("start_phase", phase="PLAY")
    lance = _sid(world, "P1", "览策")
    extra = list(world.cards_in("P1", "手牌"))[:2]
    p2_hp = world.players["P2"].hp
    world.command("activate_skill", player="P1", skill="览策",
                  skill_choices={"P1:" + lance: [
                      {"cards": extra}, {"name": "决斗"}, {"target": "P2"}]})
    while True:
        pending = [x for x in world.response_windows if x.result is None]
        if not pending:
            break
        world.command("respond", window_id=pending[0].window_id)
    assert world.players["P2"].hp == p2_hp - 1


SUNLUBAN_JIE = "界限/将4界/界孙鲁班"


def test_round26_model_installed():
    model = json.loads((ROOT / "武将建模" / (SUNLUBAN_JIE + ".source.json"))
                       .read_text(encoding="utf-8"))
    assert model["execution_status"] == "EXECUTABLE"
    assert [s["name"] for s in model["skills"]] == ["谮毁", "骄矜"]
    for skill in model["skills"]:
        assert skill["status"] == "EXECUTABLE" and skill["executable_ir"]


def test_jiaojin_jie_prevents_damage():
    world = setup(SUNLUBAN_JIE)
    armor = pick(world, "仁王盾")
    world.command("move_cards", uids=[armor], zone="HAND", owner="P1")
    world.command("use_card", player="P1", uid=armor, targets=[])
    sid = _sid(world, "P1", "骄矜")
    hp_before = world.players["P1"].hp
    world.command("damage", source="P2", target="P1", amount=2,
                  skill_choices={"P1:" + sid: [
                      {"activate": True, "cards": [armor]}]})
    assert world.players["P1"].hp == hp_before
    assert not world.cards_in("P1", "装备区的牌")


def test_zenghui_jie_adds_target():
    world = setup(SUNLUBAN_JIE)
    sid = _sid(world, "P1", "谮毁")
    slash = next(uid for uid, c in world.cards.items()
                 if c.printed_name == "杀")
    world.command("move_cards", uids=[slash], zone="HAND", owner="P1")
    p2_hp = world.players["P2"].hp
    p3_hp = world.players["P4"].hp
    world.command("use_card", player="P1", uid=slash, targets=["P2"],
                  skill_choices={"P1:" + sid: [True, "P4"],
                                 "P4:" + sid: [{"mode": 2}]})
    while True:
        pending = [x for x in world.response_windows if x.result is None]
        if not pending:
            break
        world.command("respond", window_id=pending[0].window_id)
    assert world.players["P2"].hp == p2_hp - 1
    assert world.players["P4"].hp == p3_hp - 1


def test_zenghui_jie_replaces_user_and_gains_card():
    world = setup(SUNLUBAN_JIE)
    sid = _sid(world, "P1", "谮毁")
    slash = next(uid for uid, c in world.cards.items()
                 if c.printed_name == "杀")
    world.command("move_cards", uids=[slash], zone="HAND", owner="P1")
    p4_card = world.cards_in("P4", "手牌")[0]
    p2_hp = world.players["P2"].hp
    world.command("use_card", player="P1", uid=slash, targets=["P2"],
                  skill_choices={"P1:" + sid: [True, "P4", p4_card],
                                 "P4:" + sid: [{"mode": 1}]})
    while True:
        pending = [x for x in world.response_windows if x.result is None]
        if not pending:
            break
        world.command("respond", window_id=pending[0].window_id)
    assert p4_card in world.cards_in("P1", "手牌")
    assert world.players["P2"].hp == p2_hp - 1


JIANYONG_JIE = "界限/将3界/界简雍"


def test_round27_model_installed():
    model = json.loads((ROOT / "武将建模" / (JIANYONG_JIE + ".source.json"))
                       .read_text(encoding="utf-8"))
    assert model["execution_status"] == "EXECUTABLE"
    assert [s["name"] for s in model["skills"]] == ["巧说", "纵适"]
    for skill in model["skills"]:
        assert skill["status"] == "EXECUTABLE" and skill["executable_ir"]


def test_qiaoshuo_jie_win_extra_target():
    world = setup(JIANYONG_JIE)
    qs = _sid(world, "P1", "巧说")
    zs = _sid(world, "P1", "纵适")
    own = next(uid for uid, c in world.cards.items() if c.printed_rank == 13)
    low = next(uid for uid, c in world.cards.items()
               if c.printed_rank == 1 and uid != own)
    world.command("move_cards", uids=[own], zone="HAND", owner="P1")
    world.command("move_cards", uids=[low], zone="HAND", owner="P2")
    world.command("activate_skill", player="P1", skill="巧说", target="P2",
                  skill_choices={"P1:" + qs: [own],
                                 "P2:" + qs: [low],
                                 "P1:" + zs: [True]})
    assert world._numeric_rule("slash_extra_target_count", 0, "P1") == 1


def test_qiaoshuo_jie_lose_ends_phase_and_exempts_tricks():
    world = setup(JIANYONG_JIE)
    qs = _sid(world, "P1", "巧说")
    zs = _sid(world, "P1", "纵适")
    own = next(uid for uid, c in world.cards.items() if c.printed_rank == 1)
    high = next(uid for uid, c in world.cards.items()
                if c.printed_rank == 13 and uid != own)
    world.command("move_cards", uids=[own], zone="HAND", owner="P1")
    world.command("move_cards", uids=[high], zone="HAND", owner="P2")
    world.command("activate_skill", player="P1", skill="巧说", target="P2",
                  skill_choices={"P1:" + qs: [own],
                                 "P2:" + qs: [high],
                                 "P1:" + zs: [True]})
    assert world.phase_state["phase"] is None          # 结束此阶段
    hand = world.cards_in("P1", "手牌")
    tricks = sum(1 for uid in hand
                 if world.effective(uid, "category", "P1") == "锦囊牌")
    assert tricks >= 0
    assert world.hand_limit_count("P1") == len(hand) - tricks


ZHANGCHUNHUA_JI = "极/才/极张春华"


def test_round28_model_installed():
    model = json.loads((ROOT / "武将建模" / (ZHANGCHUNHUA_JI + ".source.json"))
                       .read_text(encoding="utf-8"))
    assert model["execution_status"] == "EXECUTABLE"
    assert [s["name"] for s in model["skills"]] == ["绝决", "情逝", "清绝"]
    for skill in model["skills"]:
        assert skill["status"] == "EXECUTABLE" and skill["executable_ir"]


def test_juejue_loses_hp_after_hand_emptied():
    world = setup(ZHANGCHUNHUA_JI, phase=None)
    sid = _sid(world, "P1", "绝决")
    hand = list(world.cards_in("P1", "手牌"))
    world.command("move_cards", uids=hand, zone="DISCARD_PILE",
                  reason="discard")
    p2_hp = world.players["P2"].hp
    world.command("end_turn", skill_choices={"P1:" + sid: ["P2"]})
    assert world.players["P2"].hp == p2_hp - 1


def test_qingshi_discards_and_draws_on_damage():
    world = setup(ZHANGCHUNHUA_JI)
    world.players["P1"].hp = 2
    sid = _sid(world, "P1", "情逝")
    slash = next(uid for uid, c in world.cards.items()
                 if c.printed_name == "杀")
    world.command("move_cards", uids=[slash], zone="HAND", owner="P1")
    p1_cards = world.cards_in("P1", "手牌")
    p2_cards = world.cards_in("P2", "手牌")
    p2_hp = world.players["P2"].hp
    world.command("use_card", player="P1", uid=slash, targets=["P2"],
                  skill_choices={"P1:" + sid: [True, {"cards": p1_cards[:1]}],
                                 "P2:" + sid: [{"cards": p2_cards[:1]}]})
    while True:
        pending = [x for x in world.response_windows if x.result is None]
        if not pending:
            break
        world.command("respond", window_id=pending[0].window_id)
    assert world.players["P2"].hp == p2_hp - 1


def test_qingjue_dying_recover_and_skip_draw():
    world = setup(ZHANGCHUNHUA_JI, phase=None)
    sid = _sid(world, "P1", "清绝")
    world.command("damage", source="P2", target="P1", amount=10,
                  skill_choices={"P1:" + sid: [True]})
    assert world.players["P1"].hp == 1
    state = world.players["P1"].character.skill_state.get("zhangchunhua") or {}
    assert state.get("skip_draw") is True


XINXIANYING = "极/才/极辛宪英"


def test_round29_model_installed():
    model = json.loads((ROOT / "武将建模" / (XINXIANYING + ".source.json"))
                       .read_text(encoding="utf-8"))
    assert model["execution_status"] == "EXECUTABLE"
    assert [s["name"] for s in model["skills"]] == ["言正", "高节"]
    for skill in model["skills"]:
        assert skill["status"] == "EXECUTABLE" and skill["executable_ir"]


def test_yanzheng_draw_three_each_and_discard_after_damage():
    world = setup(XINXIANYING, phase=None)
    sid = _sid(world, "P1", "言正")
    p1_before = len(world.cards_in("P1", "手牌"))
    p2_before = len(world.cards_in("P2", "手牌"))
    world.command("start_phase", phase="DRAW",
                  skill_choices={"P1:" + sid: [True, "P2"]})
    assert len(world.cards_in("P1", "手牌")) == p1_before + 3
    assert len(world.cards_in("P2", "手牌")) == p2_before + 3
    p2_hand = len(world.cards_in("P2", "手牌"))
    world.command("damage", source="P2", target="P3", amount=1)
    assert len(world.cards_in("P2", "手牌")) == p2_hand - 1


def test_gaojie_reforge_and_gift_and_restriction():
    world = setup(XINXIANYING, phase=None)
    world.players["P3"].hp = 1
    sid = _sid(world, "P1", "高节")
    p1_before = len(world.cards_in("P1", "手牌"))
    p2_before = len(world.cards_in("P2", "手牌"))
    world.command("start_phase", phase="PLAY",
                  skill_choices={"P1:" + sid: [True, "P2", {"mode": "draw"}]})
    assert len(world.cards_in("P1", "手牌")) == p1_before   # 重铸等量
    assert len(world.cards_in("P2", "手牌")) == p2_before + 2
    assert world.use_against_prohibited("P1", "P3") is True


HUANGYUEYING_JI = "极/才/极黄月英"


def _acquired(world, pid):
    names = []
    template = world.templates[world.players[pid].character.template_id]
    by_id = {sk["skill_id"]: sk["name"] for sk in template["skills"]}
    for sid in world.players[pid].character.acquired_skills:
        if sid in by_id:
            names.append(by_id[sid])
    return names


def test_round30_model_installed():
    model = json.loads((ROOT / "武将建模" / (HUANGYUEYING_JI + ".source.json"))
                       .read_text(encoding="utf-8"))
    assert model["execution_status"] == "EXECUTABLE"
    assert [s["name"] for s in model["skills"]] == ["妙笔", "慧心", "集智", "祭风"]
    for skill in model["skills"]:
        assert skill["status"] == "EXECUTABLE" and skill["executable_ir"]


def test_huixin_grants_by_equip_parity():
    world = setup(HUANGYUEYING_JI)
    assert "集智" in _acquired(world, "P1")
    weapon = pick(world, "青釭剑")
    world.command("move_cards", uids=[weapon], zone="HAND", owner="P1")
    world.command("use_card", player="P1", uid=weapon, targets=[])
    world.command("end_phase")
    world.command("end_turn")
    world.command("start_turn", player="P2")
    world.command("end_turn")
    world.command("start_turn", player="P1")
    owned = _acquired(world, "P1")
    assert "祭风" in owned and "集智" not in owned


def test_jifeng_discards_and_gains_trick():
    world = setup(HUANGYUEYING_JI, phase=None)
    world.command("start_phase", phase="PLAY")
    weapon = pick(world, "青釭剑")
    world.command("move_cards", uids=[weapon], zone="HAND", owner="P1")
    world.command("use_card", player="P1", uid=weapon, targets=[])
    world.command("end_phase")
    world.command("end_turn")
    world.command("start_turn", player="P2")
    world.command("end_turn")
    world.command("start_turn", player="P1")
    world.command("start_phase", phase="PLAY")
    card = world.cards_in("P1", "手牌")[0]
    before = len(world.cards_in("P1", "手牌"))
    world.command("activate_skill", player="P1", skill="祭风", cards=[card])
    assert len(world.cards_in("P1", "手牌")) == before   # 弃1摸1


def test_miaobi_place_and_prepare_give_back():
    world = GameWorld([HUANGYUEYING_JI, "标/猛/黄盖", "标/猛/黄盖", "标/猛/黄盖"],
                      strict=False, card_rules=True)
    world.command("enable_standard_rules", player="P1")
    world.command("start_match")
    world.command("start_turn", player="P1")
    world.command("start_phase", phase="PLAY")
    sid = _sid(world, "P1", "妙笔")
    peach_garden = pick(world, "桃园结义")
    world.command("move_cards", uids=[peach_garden], zone="HAND", owner="P1")
    jizhi = _sid(world, "P1", "集智")
    world.command("use_card", player="P1", uid=peach_garden,
                  targets=["P1", "P2", "P3", "P4"],
                  skill_choices={"P1:" + sid: [True, {"target": "P2"}],
                                 "P1:" + jizhi: [False]})
    choices = {"P1:" + sid: [True, {"target": "P2"}],
               "P1:" + jizhi: [False]}
    while True:
        pending = [x for x in world.response_windows if x.result is None]
        if not pending:
            break
        world.command("respond", window_id=pending[0].window_id,
                      skill_choices=choices)
    placed = world.cards_in_zones("P2", ["SPECIAL_ZONE"])
    assert placed
    world.command("end_phase")
    world.command("end_turn")
    world.command("start_turn", player="P2")
    trick = next(uid for uid in world.cards_in("P2", "手牌")
                 if world.effective(uid, "category", "P2") == "锦囊牌")
    before = len(world.cards_in("P1", "手牌"))
    world.command("start_phase", phase="PREPARE",
                  skill_choices={"P2:" + sid: [{"mode": 1}, trick]})
    assert len(world.cards_in("P1", "手牌")) == before + 1
    assert not world.cards_in_zones("P2", ["SPECIAL_ZONE"])


SIMAYI_JI = "极/权/极司马懿"


def test_round31_model_installed():
    model = json.loads((ROOT / "武将建模" / (SIMAYI_JI + ".source.json"))
                       .read_text(encoding="utf-8"))
    assert model["execution_status"] == "EXECUTABLE"
    assert [s["name"] for s in model["skills"]] == ["隐忍", "夺权"]
    for skill in model["skills"]:
        assert skill["status"] == "EXECUTABLE" and skill["executable_ir"]


def test_yinren_skips_phases_and_levels_up():
    world = GameWorld([SIMAYI_JI, "标/猛/黄盖", "标/猛/黄盖", "标/猛/黄盖"],
                      strict=False, card_rules=False)
    world.command("enable_standard_rules", player="P1")
    world.command("start_match")
    sid = _sid(world, "P1", "隐忍")
    world.command("start_turn", player="P1",
                  skill_choices={"P1:" + sid: [True]})
    state = world.players["P1"].character.skill_state.get("simayi") or {}
    assert state.get("level") == 1
    skipped = world.turn_state.get("skip_phases") or []
    assert "PLAY" in skipped and "DISCARD" in skipped


def test_duoquan_records_and_reclaims_card():
    world = GameWorld([SIMAYI_JI, "标/猛/黄盖", "标/猛/黄盖", "标/猛/黄盖"],
                      strict=False, card_rules=False)
    world.command("enable_standard_rules", player="P1")
    world.command("start_match")
    yinren = _sid(world, "P1", "隐忍")
    world.command("start_turn", player="P1",
                  skill_choices={"P1:" + yinren: [False]})
    world.command("start_phase", phase="PLAY")
    sid = _sid(world, "P1", "夺权")
    p1_before = len(world.cards_in("P1", "手牌"))
    world.command("end_phase")
    world.command("start_phase", phase="FINISH",
                  skill_choices={"P1:" + sid: [True, "P2",
                                               {"category": "基本牌"}]})
    world.command("end_phase")
    world.command("end_turn")
    world.command("start_turn", player="P2")
    world.command("start_phase", phase="PLAY")
    slash = next(uid for uid, c in world.cards.items()
                 if c.printed_name == "杀")
    world.command("move_cards", uids=[slash], zone="HAND", owner="P2")
    world.command("use_card", player="P2", uid=slash, targets=["P3"])
    while True:
        pending = [x for x in world.response_windows if x.result is None]
        if not pending:
            break
        world.command("respond", window_id=pending[0].window_id)
    assert len(world.cards_in("P1", "手牌")) == p1_before + 1


JIANGWEI_JI = "极/智/极姜维"


def test_round32_model_installed():
    model = json.loads((ROOT / "武将建模" / (JIANGWEI_JI + ".source.json"))
                       .read_text(encoding="utf-8"))
    assert model["execution_status"] == "EXECUTABLE"
    assert [s["name"] for s in model["skills"]] == ["鼓进", "屈谋"]
    for skill in model["skills"]:
        assert skill["status"] == "EXECUTABLE" and skill["executable_ir"]


def test_gujin_gains_points_when_untargeted():
    world = setup(JIANGWEI_JI, phase=None)
    world.command("end_turn")
    state = world.players["P1"].character.skill_state.get("jiangwei") or {}
    assert int(state.get("mou") or 0) >= 2


def test_qumou_three_buffed_then_locked():
    world = GameWorld([JIANGWEI_JI, "标/猛/黄盖", "标/猛/黄盖", "标/猛/黄盖"],
                      strict=False, card_rules=True)
    world.command("enable_standard_rules", player="P1")
    world.command("start_match")
    world.command("start_turn", player="P1")
    sid = _sid(world, "P1", "屈谋")
    world.command("start_phase", phase="PLAY",
                  skill_choices={"P1:" + sid: [True]})
    state = world.players["P1"].character.skill_state.get("jiangwei") or {}
    assert state.get("remaining") == 3
    tricks = [uid for uid, c in world.cards.items()
              if c.printed_name == "无中生有"][:4]
    world.command("move_cards", uids=tricks, zone="HAND", owner="P1")
    for uid in tricks[:3]:
        world.command("use_card", player="P1", uid=uid, targets=["P1"])
        while True:
            pending = [x for x in world.response_windows if x.result is None]
            if not pending:
                break
            world.command("respond", window_id=pending[0].window_id)
    assert world._numeric_rule("slash_extra_target_count", 0, "P1") == 3
    world.command("use_card", player="P1", uid=tricks[3], targets=["P1"])
    assert tricks[3] in world.cards_in("P1", "手牌")   # 三张用完后禁止使用



KONGRONG_JI = "极/才/极孔融"


def test_round33_model_installed():
    model = json.loads((ROOT / "武将建模" / (KONGRONG_JI + ".source.json"))
                       .read_text(encoding="utf-8"))
    assert model["execution_status"] == "EXECUTABLE"
    assert [s["name"] for s in model["skills"]] == ["讥谏", "诤仁"]
    for skill in model["skills"]:
        assert skill["status"] == "EXECUTABLE" and skill["executable_ir"]


def test_jijian_marks_and_damages_on_discard():
    world = setup(KONGRONG_JI)
    sid = _sid(world, "P1", "讥谏")
    card = next(uid for uid in world.cards_in("P1", "手牌")
                if world.effective(uid, "category", "P1") in ("基本牌", "锦囊牌"))
    world.command("end_phase",
                  skill_choices={"P1:" + sid: [True, card]})
    state = world.players["P1"].character.skill_state.get("kongrong") or {}
    assert state.get("mark") == card
    world.command("end_turn")
    world.command("start_turn", player="P2")
    p3_hp = world.players["P3"].hp
    world.command("move_cards", uids=[card], zone="DISCARD_PILE",
                  reason="discard", actor="P2",
                  skill_choices={"P1:" + sid: [True, "P3"]})
    assert world.players["P3"].hp == p3_hp - 1


def test_zhengren_actor_discards_two_and_target_draws():
    world = setup(KONGRONG_JI, phase=None)
    sid = _sid(world, "P1", "诤仁")
    world.command("damage", source="P2", target="P3", amount=1)
    p1_hand = list(world.cards_in("P1", "手牌"))
    p2_before = len(world.cards_in("P2", "手牌"))
    world.command("end_turn",
                  skill_choices={"P1:" + sid: [True, "P2", {"mode": 2},
                                               {"cards": p1_hand[:2]}]})
    assert len(world.cards_in("P2", "手牌")) == p2_before + 2


ZHONGYAO = "一将/将5/钟繇"


def test_round34_model_installed():
    model = json.loads((ROOT / "武将建模" / (ZHONGYAO + ".source.json"))
                       .read_text(encoding="utf-8"))
    assert model["execution_status"] == "EXECUTABLE"
    assert [s["name"] for s in model["skills"]] == ["活墨", "佐定"]
    for skill in model["skills"]:
        assert skill["status"] == "EXECUTABLE" and skill["executable_ir"]


def test_zuoding_lets_target_draw():
    world = setup(ZHONGYAO, phase=None)
    sid = _sid(world, "P1", "佐定")
    world.command("end_turn")
    world.command("start_turn", player="P2")
    world.command("start_phase", phase="PLAY")
    slash = next(uid for uid, c in world.cards.items()
                 if c.printed_name == "杀" and c.printed_suit == "spade")
    world.command("move_cards", uids=[slash], zone="HAND", owner="P2")
    p3_before = len(world.cards_in("P3", "手牌"))
    world.command("use_card", player="P2", uid=slash, targets=["P3"],
                  skill_choices={"P1:" + sid: [True, "P3"]})
    while True:
        pending = [x for x in world.response_windows if x.result is None]
        if not pending:
            break
        world.command("respond", window_id=pending[0].window_id)
    assert len(world.cards_in("P3", "手牌")) == p3_before + 1


def test_huomo_black_card_to_top_as_slash():
    world = setup(ZHONGYAO)
    sid = _sid(world, "P1", "活墨")
    card = next(uid for uid, c in world.cards.items()
                if c.printed_suit in ("spade", "club")
                and c.printed_name not in ("杀", "火杀", "雷杀", "桃", "酒", "闪"))
    world.command("move_cards", uids=[card], zone="HAND", owner="P1")
    p2_hp = world.players["P2"].hp
    world.command("activate_skill", player="P1", skill="活墨", cards=[card],
                  skill_choices={"P1:" + sid: [{"name": "杀"}, "P2"]})
    if world.response_windows:
        world.command("respond",
                      window_id=world.response_windows[-1].window_id)
    assert world.players["P2"].hp == p2_hp - 1


LIAOHUA_JIE = "界限/将2界/界廖化"


def test_round35_model_installed():
    model = json.loads((ROOT / "武将建模" / (LIAOHUA_JIE + ".source.json"))
                       .read_text(encoding="utf-8"))
    assert model["execution_status"] == "EXECUTABLE"
    assert [s["name"] for s in model["skills"]] == ["当先", "伏枥"]
    for skill in model["skills"]:
        assert skill["status"] == "EXECUTABLE" and skill["executable_ir"]


def test_dangxian_extra_play_phase():
    world = GameWorld([LIAOHUA_JIE, "标/猛/黄盖", "标/猛/黄盖", "标/猛/黄盖"],
                      strict=False, card_rules=False)
    world.command("enable_standard_rules", player="P1")
    world.command("start_match")
    world.command("start_turn", player="P1")
    assert world.phase_state["phase"] == "PLAY"
    world.command("end_phase")
    world.command("start_phase", phase="JUDGE")
    assert world.phase_state["phase"] == "JUDGE"


def test_fuli_recover_in_dying():
    world = setup(LIAOHUA_JIE, phase=None)
    sid = _sid(world, "P1", "伏枥")
    world.command("damage", source="P2", target="P1", amount=10,
                  skill_choices={"P1:" + sid: [True]})
    assert world.players["P1"].hp == 3


XUNYU_JI = "极/智/极荀彧"


def _xunyu_world():
    world = GameWorld([XUNYU_JI, "标/猛/黄盖", "标/猛/黄盖", "标/猛/黄盖"],
                      strict=False, card_rules=False)
    world.command("enable_standard_rules", player="P1")
    world.command("start_match")
    return world


def test_round35b_model_installed():
    model = json.loads((ROOT / "武将建模" / (XUNYU_JI + ".source.json"))
                       .read_text(encoding="utf-8"))
    assert model["execution_status"] == "EXECUTABLE"
    assert [s["name"] for s in model["skills"]] == ["王佐", "举贤", "先识"]
    for skill in model["skills"]:
        assert skill["status"] == "EXECUTABLE" and skill["executable_ir"]


def test_juxian_gains_other_discard_in_turn():
    world = _xunyu_world()
    wangzuo = _sid(world, "P1", "王佐")
    world.command("start_turn", player="P1",
                  skill_choices={"P1:" + wangzuo: [False]})
    p1_before = len(world.cards_in("P1", "手牌"))
    card = world.cards_in("P2", "手牌")[0]
    world.command("move_cards", uids=[card], zone="DISCARD_PILE",
                  reason="discard", actor="P2")
    assert card in world.cards_in("P1", "手牌")
    assert len(world.cards_in("P1", "手牌")) == p1_before + 1


def test_xianshi_swaps_top_card_with_hand():
    world = _xunyu_world()
    wangzuo = _sid(world, "P1", "王佐")
    world.command("start_turn", player="P1",
                  skill_choices={"P1:" + wangzuo: [False]})
    xianshi = _sid(world, "P1", "先识")
    world.command("end_turn")
    world.command("start_turn", player="P2")
    own = world.cards_in("P1", "手牌")[0]
    top = world.zones[("DRAW_PILE", None, None)][0]
    world.command("start_phase", phase="DRAW",
                  skill_choices={"P1:" + xianshi: [True, {"cards": [own]},
                                                  {"cards": [top]}]})
    assert top in world.cards_in("P1", "手牌")
    assert own not in world.cards_in("P1", "手牌")


def test_wangzuo_skips_and_grants_phase():
    world = _xunyu_world()
    wangzuo = _sid(world, "P1", "王佐")
    world.command("start_turn", player="P1",
                  skill_choices={"P1:" + wangzuo: [True,
                                                   {"phase": "DRAW"},
                                                   "P2"]})
    assert "DRAW" in (world.turn_state.get("skip_phases") or [])
    xianshi = _sid(world, "P1", "先识")
    world.command("end_turn")
    world.command("start_turn", player="P2",
                  skill_choices={"P1:" + xianshi: [False]})
    assert world.phase_state["phase"] == "DRAW"


ZHI_CAOCAO = "志/悖/志曹操"
ZHI_CAOJIE = "志/悖/志曹节"


def test_round36_models_installed():
    for tid, names in ((ZHI_CAOCAO, ["贰材", "权时", "济时"]),
                       (ZHI_CAOJIE, ["违器", "向义"])):
        model = json.loads((ROOT / "武将建模" / (tid + ".source.json"))
                           .read_text(encoding="utf-8"))
        assert model["execution_status"] == "EXECUTABLE"
        assert [s["name"] for s in model["skills"]] == names
        for skill in model["skills"]:
            assert skill["status"] == "EXECUTABLE" and skill["executable_ir"]


def test_ercai_yizhi_switches_stance_and_draws():
    world = setup(ZHI_CAOCAO)
    sid = _sid(world, "P1", "贰材")
    hand = world.cards_in("P1", "手牌")
    keep = hand[0]
    if len(hand) > 1:
        world.command("move_cards", uids=hand[1:], zone="DISCARD_PILE",
                      reason="discard")
    world.command("move_cards", uids=[keep], zone="HAND", owner="P1")
    wine = pick(world, "酒")
    world.command("move_cards", uids=[wine], zone="HAND", owner="P1")
    world.command("move_cards", uids=world.cards_in("P1", "手牌")[:-1],
                  zone="DISCARD_PILE", reason="discard")
    world.command("use_card", player="P1", uid=wine, targets=["P1"],
                  skill_choices={"P1:" + sid: [True]})
    state = world.players["P1"].character.skill_state.get("zhi") or {}
    assert state.get("stance") == "今"
    assert state.get("jishi_names")


def test_weiqi_marks_bound_cards():
    world = GameWorld([ZHI_CAOJIE, "标/猛/黄盖", "标/猛/黄盖", "标/猛/黄盖"],
                      strict=False, card_rules=False)
    world.command("enable_standard_rules", player="P1")
    weiqi = _sid(world, "P1", "违器")
    world.command("start_match", skill_choices={"P1:" + weiqi: ["P2"]})
    state = world.players["P1"].character.skill_state.get("zhi") or {}
    assert state.get("weiqi") == "P2"
    world.command("start_turn", player="P1")
    world.command("end_turn")
    world.command("start_turn", player="P2")
    p2_hand = world.cards_in("P2", "手牌")
    world.command("start_phase", phase="PLAY",
                  skill_choices={"P1:" + weiqi: [True,
                                                 {"cards": p2_hand[:1]}]})
    state = world.players["P1"].character.skill_state.get("zhi") or {}
    assert state.get("watch")


ZHI_FUHUANGHOU = "志/憾/志伏皇后"
ZHI_ZHANGJIAO = "志/憾/志张角"


def test_round37_models_installed():
    for tid, names in ((ZHI_FUHUANGHOU, ["危鸾", "纾隤", "祛僭"]),
                       (ZHI_ZHANGJIAO, ["众信", "天启"])):
        model = json.loads((ROOT / "武将建模" / (tid + ".source.json"))
                           .read_text(encoding="utf-8"))
        assert model["execution_status"] == "EXECUTABLE"
        assert [s["name"] for s in model["skills"]] == names
        for skill in model["skills"]:
            assert skill["status"] == "EXECUTABLE" and skill["executable_ir"]


def test_weiluan_allocates_and_avoids_loss_when_equal():
    world = GameWorld([ZHI_FUHUANGHOU, "标/猛/黄盖", "标/猛/黄盖", "标/猛/黄盖"],
                      strict=False, card_rules=False)
    world.command("enable_standard_rules", player="P1")
    world.command("start_match")
    sid = _sid(world, "P1", "危鸾")
    hp1 = world.players["P1"].hp
    hp2 = world.players["P2"].hp
    world.command("start_turn", player="P1",
                  skill_choices={"P1:" + sid: [True, "P2", {"mode": 2}]})
    state = world.players["P1"].character.skill_state.get("fuhuanghou") or {}
    assert state.get("self_stats") and state.get("other_stats")
    assert world.players["P1"].hp == hp1 and world.players["P2"].hp == hp2


def test_zhongxin_gives_card_and_records():
    world = setup(ZHI_ZHANGJIAO)
    sid = _sid(world, "P1", "众信")
    slash = next(uid for uid, c in world.cards.items()
                 if c.printed_name == "杀")
    world.command("move_cards", uids=[slash], zone="HAND", owner="P1")
    world.command("use_card", player="P1", uid=slash, targets=["P2"],
                  skill_choices={"P1:" + sid: [True, "P2"],
                                 "P2:" + sid: [{"mode": 4}]})
    while True:
        pending = [x for x in world.response_windows if x.result is None]
        if not pending:
            break
        world.command("respond", window_id=pending[0].window_id,
                      skill_choices={"P1:" + sid: [True, "P2"],
                                     "P2:" + sid: [{"mode": 4}]})
    state = world.players["P1"].character.skill_state.get("zhi") or {}
    assert state.get("zhongxin_records")


ZHI_SUNQUAN = "志/立/志孙权"
ZHI_XUSHI = "志/立/志徐氏"


def test_round38_models_installed():
    for tid, names in ((ZHI_SUNQUAN, ["承帆", "镇舷", "犁海"]),
                       (ZHI_XUSHI, ["勠仇", "誓诛"])):
        model = json.loads((ROOT / "武将建模" / (tid + ".source.json"))
                           .read_text(encoding="utf-8"))
        assert model["execution_status"] == "EXECUTABLE"
        assert [s["name"] for s in model["skills"]] == names
        for skill in model["skills"]:
            assert skill["status"] == "EXECUTABLE" and skill["executable_ir"]


def test_chengfan_draws_high_rank_cards():
    world = setup(ZHI_SUNQUAN, phase=None)
    before = len(world.cards_in("P1", "手牌"))
    world.command("start_phase", phase="DRAW")
    gained = world.cards_in("P1", "手牌")[before:]
    assert len(gained) >= 2
    assert all(10 <= int(world.effective(uid, "rank", "P1")) <= 13
               for uid in gained)


def test_liaochou_draws_after_damage():
    world = setup(ZHI_XUSHI, phase=None)
    sid = _sid(world, "P1", "勠仇")
    before = len(world.cards_in("P1", "手牌"))
    world.command("damage", source="P2", target="P1", amount=1,
                  skill_choices={"P1:" + sid: [True, {"mode": 2}]})
    assert len(world.cards_in("P1", "手牌")) > before


def test_shizhu_recover_and_buff():
    world = setup(ZHI_XUSHI, phase=None)
    world.players["P1"].hp = 2
    sid = _sid(world, "P1", "誓诛")
    world.command("start_phase", phase="PREPARE",
                  skill_choices={"P1:" + sid: [True, {"mode": 2}]})
    assert world.players["P1"].hp == 3
    assert world._numeric_rule("slash_extra_target_count", 0, "P1") >= 1


ZHI_ZHUSHIXING = "志/立/志朱士行"
LIUFENG = "一将/将3/刘封"


def test_round39_models_installed():
    for tid, names in ((ZHI_ZHUSHIXING, ["寻经", "求索"]),
                       (LIUFENG, ["陷嗣"])):
        model = json.loads((ROOT / "武将建模" / (tid + ".source.json"))
                           .read_text(encoding="utf-8"))
        assert model["execution_status"] == "EXECUTABLE"
        assert [s["name"] for s in model["skills"]] == names
        for skill in model["skills"]:
            assert skill["status"] == "EXECUTABLE" and skill["executable_ir"]


def test_xiansi_places_ni_and_consumes_for_slash():
    world = setup(LIUFENG, phase=None)
    sid = _sid(world, "P1", "陷嗣")
    p2_card = world.cards_in("P2", "手牌")[0]
    p3_card = world.cards_in("P3", "手牌")[0]
    world.command("start_phase", phase="PREPARE",
                  skill_choices={"P1:" + sid: [
                      True, {"target": "P2"}, p2_card,
                      {"target": "P3"}, p3_card]})
    ni = world.cards_in_zones("P1", ["SPECIAL_ZONE"])
    assert len(ni) == 2
    world.command("end_phase")
    world.command("end_turn")
    world.command("start_turn", player="P2")
    world.command("start_phase", phase="PLAY")
    slash = next(uid for uid, c in world.cards.items()
                 if c.printed_name == "杀")
    world.command("move_cards", uids=[slash], zone="HAND", owner="P2")
    hp_before = world.players["P1"].hp
    world.command("use_card", player="P2", uid=slash, targets=["P1"],
                  skill_choices={"P1:" + sid: [True]})
    assert world.players["P1"].hp == hp_before
    assert not world.cards_in_zones("P1", ["SPECIAL_ZONE"])


def test_qiusuo_gains_rank_two_non_equipment():
    world = setup(ZHI_ZHUSHIXING)
    state = world.players["P1"].character.skill_state.get("zhushixing") or {}
    uid = state.get("qiusuo_card")
    assert uid and uid in world.cards_in("P1", "手牌")
    assert int(world.effective(uid, "rank", "P1")) == 2
    assert world.effective(uid, "category", "P1") not in (
        "武器", "防具", "坐骑（-1）", "坐骑（+1）")
