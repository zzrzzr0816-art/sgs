"""Exercise independent handoff without starting Grok or making provider calls."""
import importlib.util
import json
from pathlib import Path
import subprocess

import pytest

ROOT = Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location('grok_supervisor', ROOT/'文档资料/协作/grokbuild/supervisor.py')
s = importlib.util.module_from_spec(spec)
spec.loader.exec_module(s)


def task():
    return dict(id='A', status='READY_FOR_REVIEW', auto_advance=True, attempts=1,
                max_attempts=2, verify_commands=[['python', 'offline-check.py']])


@pytest.fixture
def workspace(tmp_path, monkeypatch):
    (tmp_path/'A').mkdir()
    (tmp_path/'A/report.md').write_text('READY_FOR_REVIEW', encoding='utf-8')
    monkeypatch.setattr(s, 'BASE', tmp_path)
    monkeypatch.setattr(s, 'QUEUE', tmp_path/'queue.json')
    return tmp_path


def test_next_stage_needs_explicit_success_not_an_unreviewed_report():
    data={'tasks':[task(), dict(id='B',status='QUEUED',depends_on=['A'])]}
    assert s.next_task(data) is None
    data['tasks'][0]['status']='SELF_VERIFIED'
    assert s.next_task(data)['id']=='B'
    data['tasks'][0]['status']='BLOCKED'
    assert s.next_task(data) is None


def test_provider_outage_does_not_consume_other_queued_task_attempts():
    data={'autonomy':{'provider_blocked':True},
          'tasks':[dict(id='A',status='QUEUED',attempts=0)]}
    assert s.next_task(data) is None
    assert data['tasks'][0]['attempts']==0
    data['autonomy']['provider_blocked']=False
    assert s.next_task(data)['id']=='A'


def test_checkpoint_recovery_preserves_old_session_but_does_not_replay_it():
    t=dict(session_id='old-session',context_mode='checkpoint_fresh')
    args=s.session_arguments(t,lambda sid:sid=='old-session')
    assert args==['--session-id',t['session_id']]
    assert t['session_id']!='old-session' and t['previous_session_ids']==['old-session']


def test_legacy_session_resume_remains_explicit():
    t=dict(session_id='old-session')
    assert s.session_arguments(t,lambda sid:True)==['--resume','old-session']


def test_pause_prevents_even_local_checks(workspace):
    (workspace/'PAUSE').touch()
    def forbidden(*args, **kwargs):
        raise AssertionError('Paused verification must not run')
    assert s.verify_delivery(task(),base=workspace,runner=forbidden)[0] is None


def test_required_artifact_missing_prevents_advancement(workspace):
    t=task();t['required_artifacts']=['missing-mvp-evidence.json']
    assert s.verify_delivery(t,base=workspace)[0] is False


def test_failed_browser_evidence_cannot_advance_even_when_present(workspace):
    artifact=workspace/'browser.json'
    artifact.write_text(json.dumps(dict(manual_data_kind='AUTHORED_MANUAL_TEST',
        cases=[dict(id='restore',status='FAIL')])),encoding='utf-8')
    t=task();t['required_case_ids']={str(artifact):['restore']}
    ok,detail=s.verify_delivery(t,base=workspace)
    assert ok is False and 'failing' in detail


def test_failing_check_stops_remaining_commands(workspace):
    calls=[]
    def fail(argv,**kwargs):
        calls.append(argv)
        return subprocess.CompletedProcess(argv,1,'real failure','')
    t=task();t['verify_commands'].append(['must-not-run'])
    ok,log=s.verify_delivery(t,base=workspace,runner=fail)
    assert ok is False and len(calls)==1 and 'real failure' in log


def test_successful_checks_are_all_run(workspace):
    calls=[]
    def succeed(argv,**kwargs):
        calls.append(argv)
        return subprocess.CompletedProcess(argv,0,'passed','')
    t=task();t['verify_commands'].append(['second-check'])
    assert s.verify_delivery(t,base=workspace,runner=succeed)[0] is True
    assert len(calls)==2


def test_automatic_success_does_not_forge_codex_acceptance(workspace,monkeypatch):
    monkeypatch.setattr(s,'verify_delivery',lambda t:(True,'local tests passed'))
    data={'tasks':[task(),dict(id='B',status='QUEUED',depends_on=['A'])]}
    s.advance_deliveries(data)
    saved=json.loads((workspace/'queue.json').read_text(encoding='utf-8'))
    assert saved['tasks'][0]['status']=='SELF_VERIFIED'
    assert saved['tasks'][0]['codex_review']=='PENDING'
    assert s.next_task(saved)['id']=='B'


@pytest.mark.parametrize('attempts,expected',[(1,'QUEUED'),(2,'NEEDS_REVIEW')])
def test_failed_checks_retry_only_within_assigned_limit(workspace,monkeypatch,attempts,expected):
    monkeypatch.setattr(s,'verify_delivery',lambda t:(False,'failed example'))
    t=task();t['attempts']=attempts
    data={'tasks':[t,dict(id='B',status='QUEUED',depends_on=['A'])]}
    s.advance_deliveries(data)
    assert t['status']==expected
    assert s.next_task(data) is None or s.next_task(data)['id']=='A'
    assert 'failed example' in (workspace/'A/review.md').read_text(encoding='utf-8')
