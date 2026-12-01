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
