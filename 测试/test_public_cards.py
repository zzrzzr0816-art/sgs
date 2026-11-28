from pathlib import Path

import cv2
import numpy as np

from 屏幕桥接.public_cards import PublicCardReader
from 屏幕桥接.worker import PROFILE, ScreenWorker


def test_judgment_card_is_recognized_outside_own_hand(tmp_path):
    root = Path(__file__).resolve().parents[1]
    fixture = (root / '对局记录/人机稳定性_20261121_004714/frames/frame-000300.png')
    worker = ScreenWorker(tmp_path)
    worker.analyze(fixture)
    frame = worker.last_frame
    assert any(c['name'] == '杀' and c['rank'] == 9 and c['suit'] == 'club'
               and abs(c['bbox'][0] - 146) <= 5 for c in frame['public_cards'])
    assert frame['hand'] == []


def test_empty_frame_has_no_public_cards():
    image = np.full((788,431,3), 80, np.uint8)
    assert PublicCardReader().read(image, cv2.cvtColor(image, cv2.COLOR_BGR2GRAY),
                                   [], PROFILE) == []


def test_duplicate_face_candidates_do_not_enter_public_output():
    from 屏幕桥接.public_cards import _unique_faces

    def face(x, y, name, score):
        return {'left': x, 'top': y, 'name': name, 'rank_error': .09,
                'suit_error': .05, 'name_error': .09, '_corner_score': score}

    original = face(148, 296, '杀', 80)
    adjacent_copy = face(174, 296, '杀', 79)
    duplicate = face(152, 326, '闪', 68)
    another_duplicate = face(148, 350, '雷杀', 66)
    assert [(c['left'], c['name']) for c in _unique_faces(
        [duplicate, original, adjacent_copy, another_duplicate])] == [(148, '杀'), (174, '杀')]


def test_played_cards_and_single_hand_are_read_from_the_same_live_frame(tmp_path):
    fixture = (Path(__file__).resolve().parents[1] /
               '对局记录/实机识屏_20261126_135943/frames/frame-003180.png')
    worker = ScreenWorker(tmp_path)
    worker.analyze(fixture)
    frame = worker.last_frame
    assert [(c['name'], c['suit'], c['rank']) for c in frame['hand']] == [('杀','heart',10)]
    assert {(c['name'], c['suit'], c['rank']) for c in frame['public_cards']} == {
        ('杀','spade',10), ('闪','diamond',11),
    }


def test_spectating_does_not_turn_portrait_into_hand_cards(tmp_path):
    fixture = (Path(__file__).resolve().parents[1] /
               '对局记录/实机识屏_20261126_135943/frames/frame-003840.png')
    worker = ScreenWorker(tmp_path)
    worker.analyze(fixture)
    assert worker.last_frame['stage'] == 'DEAD_SPECTATING'
    assert worker.last_frame['hand'] == []


def test_covered_identity_column_keeps_box_without_reading_neighbor(monkeypatch):
    from 屏幕桥接 import cards
    from 屏幕桥接.worker import PROFILE

    image = np.zeros((788,431,3),dtype=np.uint8)
    first = {'left':11,'top':664,'center':[21,729]}
    second = {'left':32,'top':664,'center':[42,729]}
    monkeypatch.setattr(cards,'_HAND_CACHE',{})
    monkeypatch.setattr(cards,'detect_hand',lambda gray:[first,second])
    monkeypatch.setattr(cards,'suit_bank',lambda profile:{})
    monkeypatch.setattr(cards,'read_face',lambda gray,box,bank:
                        {**box,'name':'闪','rank':11,'suit':'diamond','status':'RECOGNIZED'})
    hand=cards.read_hand(image,PROFILE)
    assert [card['left'] for card in hand]==[11,32]
    assert hand[0]['identity_status']=='OCCLUDED'
    assert hand[0]['name'] is None
    assert hand[1]['name']=='闪'


def test_spaced_live_hands_and_plays_preserve_all_visible_cards(tmp_path):
    root=Path(__file__).resolve().parents[1]/'对局记录'
    worker=ScreenWorker(tmp_path)
    fixtures=(
        ('实机识屏_20261126_142129',7260,[('杀','club',3)],[]),
        ('实机识屏_20261126_142129',6660,[('杀','heart',11),('铁索连环','club',11)],[]),
        ('实机识屏_20261126_142129',7560,[('杀','club',3)],
         [('杀','club',10)]),
        ('人机稳定性_20261121_005139',1,
         [('五谷丰登','heart',4),('绝影','spade',5),('桃','heart',9)],[('杀','heart',10)]),
    )
    for session, number, hand, public in fixtures:
        worker.analyze(root/session/'frames'/f'frame-{number:06}.png')
        frame=worker.last_frame
        assert [(c['name'],c['suit'],c['rank']) for c in frame['hand']]==hand
        assert [(c['name'],c['suit'],c['rank']) for c in frame['public_cards']]==public


def test_glowing_selected_cards_keep_separate_top_and_identity(tmp_path):
    root=Path(__file__).resolve().parents[1]/'对局记录'
    worker=ScreenWorker(tmp_path)
    cases=(
        (root/'识屏回归样本/选中手牌/frame-003720.png',2,('八卦阵','club',2)),
        (root/'识屏回归样本/选中手牌/frame-004740.png',3,('诸葛连弩','diamond',1)),
        (root/'识屏回归样本/选中手牌/frame-016800.png',5,('过河拆桥','heart',12)),
        (root/'识屏回归样本/选中手牌/frame-017100.png',5,('桃','diamond',2)),
        (root/'实机识屏_20261126_142129/frames/frame-006660.png',2,('铁索连环','club',11)),
    )
    for path, count, expected_selected in cases:
        worker.analyze(path)
        cards=worker.last_frame['hand']
        assert len(cards)==count
        assert [(c['name'],c['suit'],c['rank']) for c in cards if c['selected']]==[expected_selected]


def test_equipped_preview_is_preserved_separately_from_playable_hand(tmp_path):
    root=Path(__file__).resolve().parents[1]/'对局记录'
    session=root/'实机识屏_20261126_142129/frames'
    worker=ScreenWorker(tmp_path)
    worker.analyze(session/'frame-007260.png')
    assert worker.last_frame['own_hand_count_badge']==1
    assert len(worker.last_frame['hand'])==1
    worker.analyze(session/'frame-007560.png')
    assert worker.last_frame['own_hand_count_badge']==1
    assert len(worker.last_frame['hand'])==1
    assert worker.last_frame['hand_complete']
    assert [c['name'] for c in worker.last_frame['equipped_previews']]==['绝影']


def test_overlay_jitter_does_not_mask_real_movement_or_card_removal():
    from 屏幕桥接.live_app import _steady_hand_overlay

    old=[{'left':11,'top':664,'selected':False}]
    jitter=[{'left':12,'top':661,'selected':True}]
    assert _steady_hand_overlay(jitter,old)==[{'left':11,'top':664,'selected':True}]
    raised=[{'left':12,'top':651,'selected':True}]
    assert _steady_hand_overlay(raised,old)==raised
    assert _steady_hand_overlay([],old)==[]
