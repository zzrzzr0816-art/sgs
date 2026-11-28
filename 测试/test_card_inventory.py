from 屏幕桥接.card_inventory import build


def entry(name, suit, rank, zone, state='CONFIRMED'):
    return {'uid': f'{name}:{suit}{rank}', 'name': name, 'suit': suit,
            'rank': rank, 'zone': zone, 'state': state}


class Flow:
    def __init__(self, entries):
        self.entries = entries


def test_inventory_groups_zones_and_applies_skill_moves():
    flow = Flow([entry('南蛮入侵', 'club', 7, 'DISCARD'),
                 entry('南蛮入侵', 'club', 8, 'DRAW', 'DECK'),
                 entry('杀', 'spade', 1, 'HAND'),
                 entry('桃', 'heart', 2, 'DISCARD')])
    frame = {'situation': {'skill_moves': [
                 {'card': '南蛮入侵', 'suit': 'club', 'rank': 7,
                  'to': 'TOP', 'skill': '巨象'}]},
             'board': {'TOP': {'general_name': '祝融'}}}
    inventory = build(flow, frame)
    rows = {row['name']: row for row in inventory['rows']}
    assert rows['南蛮入侵']['total'] == 2
    assert rows['南蛮入侵']['skill'] == 1
    assert rows['南蛮入侵']['discard'] == 0
    assert rows['南蛮入侵']['unseen'] == 1
    assert rows['南蛮入侵']['skill_note'] == '巨象→3号位·祝融'
    assert rows['杀']['known'] == 1
    assert rows['桃']['discard'] == 1
    assert inventory['total'] == 4


def test_inventory_without_flow_returns_none():
    assert build(None, {}) is None
