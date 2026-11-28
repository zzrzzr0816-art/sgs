"""No provider requests: exercise persistent retry budgets and recovery leases."""
from copy import deepcopy
import importlib.util
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location('provider_recovery',ROOT/'docs/协作/grokbuild/provider_recovery.py')
r = importlib.util.module_from_spec(spec)
spec.loader.exec_module(r)


def queue():
    data={'autonomy':{},'tasks':[dict(id='A',status='RUNNING',attempts=2,max_attempts=2)]}
    r.block_transport(data,data['tasks'][0],at=100)
    return data


def test_user_authorized_unlimited_transport_recovery_keeps_history_and_continues():
    data=queue();data['autonomy']['unlimited']=True
    calls=[]
    for at in (130,190,310,430,550):
        r.recover(data,lambda d:None,probe_fn=lambda:(calls.append(1) or dict(ok=False,kind='PROVIDER_TRANSPORT')),at=at)
    assert len(calls)==5
    recovery=data['autonomy']['provider_recovery']
    assert recovery['auto_probes_used']==5 and not recovery['exhausted']
    assert recovery['next_probe_at']==670
    data['tasks'][0]['provider_resumes']=10
    result=r.recover(data,lambda d:None,probe_fn=lambda:dict(ok=True,kind='SUCCESS'),at=670)
    assert result['resumed_tasks']==['A'] and data['tasks'][0]['provider_resumes']==11


def test_provider_bypass_preserves_proxy_and_existing_exclusions():
    original = {'HTTPS_PROXY': 'http://127.0.0.1:7897', 'NO_PROXY': 'example.local'}
    env = r.direct_provider_env(original)
    assert original == {'HTTPS_PROXY': 'http://127.0.0.1:7897', 'NO_PROXY': 'example.local'}
    assert env['HTTPS_PROXY'] == original['HTTPS_PROXY']
    assert 'example.local' in env['NO_PROXY'].split(',')
    for name in ('NO_PROXY', 'no_proxy'):
        assert {'api.qiyuanapi.cc', '127.0.0.1', 'localhost'} <= set(env[name].split(','))
    assert r.direct_provider_env(env) == env


def test_recovery_probe_explicitly_avoids_system_proxy(monkeypatch):
    from contextlib import nullcontext
    from io import BytesIO
    captured = {}
    monkeypatch.setattr(r.winreg, 'OpenKey', lambda *args: nullcontext('fake-handle'))
    monkeypatch.setattr(r.winreg, 'QueryValueEx', lambda *args: ('test-only-placeholder', 1))
    def build(handler):
        captured['proxies'] = handler.proxies
        class Opener:
            def open(self, request, timeout):
                captured.update(url=request.full_url, timeout=timeout)
                return BytesIO(b'{"choices":[{"message":{"content":"OK"}}]}')
        return Opener()
    monkeypatch.setattr(r.urllib.request, 'build_opener', build)
    assert r.probe() == {'ok': True, 'kind': 'SUCCESS'}
    assert captured == {'proxies': {}, 'url': 'https://api.qiyuanapi.cc/v1/chat/completions', 'timeout': 25}


def test_no_probe_before_thirty_seconds_and_none_while_paused():
    data=queue()
    def forbidden():raise AssertionError('A request must not occur')
    assert r.recover(data,lambda d:None,probe_fn=forbidden,at=129) is None
    assert r.recover(data,lambda d:None,probe_fn=forbidden,at=130,paused=lambda:True) is None


def test_persistent_three_probe_cap_and_backoff_survive_restart():
    data=queue();snapshots=[];calls=[]
    def fail():
        assert snapshots[-1]['autonomy']['provider_recovery']['auto_probes_used']==len(calls)+1
        calls.append(1)
        return dict(ok=False,kind='PROVIDER_TRANSPORT')
    persist=lambda d:snapshots.append(deepcopy(d))
    for at,next_due in ((130,190),(190,310),(310,None)):
        r.recover(data,persist,probe_fn=fail,at=at)
        assert data['autonomy']['provider_recovery']['next_probe_at']==next_due
        data=deepcopy(snapshots[-1])
    assert r.recover(data,persist,probe_fn=fail,at=100000) is None
    assert len(calls)==3 and data['autonomy']['provider_recovery']['exhausted']


def test_success_requeues_transport_only_without_overwriting_logs_or_code_failures():
    data=queue();data['tasks'].append(dict(id='B',status='NEEDS_REVIEW',attempts=2))
    result=r.recover(data,lambda d:None,probe_fn=lambda:dict(ok=True,kind='SUCCESS'),at=400)
    assert result['resumed_tasks']==['A'] and not data['autonomy']['provider_blocked']
    a=data['tasks'][0]
    assert a['status']=='QUEUED' and a['attempts']==2 and a['max_attempts']==3
    assert a['provider_resumes']==1 and data['tasks'][1]['status']=='NEEDS_REVIEW'
    assert data['autonomy']['provider_recovery']['auto_probes_used']==1


def test_no_further_probe_after_auth_or_billing_failure():
    data=queue();calls=[]
    def fatal():calls.append(1);return dict(ok=False,kind='PROVIDER_FATAL',http_status=402)
    r.recover(data,lambda d:None,probe_fn=fatal,at=400)
    assert r.recover(data,lambda d:None,probe_fn=fatal,at=100000) is None
    assert len(calls)==1 and data['autonomy']['provider_blocked']


def test_pause_arriving_during_probe_prevents_worker_resumption():
    data=queue();paused=[False]
    def success():paused[0]=True;return dict(ok=True,kind='SUCCESS')
    r.recover(data,lambda d:None,probe_fn=success,at=400,paused=lambda:paused[0])
    assert data['autonomy']['provider_blocked'] and data['tasks'][0]['status']=='BLOCKED'


def test_full_worker_restarts_remain_bounded_even_when_probes_succeed():
    data=queue();data['tasks'][0]['provider_resumes']=2
    r.recover(data,lambda d:None,probe_fn=lambda:dict(ok=True,kind='SUCCESS'),at=400)
    assert data['tasks'][0]['status']=='NEEDS_REVIEW'
    assert data['tasks'][0]['failure_kind']=='PROVIDER_RESTART_LIMIT'
