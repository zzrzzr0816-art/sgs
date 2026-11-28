"""Local bridge tests; mocked upstream, no paid requests or credential logs."""
import importlib.util
from io import BytesIO
import json
from pathlib import Path
import urllib.error

import pytest

ROOT=Path(__file__).resolve().parents[1]
spec=importlib.util.spec_from_file_location('http1_relay',ROOT/'文档资料/协作/grokbuild/http1_relay.py')
r=importlib.util.module_from_spec(spec);spec.loader.exec_module(r)


@pytest.fixture(autouse=True)
def isolated_status(tmp_path,monkeypatch):
    monkeypatch.setattr(r,'STATUS',tmp_path/'relay-status.json')


class Request(r.Handler):
    def __init__(self,body=None):
        raw=json.dumps(body or dict(model='deepseek-v4.1',stream=True,messages=[])).encode()
        self.path='/v1/chat/completions';self.headers={'Authorization':'Bearer TEST_ONLY','Content-Length':str(len(raw))}
        self.rfile=BytesIO(raw);self.wfile=BytesIO();self.status=None;self.sent_headers={}
    def send_response(self,code,*args):self.status=code
    def send_header(self,key,value):self.sent_headers[key]=value
    def end_headers(self):pass
    def send_error(self,code,*args):self.status=code


class Response(BytesIO):
    code=200
    headers={'Content-Type':'text/event-stream'}


def test_forwards_sse_bytes_and_request_once_without_rewriting_model(monkeypatch):
    calls=[];result=dict(id='test',model='deepseek-v4.1',choices=[dict(index=0,
        message=dict(role='assistant',tool_calls=[dict(id='call1',type='function',function=dict(name='read_file',arguments='{"path":"x"}'))]),
        finish_reason='tool_calls')],usage=dict(prompt_tokens=3,completion_tokens=4,total_tokens=7))
    def upstream(request,**kw):
        calls.append(request)
        assert request.get_header('Authorization')=='Bearer TEST_ONLY'
        assert json.loads(request.data)['model']=='deepseek-v4.1'
        assert json.loads(request.data)['stream'] is False
        assert 'stream_options' not in json.loads(request.data)
        return Response(json.dumps(result).encode())
    monkeypatch.setattr(r.urllib.request,'urlopen',upstream)
    req=Request();req.do_POST()
    assert req.status==200 and len(calls)==1
    raw=req.wfile.getvalue();assert raw.endswith(b'data: [DONE]\n\n')
    events=[json.loads(x[6:]) for x in raw.decode().splitlines() if x.startswith('data: {')]
    call=events[0]['choices'][0]['delta']['tool_calls'][0]
    assert call['index']==0 and call['function']['arguments']=='{"path":"x"}'
    assert events[1]['choices'][0]['finish_reason']=='tool_calls'
    assert events[2]['usage']['total_tokens']==7


@pytest.mark.parametrize('setting',[('path','/other'),('origin','http://other'),('auth','')])
def test_rejects_unrelated_paths_web_origins_and_missing_auth_without_upstream(monkeypatch,setting):
    def forbidden(*a,**k):raise AssertionError('Must not call provider')
    monkeypatch.setattr(r.urllib.request,'urlopen',forbidden)
    req=Request()
    if setting[0]=='path':req.path=setting[1]
    elif setting[0]=='origin':req.headers['Origin']=setting[1]
    else:req.headers['Authorization']=setting[1]
    req.do_POST();assert req.status in (401,403)


def test_upstream_http_failure_is_forwarded_without_retry(monkeypatch):
    calls=[]
    def fail(*a,**k):
        calls.append(1)
        raise urllib.error.HTTPError('https://example.invalid',429,'Busy',{},BytesIO(b'{"error":"busy"}'))
    monkeypatch.setattr(r.urllib.request,'urlopen',fail)
    req=Request();req.do_POST()
    assert req.status==429 and len(calls)==1
    assert req.wfile.getvalue()==b'{"error":"busy"}'


def test_transport_error_reports_category_without_credentials_or_payload(monkeypatch):
    def fail(*a,**k):raise TimeoutError('private exception text must not be logged')
    monkeypatch.setattr(r.urllib.request,'urlopen',fail)
    req=Request();req.do_POST()
    text=r.STATUS.read_text(encoding='utf-8');status=json.loads(text)
    assert req.status==504 and status['error_type']=='TimeoutError'
    assert 'TEST_ONLY' not in text and 'private exception' not in text
