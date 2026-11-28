import importlib.util
import json
from pathlib import Path

from screen_bridge.development_status import dashboard, tail

spec=importlib.util.spec_from_file_location('grok_watchdog',Path(__file__).resolve().parents[1]/'docs/协作/grokbuild/grok_watchdog.py')
watch=importlib.util.module_from_spec(spec);spec.loader.exec_module(watch)


def put(base,name,value):
    (base/name).write_text(json.dumps(value),encoding='utf-8')


def test_manual_pause_prevents_even_process_lookup_or_restart(tmp_path):
    (tmp_path/'PAUSE').touch()
    def forbidden():raise AssertionError('Pause takes priority')
    result=watch.check(tmp_path,at=100,process_reader=forbidden,starter=forbidden)
    assert result['state']=='PAUSED' and result['model_api_calls']==0


def test_independent_watchdog_recovers_dead_supervisor_without_changing_queue(tmp_path):
    queue={'tasks':[{'id':'A','status':'QUEUED','attempts':2}],'autonomy':{'provider_recovery':{'auto_probes_used':2}}}
    put(tmp_path,'queue.json',queue);calls=[]
    result=watch.check(tmp_path,at=100,process_reader=lambda:[],starter=lambda:calls.append(1))
    assert calls==[1] and result['state']=='RESTARTED'
    assert json.loads((tmp_path/'queue.json').read_text())==queue
    assert result['interval_seconds']==60


def test_no_concurrent_restart_when_supervisor_exists(tmp_path):
    put(tmp_path,'queue.json',{'tasks':[{'status':'QUEUED'}]})
    result=watch.check(tmp_path,at=100,process_reader=lambda:[{'ProcessId':7,'CommandLine':str(tmp_path/'supervisor.py')}],starter=lambda:1/0)
    assert result['state']=='HEALTHY'


def test_restart_loop_is_bounded_across_repeated_checks(tmp_path):
    put(tmp_path,'queue.json',{'tasks':[{'status':'QUEUED'}]});calls=[]
    for n in range(4):result=watch.check(tmp_path,at=100+60*n,process_reader=lambda:[],starter=lambda:calls.append(1))
    assert len(calls)==3 and result['state']=='RESTART_LIMIT'


def test_explicit_unlimited_mode_does_not_stop_at_old_restart_count(tmp_path):
    put(tmp_path,'queue.json',{'autonomy':{'unlimited':True},'tasks':[{'status':'QUEUED'}]});calls=[]
    for n in range(5):result=watch.check(tmp_path,at=100+60*n,process_reader=lambda:[],starter=lambda:calls.append(1))
    assert len(calls)==5 and result['state']=='RESTARTED'


def test_fatal_or_exhausted_provider_is_not_reset(tmp_path):
    for failure in ('PROVIDER_FATAL','PROVIDER_TRANSPORT'):
        put(tmp_path,'queue.json',{'tasks':[{'status':'QUEUED'}],'autonomy':{'provider_blocked':True,'provider_failure_kind':failure,'provider_recovery':{'exhausted':True}}})
        assert watch.check(tmp_path,process_reader=lambda:1/0,starter=lambda:1/0)['state']=='BLOCKED'


def test_paused_project_can_show_authorized_codex_dashboard_work(tmp_path):
    (tmp_path/'PAUSE').touch()
    put(tmp_path,'codex-status.json',{'state_kind':'RUNNING','allow_during_pause':True,'updated_epoch':100,'module_ids':[9,10]})
    data=dashboard(tmp_path,now=110,process_alive=lambda pid:False)
    assert data['paused'] and data['agents'][0]['state']=='工作中'
    assert data['agents'][1]['state']=='已暂停'
    assert dashboard(tmp_path,now=400,process_alive=lambda pid:False)['agents'][0]['state']=='状态待确认'


def test_old_running_record_is_not_claimed_as_live_and_keys_are_redacted(tmp_path):
    put(tmp_path,'supervisor-status.json',{'state':'RUNNING','worker_pid':99})
    assert dashboard(tmp_path,process_alive=lambda pid:False)['agents'][1]['state']=='未运行'
    log=tmp_path/'sample.log';log.write_text('sk-abcdefghijk Authorization: Bearer secretvalue',encoding='utf-8')
    text=tail(log)
    assert 'sk-abcdefghijk' not in text and 'secretvalue' not in text
