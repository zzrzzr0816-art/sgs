import json

from 决策引擎.offline_play_cases import base, give
from 屏幕桥接.world_adapter import LiveRuleWorld


def test_full_world_replay_proposes_only_canonical_action_after_visual_alignment(tmp_path):
    world=base()
    give(world,'无中生有')
    seat_map={'P1':'P3','P2':'P4','P3':'P1','P4':'P2'}
    path=tmp_path/'world.json'
    path.write_text(json.dumps({
        'schema':'sgs-world-replay/1.0','templates':world.initial_templates,
        'seed':world.seed,'commands':world.commands,'digest':world.digest(),'seat_map':seat_map,
    },ensure_ascii=False),encoding='utf8')
    link=LiveRuleWorld(path)
    own=world.observe('P1')['players']['P1']
    frame={'hand_complete':True,'own_seat':1,'hand':own['hand'],
           'state_sync':{'observable_state':{'current_turn_player':'P3','current_phase':'PLAY',
                                            'players':{'P3':{'general_id':own['template_id'],'hp':own['hp']}}}}}
    decision=link.decide(frame)
    assert decision['status']=='WORLD_ACTION'
    assert decision['canonical_action'] in world.legal_actions('P1')
    assert 'point' not in decision
    assert link.decide(dict(frame,hand=[]))['status']=='SCREEN_MISMATCH'
    assert LiveRuleWorld().decide(frame)['status']=='UNBOUND'


def test_live_worker_waits_when_the_complete_world_is_not_bound(tmp_path):
    from pathlib import Path
    from 屏幕桥接.worker import ScreenWorker

    fixture=Path(__file__).resolve().parents[1]/'对局记录/实机识屏_20261126_142129/frames/frame-006660.png'
    worker=ScreenWorker(tmp_path,input_driven=True)
    result=worker.analyze(fixture)
    assert result['stage']=='PLAY'
    assert result['plan']['kind']=='WAIT'
    assert worker.last_frame['world_model']['status']=='UNBOUND'
