import copy
import json
import threading
from pathlib import Path
import pytest
from world_model import GameWorld
from simulator.replay import ReplayTrace, action_category
from simulator.imports import import_character, import_policy, prepare_model_root
from simulator.sim_gui import MatchRunner

LINEUP=['标/虎/张飞','标/主/孙权','标/虎/赵云','标/主/刘备']
NAMES={f'P{i+1}':tid.split('/')[-1] for i,tid in enumerate(LINEUP)}
ROOT=Path(__file__).resolve().parents[1]


def test_frames_are_detached_with_all_hands_and_pending_state(tmp_path):
    w=GameWorld(LINEUP,seed=17);trace=ReplayTrace()
    trace.log('配置');trace.frame(w,NAMES,1)
    w.command('start_match');after=trace.frame(w,NAMES,1)
    assert trace.records[0]['state_id']==0
    state=trace.frames[after]['state'];hand=state['players']['P1']['zones']['HAND']
    assert len(hand)==4 and all({'uid','name','suit','rank','category'}<=c.keys() for c in hand)
    assert all('HAND' in p['zones'] for p in state['players'].values())
    assert '_agent_pending' in state and 'responses' in state and 'usage' in state
    old=copy.deepcopy(state)
    w.command('draw',player='P1',count=1)
    assert state==old and len(trace.frames[0]['state']['players']['P1']['zones']['HAND'])==0
    path=tmp_path/'对局.md';trace.export(path)
    data=json.loads(path.with_suffix('.json').read_text(encoding='utf-8'))
    assert data['perspective'].startswith('OMNISCIENT')
    assert data['frames'][after]['state']==json.loads(json.dumps(state,ensure_ascii=False))


def test_responses_do_not_change_turn_owner():
    w=GameWorld(LINEUP);w.turn_state['actor']='P1'
    assert action_category(w,'P2',dict(type='RESPOND',parameters={}))=='响应出牌'
    assert action_category(w,'P1',dict(type='RESPOND',parameters={}))=='响应出牌'
    assert action_category(w,'P1',dict(type='USE_SKILL_CARD',parameters={}))=='主动出牌'
    assert action_category(w,'P2',dict(type='PASS',parameters={'window_id':'W1'}))=='放弃响应'
    assert w.turn_state['actor']=='P1'


def test_runner_emits_clickable_before_after_for_real_world_actions():
    stop=threading.Event();emitted=[]
    def receive(item):
        emitted.append(item)
        if item[0]=='__UPDATE__' and item[1].get('action'):stop.set()
    runner=MatchRunner(lambda line:None,stop,record_emit=receive)
    runner.play(LINEUP,['play_policy']*4,17,1)
    action=next(r for r in runner.trace.records if r.get('action'))
    assert action['action']['type']=='START_MATCH'
    assert len(runner.trace.frames[action['before_id']]['state']['players']['P4']['zones']['HAND'])==0
    assert len(runner.trace.frames[action['after_id']]['state']['players']['P4']['zones']['HAND'])==5
    assert all(r['state_id'] is not None for r in runner.trace.records)
    assert set(action['timing'])=={'legal_actions_ms','decision_ms','settlement_ms','game_elapsed_ms'}
    assert all(v>=0 for v in action['timing'].values())
    assert action['timing']['game_elapsed_ms']>=action['timing']['settlement_ms']


def test_import_source_uses_compiler_card_needs_and_leaves_originals(tmp_path):
    source=ROOT/'模型/标/虎/张飞.source.json';original=source.read_bytes()
    folder=tmp_path/'imports';tid,path=import_character(source,folder)
    template=json.loads(path.read_text(encoding='utf-8'))
    assert tid=='标/虎/张飞' and any('card_needs' in s for s in template['skills'])
    assert source.read_bytes()==original
    model_root=tmp_path/'model';model_root.mkdir()
    prepare_model_root(model_root,{tid:template})
    assert GameWorld(LINEUP,model_root=model_root).players['P1'].character.template_id==tid


def test_import_new_skillless_role_and_reject_unsupported_text(tmp_path):
    obj=dict(schema_version='runtime-character/1.0',template_id='测试/自定义/演示',general_id='test.demo',execution_status='EXECUTABLE',base_state=dict(initial_hp=3,max_hp=3,initial_armor=0,gender='male',faction=None),skills=[])
    path=tmp_path/'role.json';path.write_text(json.dumps(obj),encoding='utf-8')
    tid,imported=import_character(path,tmp_path/'imports')
    root=tmp_path/'models';root.mkdir();prepare_model_root(root,{tid:obj})
    assert GameWorld([tid]+LINEUP[1:],model_root=root).players['P1'].hp==3
    path.write_text(json.dumps({'name':'文字技能','skills':['任意效果']}),encoding='utf-8')
    with pytest.raises(ValueError,match='纯技能文字'):import_character(path,tmp_path/'imports')


def test_import_policy_is_immediately_loadable_and_does_not_overwrite(tmp_path):
    source=tmp_path/'sample.py';source.write_text('NAME="测试算法"\ndef build():\n return object()\n',encoding='utf-8')
    destination=tmp_path/'policies';first=import_policy(source,destination);second=import_policy(source,destination)
    assert first.exists() and second.exists() and first!=second
    source.write_text('NAME="缺少接口"',encoding='utf-8')
    with pytest.raises(ValueError,match='build'):import_policy(source,destination)
