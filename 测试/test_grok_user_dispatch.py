"""User-created work must survive restarts and run without a Codex approval."""
import importlib.util
import json
from pathlib import Path
import sys

BASE = Path(__file__).resolve().parents[1] / '文档资料/协作/grokbuild'
sys.path.insert(0, str(BASE))
from user_dispatch import consume, submit, request_states
from supervisor import next_task


def test_durable_request_to_executable_queue(tmp_path):
    task_id = submit(tmp_path, '实现本地页面并运行相关测试')
    data = {'tasks': []}
    assert consume(tmp_path, data) == [task_id]
    # The disk record, rather than a Codex turn or chat response, is sufficient.
    loaded = json.loads(json.dumps(data))
    task = next_task(loaded)
    assert task['id'] == task_id
    assert task['unlimited'] and not task['auto_advance']
    prompt = (tmp_path / task['prompt']).read_text(encoding='utf-8')
    assert '实际实现' in prompt and 'READY_FOR_REVIEW' in prompt
    assert consume(tmp_path, loaded) == []
    assert len(loaded['tasks']) == 1


def test_pause_preserves_request_without_dispatch(tmp_path):
    task_id = submit(tmp_path, '不丢失任务')
    (tmp_path / 'PAUSE').touch()
    data = {'tasks': []}
    assert consume(tmp_path, data) == []
    assert request_states(tmp_path, data)[0]['status'] == 'WAITING_FOR_SUPERVISOR'
    (tmp_path / 'PAUSE').unlink()
    assert consume(tmp_path, data) == [task_id]


def test_existing_worker_remains_first_and_reports_are_visible(tmp_path):
    task_id = submit(tmp_path, '下一项任务')
    data = {'tasks': [{'id': 'EXISTING', 'status': 'RUNNING'}]}
    consume(tmp_path, data)
    assert next_task(data)['id'] == 'EXISTING'
    data['tasks'][0]['status'] = 'READY_FOR_REVIEW'
    assert next_task(data)['id'] == task_id
    task = data['tasks'][1]
    task['status'] = 'RUNNING'
    (tmp_path / task_id / 'checkpoint.md').write_text('正在测试', encoding='utf-8')
    assert request_states(tmp_path, data)[0]['checkpoint'] == '正在测试'
    task['status'] = 'READY_FOR_REVIEW'
    (tmp_path / task_id / 'report.md').write_text('测试结果与限制', encoding='utf-8')
    assert request_states(tmp_path, data)[0]['report'] == '测试结果与限制'


def test_provider_block_does_not_drop_or_start_request(tmp_path):
    submit(tmp_path, '等待网络恢复')
    data = {'tasks': [], 'autonomy': {'provider_blocked': True}}
    consume(tmp_path, data)
    assert next_task(data) is None
    assert data['tasks'][0]['status'] == 'QUEUED'
