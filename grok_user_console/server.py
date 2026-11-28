"""User-owned Grok conversation; model tools read only, forwarding is explicit."""
from pathlib import Path
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import os
import re
import subprocess
import sys
import threading
import time
import uuid
import winreg

ROOT=Path(__file__).resolve().parents[1]
BASE=ROOT/'文档资料/协作/grokbuild'
DATA=BASE/'user-console'
DATA.mkdir(exist_ok=True)
sys.path.insert(0,str(BASE))
from provider_recovery import direct_provider_env
from user_dispatch import submit, request_states

def read(path,default):
    try:return json.loads(path.read_text(encoding='utf-8-sig'))
    except (OSError,ValueError):return default

def clean(text):
    return re.sub(r'sk-[\w-]{8,}','[密钥已隐藏]',text)

def answer(value):
    if isinstance(value,str):return value
    if isinstance(value,list):
        texts=[answer(v) for v in value if isinstance(v,dict) and (v.get('type') in ('text','message','result') or v.get('role')=='assistant')]
        return '\n'.join(t for t in texts if t)
    if isinstance(value,dict):
        for key in ('result','response','text','message','content'):
            if key in value:
                found=answer(value[key])
                if found:return found
    return ''

def parse_reply(raw):
    raw=re.sub(r'\x1b\[[0-9;]*m','',raw).strip()
    try:
        text=answer(json.loads(raw))
        if text:return text
    except ValueError:pass
    for match in reversed(list(re.finditer(r'(?m)^\s*[{\[]',raw))):
        try:
            value,_=json.JSONDecoder().raw_decode(raw[match.start():].lstrip())
            text=answer(value)
            if text:return text
        except ValueError:pass
    return raw

class Conversation:
    def __init__(self):
        self.lock=threading.RLock()
        self.messages=read(DATA/'history.json',[])
        self.busy=False
        self.started=None

    def save(self):
        path=DATA/('history.'+uuid.uuid4().hex+'.tmp')
        path.write_text(json.dumps(self.messages,ensure_ascii=False,indent=2),encoding='utf-8')
        os.replace(path,DATA/'history.json')

    def status(self):
        queue=read(BASE/'queue.json',{})
        tasks=[dict(id=t['id'],title=t.get('title'),status=t['status']) for t in queue.get('tasks',[]) if t['status'] in ('RUNNING','QUEUED','BLOCKED','NEEDS_REVIEW')]
        with self.lock:return dict(messages=list(self.messages),busy=self.busy,started=self.started,
            model='deepseek-v4.1',paused=(BASE/'PAUSE').exists(),tasks=tasks,
            provider_blocked=queue.get('autonomy',{}).get('provider_blocked',False),
            provider_failure_kind=queue.get('autonomy',{}).get('provider_failure_kind'),
            supervisor=read(BASE/'supervisor-status.json',{}),requests=[{k:clean(v) if isinstance(v,str) else v for k,v in item.items()} for item in request_states(BASE,queue)])

    def develop(self,text):
        if not isinstance(text,str) or not text.strip():raise ValueError('请先输入任务要求')
        with self.lock:
            text=clean(text.strip())
            task_id=submit(BASE,text)
            self.messages.append(dict(id=uuid.uuid4().hex,role='user',text=text,time=time.time(),task_id=task_id))
            self.messages.append(dict(id=uuid.uuid4().hex,role='assistant',text='开发任务已保存：'+task_id+'。由本地开发守护自动接单，按队列顺序实施、测试和写交付报告；不需要Codex在线。'+('当前用户已暂停，恢复开发后才执行。' if (BASE/'PAUSE').exists() else ''),time=time.time()))
            self.save()
        return task_id

    def send(self,text,forward=False):
        if not isinstance(text,str) or not text.strip():raise ValueError('请先输入内容')
        with self.lock:
            if self.busy:raise ValueError('上一条仍在回复，请稍候；输入内容会保留')
            text=clean(text.strip())
            forwarded=None
            if forward:
                q=read(BASE/'queue.json',{})
                task=next((t for t in q.get('tasks',[]) if t['status']=='RUNNING'),None)
                if task is None:task=next((t for t in q.get('tasks',[]) if t['status']=='QUEUED'),None)
                forwarded=task['id'] if task else None
                item=dict(time=time.strftime('%Y-%m-%dT%H:%M:%S%z'),actor='user',kind='user_instruction',task_id=forwarded,text=text)
                for name in ('messages.jsonl','user-inbox.jsonl'):
                    with (BASE/name).open('a',encoding='utf-8') as f:f.write(json.dumps(item,ensure_ascii=False)+'\n')
                if task:
                    folder=BASE/task['id'];folder.mkdir(exist_ok=True)
                    with (folder/'nudge.md').open('a',encoding='utf-8') as f:f.write('\n用户通过独立Grok窗口的新消息（请回复checkpoint并遵守用户暂停）：\n'+text+'\n')
            self.messages.append(dict(id=uuid.uuid4().hex,role='user',text=text,time=time.time(),forwarded_to=forwarded,forward_requested=forward))
            self.busy=True;self.started=time.time();self.save()
            threading.Thread(target=self.run,args=(text,),daemon=True).start()

    def run(self,text):
        try:
            with winreg.OpenKey(winreg.HKEY_CURRENT_USER,r'Environment') as key:
                api_key=winreg.QueryValueEx(key,'GROK_QIYUAN_API_KEY')[0]
            state=self.status()
            context=dict(paused=state['paused'],tasks=state['tasks'],supervisor=state['supervisor'])
            prompt=('你是用户独立Grok对话窗口，使用同一个本机Grok Build和deepseek-v4.1。中文简洁回复。'
                '这不是后台开发worker的同一个会话；共享项目状态但不冒充其已完成。'
                '本聊天模式工具仅允许read_file，不直接改代码。用户可以在同页选择安排开发任务，任务将持久保存并由本地supervisor自动执行，不需要Codex在线。用户勾选转达时，界面已写入当前任务nudge；否则只聊天。'
                '可读取D:\\sgs项目代码、docs/协作/grokbuild中的报告和checkpoint，不读取密钥文件、原始录像、截图或训练图片，不调用远端视觉。'
                '遵守PAUSE，不恢复旧五分工，不另起并发代码写入。后台任务仍由本地supervisor独立推进。'
                '\n当前状态JSON：'+json.dumps(context,ensure_ascii=False)+
                '\n最近对话JSON：'+json.dumps(self.messages[-20:],ensure_ascii=False)+
                '\n用户当前消息：'+text)
            token=uuid.uuid4().hex
            request=DATA/(token+'.prompt.txt');output=DATA/(token+'.output.log')
            request.write_text(prompt,encoding='utf-8')
            env=direct_provider_env(dict(os.environ,GROK_QIYUAN_API_KEY=api_key,
                GROK_AGENT_DASHBOARD='0',GROK_POOL_MAX_IDLE='0',GROK_TURN_TRANSIENT_RETRY='0'))
            command=[r'D:\AI-Tools\grok\bin\grok.exe','--cwd',str(ROOT),'--model','deepseek-v4.1',
                '--no-subagents','--no-plan','--disable-web-search','--always-approve',
                '--tools','read_file','--output-format','json','--prompt-file',str(request),
                '--session-id',str(uuid.uuid4())]
            with output.open('w',encoding='utf-8') as log:
                process=subprocess.Popen(command,cwd=ROOT,env=env,stdout=log,stderr=subprocess.STDOUT,
                    creationflags=subprocess.CREATE_NO_WINDOW)
                returncode=process.wait()
            raw=output.read_text(encoding='utf-8',errors='replace')
            reply=parse_reply(raw)
            if returncode:reply='Grok请求失败，请保留原话稍后重试。\n'+clean(reply[-1800:])
            if not reply:reply='本次没有收到回复。消息已保留，可重新发送。'
        except Exception as error:
            reply='本地对话请求未完成：'+type(error).__name__+'。消息已保留。'
        with self.lock:
            self.messages.append(dict(id=uuid.uuid4().hex,role='assistant',text=clean(reply),time=time.time()))
            self.busy=False;self.started=None;self.save()

chat=Conversation()
class Handler(BaseHTTPRequestHandler):
    def log_message(self,*args):pass
    def respond(self,body,code=200,ctype='application/json; charset=utf-8'):
        raw=body if isinstance(body,bytes) else json.dumps(body,ensure_ascii=False).encode('utf-8')
        self.send_response(code);self.send_header('Content-Type',ctype);self.send_header('Content-Length',str(len(raw)))
        self.send_header('Cache-Control','no-store');self.end_headers();self.wfile.write(raw)
    def do_GET(self):
        if self.path=='/':self.respond((Path(__file__).parent/'index.html').read_bytes(),ctype='text/html; charset=utf-8')
        elif self.path=='/api/chat':self.respond(chat.status())
        elif self.path=='/api/health':self.respond(dict(app='sgs-grok-user-console'))
        else:self.send_error(404)
    def do_POST(self):
        if self.path not in ('/api/chat','/api/control'):self.send_error(404);return
        origin=self.headers.get('Origin')
        if origin and origin!='http://'+self.headers.get('Host',''):
            self.respond(dict(error='请从本地对话窗口发送'),403);return
        try:
            size=int(self.headers.get('Content-Length','0'))
            if not 0<size<128*1024:raise ValueError('消息大小不正确')
            body=json.loads(self.rfile.read(size))
            if self.path=='/api/control':
                action=body.get('action')
                if action=='pause':(BASE/'PAUSE').write_text('User paused from Grok console',encoding='utf-8')
                elif action=='resume':
                    (BASE/'PAUSE').unlink(missing_ok=True)
                    subprocess.Popen(['powershell.exe','-NoProfile','-Command','Start-ScheduledTask -TaskName SgsGrokBuildSupervisor'],creationflags=subprocess.CREATE_NO_WINDOW,stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL)
                else:raise ValueError('未知操作')
            elif body.get('mode')=='develop':chat.develop(body.get('text'))
            else:chat.send(body.get('text'),body.get('forward') is True)
            self.respond(chat.status())
        except (ValueError,TypeError,AttributeError) as error:self.respond(dict(error=str(error)),400)

if __name__=='__main__':
    ThreadingHTTPServer(('127.0.0.1',8795),Handler).serve_forever()
