from pathlib import Path

from 屏幕桥接.greedy_bridge import build_game_view
from 屏幕桥接.worker import ScreenWorker


def test_visible_portrait_names_reach_seat_state_with_exact_versions(tmp_path):
    fixture=Path(__file__).resolve().parents[1]/'对局记录/识屏回归样本/选中手牌/frame-017100.png'
    worker=ScreenWorker(tmp_path)
    worker.analyze(fixture)
    frame=worker.last_frame
    players={p['seat_role']:p for p in build_game_view(frame)['players']}
    assert {role:p['general_name'] for role,p in players.items()}=={
        'TOP':'黄月英','LEFT':'孙权','RIGHT':'周瑜','SELF':'界张辽',
    }
    assert players['SELF']['general_id']=='界限/标界/界张辽'
    state=frame['state_sync']['observable_state']['players']
    assert state['P3']['general_id']==players['SELF']['general_id']


def test_portraits_expose_life_slots_and_counts(tmp_path):
    fixture=Path(__file__).resolve().parents[1]/'对局记录/识屏回归样本/选中手牌/frame-003720.png'
    worker=ScreenWorker(tmp_path)
    worker.analyze(fixture)
    board=worker.last_frame['board']
    assert [(board[role]['hp'],board[role]['max_hp'],board[role]['hand_count'])
            for role in ('TOP','LEFT','RIGHT','SELF')]==[(0,3,0),(4,4,4),(3,3,4),(3,3,2)]
    armor=next(card for card in board['SELF']['equipment'] if card['name']=='藤甲')
    assert (armor['slot'],armor['suit'],armor['rank'],armor['suit_source'])==(
        'armor','club',2,'SCREEN_SYMBOL',
    )
    assert board['SELF'].get('armor') is None


def test_only_explicit_status_labels_set_armor_marks_and_judgments():
    from 屏幕桥接.portrait_status import parse_status_text

    assert parse_status_text('护甲：2\n判定：兵粮寸断\n标记：忍×3\n藤甲')=={
        'armor':2,'judge_zone':[{'name':'兵粮寸断'}],'marks':{'忍':3},
        'equipment':[{'name':'藤甲','slot':'armor'}],
    }
    assert parse_status_text('3\n乐不思蜀')=={'judge_zone':[{'name':'乐不思蜀'}]}


def test_current_match_portraits_and_equipment_rows_reach_right_panel(tmp_path):
    fixture=Path(__file__).resolve().parents[1]/'对局记录/识屏回归样本/武将与装备/frame-007620.png'
    worker=ScreenWorker(tmp_path)
    worker.analyze(fixture)
    view=build_game_view(worker.last_frame)
    players={p['seat_role']:p for p in view['players']}
    assert [players[role]['general_name'] for role in ('TOP','LEFT','RIGHT','SELF')]==[
        '魏延','孙权','陆逊','张飞',
    ]
    assert {(card['name'],card['suit'],card['rank']) for card in players['TOP']['equipment']}=={
        ('雌雄双股剑','spade',2),('仁王盾','club',2),('绝影','spade',5),
    }


def test_live_death_and_equipment_are_independent_per_seat(tmp_path):
    worker=ScreenWorker(tmp_path)
    fixture=Path(__file__).resolve().parents[1]/'对局记录/识屏回归样本/武将与装备'
    worker.analyze(fixture/'frame-010680.png')
    first=worker.last_frame
    assert (first['hand'][0]['name'],first['hand'][0]['suit'],first['hand'][0]['rank'])==(
        '借刀杀人','club',13,
    )
    assert first['board']['LEFT'].get('alive') is not False
    worker.analyze(fixture/'frame-011760.png')
    frame=worker.last_frame
    seats={p['seat_role']:p for p in build_game_view(frame)['players']}
    assert [seats[role]['general_name'] for role in ('TOP','LEFT','RIGHT','SELF')]==[
        '周瑜','吕布','甄姬','黄盖',
    ]
    assert [role for role,player in seats.items() if player['alive'] is False]==['LEFT']
    assert [(c['name'],c['suit'],c['rank']) for c in seats['SELF']['equipment']]==[
        ('诸葛连弩','diamond',1),
    ]
    assert [(c['name'],c['suit'],c['rank']) for c in seats['RIGHT']['equipment']]==[
        ('八卦阵','club',2),
    ]


def test_equipment_rows_and_visible_judgment_panel_do_not_mix(tmp_path):
    fixture=Path(__file__).resolve().parents[1]/'对局记录/识屏回归样本/武将与装备'
    worker=ScreenWorker(tmp_path)
    worker.analyze(fixture/'frame-006540.png')
    frame=worker.last_frame
    assert {(c['name'],c['suit'],c['rank']) for c in frame['board']['RIGHT']['equipment']}=={
        ('八卦阵','spade',2),('寒冰剑','spade',2),
    }
    assert frame.get('judgment_panel') is None
    for number,title,kind,result in (
        (6600,'八卦阵','TRIGGERED_JUDGMENT',('闪','heart',11)),
        (2880,'乐不思蜀','DELAYED_CARD',('桃','heart',4)),
    ):
        worker.analyze(fixture/f'frame-{number:06}.png')
        current=worker.last_frame
        panel=current['judgment_panel']
        assert (panel['title'],panel['source_kind'])==(title,kind)
        assert tuple(panel['result_card'][k] for k in ('name','suit','rank'))==result
        assert all(not p.get('judge_zone') for p in current['board'].values())


def test_virtual_equipment_and_conversion_labels_keep_separate_evidence(tmp_path):
    from 屏幕桥接.portrait_status import read_conversion_prompt

    root=Path(__file__).resolve().parents[1]/'对局记录/识屏回归样本'
    worker=ScreenWorker(tmp_path)
    worker.analyze(root/'武将与装备/frame-002880.png')
    top=worker.last_frame['board']['TOP']
    assert [row['name'] for row in top['virtual_equipment']]==['青釭剑']
    assert 'suit' not in top['virtual_equipment'][0]
    assert all(row['name']!='青釭剑' for row in top.get('equipment',[]))
    worker.analyze(root/'选中手牌/frame-003720.png')
    assert worker.last_frame['board']['SELF']['skill_labels']==[{'skill':'看破','card':'无懈可击'}]
    assert worker.last_frame.get('conversion_observation') is None
    assert read_conversion_prompt('是否将一张【闪】当作【杀】使用')=={
        'material_name':'闪','result_name':'杀','source':'SCREEN_PROMPT',
    }


def test_live_turn_context_is_synced_with_world_ids(tmp_path):
    fixture=Path(__file__).resolve().parents[1]/'对局记录/识屏回归样本/武将与装备'
    worker=ScreenWorker(tmp_path)
    for number,turn,phase,round_number,responder in (
        (6540,'P2','PLAY',8,None),
        (2880,'P4','JUDGE',1,None),
        (11760,None,None,1,'P3'),
        (7620,'P3','DISCARD',3,None),
    ):
        worker.analyze(fixture/f'frame-{number:06}.png')
        state=build_game_view(worker.last_frame)['timing']
        assert tuple(state[key] for key in ('current_turn_player','current_phase','round','response_actor'))==(
            turn,phase,round_number,responder,
        )
    worker.analyze(Path(__file__).resolve().parents[1]/
                   '对局记录/实机识屏_20261126_142129/frames/frame-006660.png')
    assert build_game_view(worker.last_frame)['timing']['current_window']=='PHASE_ACTIVE_WINDOW'


def test_virtual_badge_is_kept_out_of_physical_equipment():
    from 屏幕桥接.portrait_status import _parse_virtual_rows

    row={'name':'青龙偃月刀','slot':'weapon','source':'SCREEN_VIRTUAL_LABEL'}
    assert _parse_virtual_rows(['拟 青 龙 刀 3'])==[row]
    assert _parse_virtual_rows(['虚 拟 青 龙 刀'])==[row]
    assert _parse_virtual_rows(['青 龙 刀 3'])==[]
    assert _parse_virtual_rows(['模 拟 战 法'])==[]


def test_status_sprites_yield_mount_judge_and_mark_rows(monkeypatch):
    """Fixed status sprites are matched as sprites, not guessed from tiny text."""
    import cv2
    import numpy as np
    from 屏幕桥接 import portrait_status as status

    image=np.full((788,431,3),45,np.uint8)

    def paste(prefix,name,role,dx,dy):
        sprite=status._load_templates(prefix)[name]
        x,y,_,_=status.STATUS_TEXT[role]
        region=image[y+dy:y+dy+sprite.shape[0],x+dx:x+dx+sprite.shape[1]]
        region[:]=cv2.cvtColor(sprite,cv2.COLOR_GRAY2BGR)

    paste('mount_badge_','大宛','SELF',39,59)
    paste('judge_badge_','乐不思蜀','RIGHT',-4,51)
    paste('mark_label_','暴怒','SELF',12,6)

    mount=status._mount_rows(image,'SELF')
    assert [row['name'] for row in mount]==['大宛']
    assert mount[0]['slot']=='offensive_mount'
    assert [row['name'] for row in status._judge_badges(image,'RIGHT')]==['乐不思蜀']

    monkeypatch.setattr(status,'_winsdk_regions',
                        lambda jobs:{'mark_count':{'text':'： 4'}})
    assert status._mark_rows(image,'SELF')=={'暴怒':4}

    blank=np.full((788,431,3),45,np.uint8)
    assert status._mount_rows(blank,'SELF')==[]
    assert status._judge_badges(blank,'LEFT')==[]
    assert status._mark_rows(blank,'TOP')=={}


def test_equipment_row_is_found_at_any_seat_offset():
    """The status row is drawn at the card's own left edge, not a fixed x."""
    import cv2
    import numpy as np
    from 屏幕桥接 import portrait_status as status

    image=np.full((788,431,3),45,np.uint8)
    template=status._equipment_rows()['诸葛连弩|club|1']
    x,y,_,_=status.STATUS_TEXT['SELF']
    # ROI starts 12 px before STATUS_TEXT, so this places the row at (18,25).
    top=y-12+25
    left=x-12+18
    region=image[top:top+template.shape[0],left:left+template.shape[1]]
    region[:]=template[:,:,None]

    rows=status._visible_equipment_rows(image,'SELF')
    assert [(row['name'],row['slot'],row.get('suit'),row.get('rank')) for row in rows]==[
        ('诸葛连弩','weapon','club',1),
    ]


def test_unknown_magenta_diamond_is_reported_without_a_name():
    import cv2
    import numpy as np
    from 屏幕桥接 import portrait_status as status

    image=np.full((788,431,3),45,np.uint8)
    cx,cy=80,458
    diamond=np.array([[cx,cy-12],[cx+12,cy],[cx,cy+12],[cx-12,cy]],np.int32)
    cv2.fillConvexPoly(image,diamond,(150,40,170))
    rows=status._judge_badges(image,'LEFT')
    assert rows and all(row.get('name') is None and row.get('unknown') for row in rows)


def test_acting_seat_is_found_by_its_green_portrait_border():
    import cv2
    import numpy as np
    from 屏幕桥接.turn_context import _active_border, CARD_BOXES

    image=np.full((788,431,3),45,np.uint8)
    x1,y1,x2,y2=CARD_BOXES['RIGHT']
    cv2.rectangle(image,(x1,y1),(x2,y2),(40,220,40),3)
    hsv=cv2.cvtColor(image,cv2.COLOR_BGR2HSV)
    assert _active_border(hsv)=='RIGHT'
    blank=cv2.cvtColor(np.full((788,431,3),45,np.uint8),cv2.COLOR_BGR2HSV)
    assert _active_border(blank) is None


def test_five_card_fan_reads_every_face():
    from pathlib import Path
    from 屏幕桥接.cards import read_hand
    import cv2
    import numpy as np

    fixture=Path(__file__).resolve().parents[1]/'对局记录/识屏回归样本/武将与装备/frame-007620.png'
    image=cv2.imdecode(np.frombuffer(fixture.read_bytes(),np.uint8),cv2.IMREAD_COLOR)
    profile=Path(__file__).resolve().parents[1]/'屏幕桥接/profiles/wechat_431/profile.json'
    cards=read_hand(image,profile)
    assert [card.get('name') for card in cards]==[
        '雷杀','雷杀','顺手牵羊','乐不思蜀','铁索连环',
    ]
    assert all(card['status']=='RECOGNIZED' for card in cards)


def test_mount_slots_follow_the_fixed_left_right_order():
    """防御马固定在左，进攻马固定在右；命名与位置冲突时以位置为准。"""
    from 屏幕桥接.portrait_status import _apply_mount_order

    side_by_side=[{'name':'绝影','slot':'offensive_mount','at':[10,10]},
                  {'name':'大宛','slot':'defensive_mount','at':[60,10]}]
    _apply_mount_order(side_by_side)
    assert {row['name']:row['slot'] for row in side_by_side}=={
        '绝影':'defensive_mount','大宛':'offensive_mount',
    }
    stacked=[{'name':'赤兔','slot':'defensive_mount','at':[12,40]},
             {'name':'的卢','slot':'offensive_mount','at':[12,10]}]
    _apply_mount_order(stacked)
    assert {row['name']:row['slot'] for row in stacked}=={
        '的卢':'defensive_mount','赤兔':'offensive_mount',
    }


def test_blank_status_area_does_not_erase_known_equipment():
    """过拆/火攻遮挡状态区时不能把已有装备清空。"""
    from pathlib import Path
    import cv2
    import numpy as np
    from 屏幕桥接.portrait_status import PortraitStatusReader

    fixture=Path(__file__).resolve().parents[1]/'对局记录/识屏回归样本/选中手牌/frame-003720.png'
    image=cv2.imdecode(np.frombuffer(fixture.read_bytes(),np.uint8),cv2.IMREAD_COLOR)
    reader=PortraitStatusReader()
    first=reader.read(image,['SELF'])['SELF']
    assert first.get('equipment')
    blank=np.zeros((788,431,3),np.uint8)
    second=reader.read(blank,['SELF'])['SELF']
    assert 'equipment' not in second


REAL_MATCH = (Path(__file__).resolve().parents[1] /
              '对局记录/实机识屏_20261127_181045/frames')
REAL_NAMES = {'TOP': '陆逊', 'LEFT': '关羽', 'RIGHT': '黄月英', 'SELF': '神吕布'}


def _real_frame(name):
    import cv2
    import numpy as np
    path = REAL_MATCH / name
    if not path.exists():
        import pytest
        pytest.skip('真实帧样本缺失: %s' % path)
    return cv2.imdecode(np.frombuffer(path.read_bytes(), np.uint8), cv2.IMREAD_COLOR)


def test_portrait_reader_adapts_position_and_reads_all_four_seats():
    """固定原点只作搜索中心：真实帧里四家名牌都能读到（含不在模板库的关羽）。"""
    from 屏幕桥接.portrait_names import PortraitReader

    image = _real_frame('frame-000600.png')
    observations = PortraitReader().read(image, ['TOP', 'LEFT', 'RIGHT', 'SELF'])
    names = {role: (observations.get(role) or {}).get('general_name')
             for role in REAL_NAMES}
    assert names == REAL_NAMES
    for role, row in observations.items():
        assert row['general_id'].split('/')[-1] == row['general_name']
        assert row['general_source'] in ('NAME_TEMPLATE_SLIDING', 'NAME_OCR_VOTED')


def test_portrait_reader_does_not_guess_when_the_portrait_is_covered():
    """头像被牌挡住时宁可不报，也不能把别的武将名当成结果。"""
    from 屏幕桥接.portrait_names import PortraitReader

    image = _real_frame('frame-001260.png')
    observations = PortraitReader().read(image, ['TOP', 'LEFT', 'RIGHT', 'SELF'])
    for role, row in observations.items():
        assert row['general_name'] == REAL_NAMES[role]
    assert (observations.get('LEFT') or {}).get('general_name') is None


def test_portrait_reader_ignores_a_longer_name_suffix():
    """神吕布不能因为模板命中“吕布”两字就被读成吕布。"""
    from 屏幕桥接.portrait_names import PortraitReader

    image = _real_frame('frame-000600.png')
    observations = PortraitReader().read(image, ['SELF'])
    assert (observations.get('SELF') or {}).get('general_name') == '神吕布'


def test_blank_frame_returns_no_portrait_names():
    import numpy as np
    from 屏幕桥接.portrait_names import PortraitReader

    blank = np.zeros((788, 431, 3), np.uint8)
    assert PortraitReader().read(blank, ['TOP', 'LEFT', 'RIGHT', 'SELF']) == {}

