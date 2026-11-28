"""Sample-bound integration; all manual inputs here are authored test data."""
import json
from pathlib import Path
import pytest
from screen_bridge.timeline_service import TimelineService


@pytest.fixture
def service(tmp_path):
    folder=tmp_path/'模拟日志/录像时间线'
    folder.mkdir(parents=True)
    (folder/'V01.json').write_text(json.dumps(dict(schema='video-timeline/1',video_id='V01',
        samples=[dict(time_seconds=t,frame_key=str(i)) for i,t in enumerate((68,70,72))])),encoding='utf-8')
    return TimelineService(tmp_path)


def test_corrections_survive_restart_and_remain_sample_bound(service):
    service.correct(dict(sample_index=0,corrections={'P4':{'hp':3}}))
    restored=TimelineService(service.root).load()
    assert restored['samples'][0]['session']['players']['P4']['hp']['value']==3
    assert restored['samples'][1]['session']['players']['P4']['hp']['status']=='STALE'
    with pytest.raises(ValueError):service.correct(dict(sample_index=0,corrections={'P4':{'hp':-1}}))
    assert TimelineService(service.root).load()['samples'][0]['session']['players']['P4']['hp']['value']==3


def test_reviewed_real_video_event_appears_after_endpoint_only():
    service=TimelineService(Path(__file__).resolve().parents[1])
    service.corrections={}
    data=service.load()
    assert any(e['before']==3 and e['after']==2 and e['cause']=='UNKNOWN' for e in data['reviewed_events'])
    for sample in data['samples']:
        events=[e for e in sample['session']['events'] if e.get('annotation_id')]
        assert bool(events)==(sample['time_seconds']>=71.5)
        hp=sample['session']['players']['P4'].get('hp')
        if sample['time_seconds']>68.5:
            assert hp['status']=='STALE'
            assert hp['value']==(3 if sample['time_seconds']<71.5 else 2)
        else:assert hp is None


def manual_snapshot():
    return dict(confirmed=True,phase='PLAY',slash_used=0,wine_used=0,
        hand=[dict(name='桃',suit='heart',rank=6,confirmed=True)],
        players=[dict(id=f'P{i}',general_id=name,hp=2,max_hp=4,
            hand_count=1 if i==1 else 3,team=0 if i in (1,4) else 1,
            in_range=False,equipment=[])
            for i,name in enumerate(('限定/谋/谋周瑜','标/虎/关羽','标/主/孙权','标/虎/张飞'),1)])


def test_advice_uses_selected_real_frame_and_rejects_conflicts(service):
    snapshot=manual_snapshot()
    service.correct(dict(sample_index=0,corrections={'P1':{'hp':2}}))
    body=dict(sample_index=0,snapshot=snapshot)
    result=service.recommend(body)
    assert result['recommendation']['card_name']=='桃'
    assert result['provenance']['frame_key']=='0' and result['model_api_calls']==0
    assert result['executable'] is False
    snapshot['players'][0]['hp']=3
    with pytest.raises(ValueError,match='冲突'):service.recommend(body)
    with pytest.raises(ValueError):service.recommend(dict(sample_index=90,snapshot=snapshot))


def test_selected_sample_advice_exposes_real_runtime_query_without_hidden_cards():
    service=TimelineService(Path(__file__).resolve().parents[1])
    service.corrections={}
    snapshot=manual_snapshot()
    snapshot['players'][3].update(skills_enabled=True,turn_modifiers=[])
    result=service.recommend(dict(sample_index=0,snapshot=snapshot))
    query=result['world_model']['queries']['P4']['slash_limit']
    assert query['status']=='RULE_QUERY_AVAILABLE' and query['value'] is None
    assert query['provenance'][0]['source_skill']=='standard.zhang_fei.skill_1'
    assert result['world_model']['deck_order']=='UNKNOWN_NOT_CREATED'


def test_explicit_review_interval_survives_restart_and_expires(service):
    service.correct(dict(sample_index=0,valid_until_seconds=70,corrections={'P4':{'hp':3}}))
    rows=TimelineService(service.root).load()['samples']
    assert rows[1]['session']['players']['P4']['hp']['status']=='CONFIRMED'
    assert rows[2]['session']['players']['P4']['hp']['status']=='STALE'
    for invalid in (67,73,float('nan'),True):
        with pytest.raises(ValueError):service.correct(dict(sample_index=0,valid_until_seconds=invalid,corrections={'P4':{'hp':1}}))
    assert TimelineService(service.root).load()['samples'][1]['session']['players']['P4']['hp']['value']==3


def test_new_real_observation_interrupts_manual_interval(tmp_path):
    root=Path(__file__).resolve().parents[1]
    service=TimelineService(root)
    service.store=tmp_path/'manual-corrections.json'
    service.corrections={};service.validity={}
    service.correct(dict(sample_index=0,valid_until_seconds=110,corrections={'P4':{'hp':4}}))
    data=service.load()
    before=next(s for s in data['samples'] if s['time_seconds']==68)
    after=next(s for s in data['samples'] if s['time_seconds']==72)
    assert before['session']['players']['P4']['hp']['status']=='CONFIRMED'
    assert after['session']['players']['P4']['hp']['value']==2
    assert after['session']['players']['P4']['hp']['source']=='REVIEWED_REAL_VIDEO_ENDPOINTS'
    assert after['session']['players']['P4']['hp']['status']=='STALE'


def test_mou_zhou_yu_skill_history_flows_through_sample_advice(tmp_path):
    service=TimelineService(Path(__file__).resolve().parents[1])
    service.store=tmp_path/'manual-corrections.json'
    service.corrections={};service.validity={}
    snapshot=manual_snapshot()
    snapshot.update(skill_mode=True,skill_state_confirmed=True,yingzi_bonus=2,
                    fanjian_used=1,fanjian_stage='DECLARE')
    result=service.recommend(dict(sample_index=16,snapshot=snapshot))
    skill=result['skill_advice']
    assert skill['status']=='CONDITIONAL_SKILL_ADVICE'
    assert skill['quota']==3 and skill['remaining']==2
    assert skill['source']=='COMPILED_SOURCE_BOUND_IR'
    assert skill['intents'] and skill['intents'][0]['new_card_unknown'] is True
    snapshot['skill_state_confirmed']=False
    result=service.recommend(dict(sample_index=16,snapshot=snapshot))
    assert result['skill_advice']['status']=='BLOCKED'
    assert not result['skill_advice']['intents']


def test_current_continuous_rule_facts_reach_advice_without_retyping(tmp_path):
    service=TimelineService(Path(__file__).resolve().parents[1])
    service.store=tmp_path/'manual-corrections.json'
    service.corrections={};service.validity={}
    service.correct(dict(sample_index=0,valid_until_seconds=60,corrections={'P4':dict(
        general_id='标/虎/张飞',hp=2,equipment=[],skills_enabled=True,turn_modifiers=[])}))
    rows=service.load()['samples']
    within=next(i for i,r in enumerate(rows) if r['time_seconds']==58)
    expired=next(i for i,r in enumerate(rows) if r['time_seconds']==62)
    current=service.recommend(dict(sample_index=within,snapshot=manual_snapshot()))
    assert current['world_model']['queries']['P4']['slash_limit']['status']=='RULE_QUERY_AVAILABLE'
    assert current['world_model']['queries']['P4']['slash_limit']['value'] is None
    stale=service.recommend(dict(sample_index=expired,snapshot=manual_snapshot()))
    assert stale['world_model']['queries']['P4']['slash_limit']['status']=='MISSING_FACTS'


def test_full_confirmed_hand_reaches_advice_across_reviewed_interval_and_then_expires(tmp_path):
    service=TimelineService(Path(__file__).resolve().parents[1]);service.store=tmp_path/'manual.json'
    service.corrections={};service.validity={}
    service.correct(dict(sample_index=0,valid_until_seconds=60,
        corrections={'P1':{'hand':[dict(name='桃',suit='heart',rank=6)]}}))
    restored=TimelineService(service.root);restored.store=service.store
    saved=json.loads(service.store.read_text(encoding='utf-8'))
    restored.corrections={int(k):v for k,v in saved['V01'].items()}
    restored.validity={int(k):v for k,v in saved['validity'].items()}
    rows=restored.load()['samples'];body=manual_snapshot();del body['hand']
    within=next(i for i,r in enumerate(rows) if r['time_seconds']==58)
    result=restored.recommend(dict(sample_index=within,snapshot=body))
    assert result['recommendation']['card_name']=='桃'
    assert result['provenance']['hand_source']=='USER_CORRECTION'
    assert result['provenance']['hand_identity_kind']=='OBSERVED_FACES_NOT_PHYSICAL_UIDS'
    expired=next(i for i,r in enumerate(rows) if r['time_seconds']==62)
    with pytest.raises(ValueError,match='手牌数量'):restored.recommend(dict(sample_index=expired,snapshot=body))


def test_hand_corrections_do_not_create_hidden_or_physical_card_identity(service):
    for pid,cards in [('P2',[{'name':'桃'}]),('P1',[{'name':'桃','uid':'invented'}])]:
        with pytest.raises(ValueError):service.correct(dict(sample_index=0,corrections={pid:{'hand':cards}}))
    result=service.correct(dict(sample_index=0,corrections={'P1':{'hand':[{'name':'桃'},{'name':'桃'}]}}))
    player=result['samples'][0]['session']['players']['P1']
    assert player['hand_count']['value']==2
    assert len(player['hand']['value'])==2
    assert all('uid' not in c for c in player['hand']['value'])
    assert result['samples'][0]['session']['hidden_hands']=='UNKNOWN_NOT_CREATED'
