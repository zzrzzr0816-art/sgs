"""Small read-only dashboard projection; no model request or development restart."""
import ctypes
from datetime import datetime, timezone
import json
import os
from pathlib import Path
import re
import time

TASK_MODULES = {'GB-005':[9], 'GB-007':[4,5], 'GB-008':[4,5], 'GB-009':[4],
                'GB-010':[7,9], 'GB-010UI':[9], 'GB-TL-DATA':[1,2,8], 'GB-TL-UI':[3,9], 'GB-TL-ADVICE':[7,9], 'GB-TL-CONTINUITY':[3,5,7,9], 'GB-006':[9], 'GB-011':[9,10]}
LEVELS = ['0', '基础', '可用', '成熟']


def read(path, default):
    try: return json.loads(Path(path).read_text(encoding='utf-8-sig'))
    except (OSError, ValueError): return default


def tail(path, size=12000):
    try:
        with Path(path).open('rb') as stream:
            stream.seek(max(0, Path(path).stat().st_size-size))
            text=stream.read(size).decode('utf-8', errors='replace')
        text=re.sub(r'sk-[\w-]{8,}', '[密钥已隐藏]', text)
        text=re.sub(r'(?i)(bearer\s+)[^\s"\x27]+', r'\1[已隐藏]', text)
        return text
    except OSError: return ''


def alive(pid):
    if os.name!='nt' or type(pid) is not int: return False
    kernel=ctypes.WinDLL('kernel32',use_last_error=True)
    kernel.OpenProcess.restype=ctypes.c_void_p
    kernel.GetExitCodeProcess.argtypes=[ctypes.c_void_p,ctypes.POINTER(ctypes.c_ulong)]
    kernel.CloseHandle.argtypes=[ctypes.c_void_p]
    handle=kernel.OpenProcess(0x1000,False,pid)
    if not handle: return False
    try:
        code=ctypes.c_ulong()
        return bool(kernel.GetExitCodeProcess(handle,ctypes.byref(code)) and code.value==259)
    finally: kernel.CloseHandle(handle)


def event_rows(base, actor):
    rows=[]
    for name in ('messages.jsonl','agent-events.jsonl'):
        for line in tail(base/name, 24000).splitlines():
            try: row=json.loads(line)
            except ValueError: continue
            source=row.get('actor','')
            if (actor=='Codex') != (source.lower()=='codex'): continue
            labels={'started':'已开始独立实现，单次最多10分钟。',
                    'interrupted':'本轮中断；已保存的代码保留，尚未交付。',
                    'nudge':'连续3分钟无进展，已自动催办；没有并发重复调用模型。',
                    'stalled':'催办后满5分钟仍无进展，停止旧进程并按原尝试上限检查点续做。',
                    'needs_review':'任务尝试次数已达上限，停止并等待处理具体问题。',
                    'delivery':'已提交交付报告，等待本地验收。',
                    'self_verified':'预设本地检查已通过；不代表Codex已审查。',
                    'provider_backoff':'连接失败；按30秒、60秒、120秒有限探测，不重复启动完整任务。',
                    'blocked':'接口或配置错误，已停止自动重试。',
                    'ownership_changed':'文件归属已变更，原任务停止写入。'}
            text=labels.get(row.get('kind'),row.get('text','')) if actor=='Grok' and not row.get('text','').startswith('已启动：') else row.get('text','')
            rows.append(dict(time=row.get('time'),text=text,
                             task=row.get('task_id',''),kind=row.get('kind','')))
    return sorted(rows,key=lambda r:r.get('time') or '')[-18:]


def dashboard(base, now=None, process_alive=alive):
    base=Path(base); now=time.time() if now is None else now
    paused=(base/'PAUSE').exists()
    queue=read(base/'queue.json',{}); status=read(base/'supervisor-status.json',{})
    tasks=queue.get('tasks',[])
    task=next((t for t in tasks if t['id']==status.get('task')),None)
    if task is None:
        task=next((t for t in tasks if t['id']=='GB-010UI'),None)
    running=status.get('state')=='RUNNING' and process_alive(status.get('worker_pid'))
    failure=task.get('failure_kind') if task else None
    logs=sorted((base/task['id']).glob('attempt-*.log'), key=lambda p:p.stat().st_mtime) if task else []
    log=logs[-1] if logs else None
    output=tail(log) if log else ''
    auto=queue.get('autonomy',{}); retry=auto.get('provider_recovery',{})
    if paused:
        state='已暂停';reason='用户主动暂停。守护只检查，不启动开发。'
        if 'max turns reached' in output.lower():
            reason+=' 上一轮因工具调用步数上限结束，尚未提交完整页面验收。'
    elif running:
        state='工作中';reason='已确认本地 Grok 任务进程存在。'
    elif auto.get('provider_blocked'):
        state='接口阻塞'
        reason=('自动连接探测额度已用完，停止重试。' if retry.get('exhausted') else
                '按已保存的有限预算等待接口恢复。')
    elif task and task.get('status') in ('NEEDS_REVIEW','BLOCKED'):
        state='异常停止'
        reason=('达到工具调用步数上限；未自动增加尝试次数。' if 'max turns reached' in output.lower() else
                '任务未通过或已达到尝试上限，需要处理具体失败。')
    else:
        state='未运行';reason='目前没有已确认的 Grok 开发进程；排队不代表正在工作。'
    grok=dict(name='Grok',state=state,reason=reason,task_id=task['id'] if task else None,
              module_ids=TASK_MODULES.get(task['id'],[]) if task else [],
              last_update=log.stat().st_mtime if log else None,
              output=output,logs=event_rows(base,'Grok'),failure_kind=failure)
    codex=read(base/'codex-status.json',{})
    fresh=now-codex.get('updated_epoch',0)<=180
    kind=codex.get('state_kind','UNKNOWN')
    active=kind=='RUNNING' and fresh and (not paused or codex.get('allow_during_pause') is True)
    cs='工作中' if active else '状态待确认' if kind=='RUNNING' else '已暂停' if paused else '未运行'
    reason=codex.get('detail','没有新的工作记录')
    if kind=='RUNNING' and not fresh: reason='超过3分钟没有工作记录更新，不能确认仍在执行。最近记录：'+reason
    codex=dict(name='Codex',state=cs,reason=reason,activity=codex.get('state',''),
               module_ids=codex.get('module_ids',[]),last_update=codex.get('updated_epoch'),
               logs=event_rows(base,'Codex'),output='')
    watch=read(base/'watchdog-status.json',{})
    watch['fresh']=bool(watch.get('checked_epoch') and now-watch['checked_epoch']<=180)
    return dict(time=datetime.fromtimestamp(now,timezone.utc).astimezone().isoformat(),paused=paused,
                levels=LEVELS,modules=read(base/'module-progress.json',{}),
                agents=[codex,grok],watchdog=watch)
