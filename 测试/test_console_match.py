from 屏幕桥接.console_match import MatchTimeline


def test_public_cards_count_once_across_frames_and_ignore_hand():
    tracker = MatchTimeline()
    card = {'name':'杀','suit':'club','rank':9,'center':[100,200]}
    frame = {'observed_at':'2026-11-26T10:00:00+08:00','public_cards':[card],
             'hand':[card]}
    assert tracker.observe(frame, 1)['counts'] == []
    result = tracker.observe(frame, 1.1)
    assert result['counts'] == [{'name':'杀','suit':'club','total':1}]
    assert tracker.observe(frame, 1.2) == result
    tracker.observe(dict(frame, public_cards=[]), 1.3)
    assert tracker.observe(frame, 1.4) == result
    tracker.reset()
    assert tracker.observe(dict(frame, public_cards=[]), 2)['counts'] == []


def test_seat_status_ignores_one_frame_dropout_and_accepts_stable_change():
    from 屏幕桥接.console_match import SeatStatusDisplay
    display=SeatStatusDisplay()
    old=[{'name':'藤甲'}]
    new=[{'name':'仁王盾'}]
    assert display.update('P1','equipment',old,0)==(old,False)
    assert display.update('P1','equipment',None,.1)==(old,False)
    assert display.update('P1','equipment',new,.2)==(old,False)
    assert display.update('P1','equipment',new,.3)==(new,False)
    assert display.update('P1','equipment',None,1.4)==(new,False)
    assert display.update('P1','equipment',None,4.5)==(None,False)
    assert display.update('P1','general','孙权',0)==('孙权',False)
    assert display.update('P1','general',None,.4)==('孙权',False)
    assert display.update('P1','general',None,3.2)==('孙权',True)
    display.clear()
    assert display.update('P1','general',None,1.4)==(None,False)
