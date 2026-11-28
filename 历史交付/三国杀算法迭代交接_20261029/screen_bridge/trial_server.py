"""Local video -> candidate observations -> corrected snapshot -> basic advice.

Only binds localhost. No system capture, native input, provider, or uploads.
"""
from __future__ import annotations
import argparse
from datetime import datetime
import hashlib
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import math
import os
from pathlib import Path
import re
import threading
import subprocess
import time
from urllib.parse import parse_qs, urlparse
from uuid import uuid4

import cv2

from .trial_advisor import ROOT, SUPPORTED, advise


def work_ui_revision():
    return hashlib.sha256((Path(__file__).parent/'pipeline_web/work.html').read_bytes()).hexdigest()[:12]


class Trial:
    def __init__(self, output=None):
        self.output = Path(output or ROOT/'模拟日志/录像试用').resolve()
        self.output.mkdir(parents=True,exist_ok=True)
        self.frames = {}
        self.lock = threading.RLock()
        from .timeline_service import TimelineService
        self.timeline = TimelineService()
        self.paths, self.videos = {}, []
        for index,path in enumerate(sorted((ROOT/'video').glob('*.mp4')),1):
            key = f'V{index:02d}'
            cap = cv2.VideoCapture(str(path))
            width,height = int(cap.get(cv2.CAP_PROP_FRAME_WIDTH)),int(cap.get(cv2.CAP_PROP_FRAME_HEIGHT))
            fps,count = cap.get(cv2.CAP_PROP_FPS),cap.get(cv2.CAP_PROP_FRAME_COUNT)
            cap.release()
            self.paths[key] = path
            self.videos.append(dict(id=key,name=path.name,width=width,height=height,
                duration=count/fps if fps else 0,supported_layout=key=='V01' and (width,height)==(432,960)))
        self.hashes = {}

    def catalog(self):
        from world_model.card_models import registry
        index = json.loads((ROOT/'模型/角色索引.json').read_text(encoding='utf-8'))
        return dict(videos=self.videos,cards=[{'name':n} for n in registry()],
            generals=[dict(id=r['template_id'],name=r['name'],
                executable=r.get('execution_status')=='EXECUTABLE') for r in index['characters']],
            supported_cards=SUPPORTED,mode='CONDITIONAL_BASIC_CARD_ADVICE')

    def frame(self, video_id, seconds):
        if video_id not in self.paths:
            raise ValueError('录像不存在，请从列表选择')
        if type(seconds) not in (float,int) or not math.isfinite(seconds) or seconds < 0:
            raise ValueError('定位时间必须是有效的非负秒数')
        info = next(v for v in self.videos if v['id']==video_id)
        if seconds >= info['duration']:
            raise ValueError('定位时间超出录像长度')
        path = self.paths[video_id]
        cap = cv2.VideoCapture(str(path))
        try:
            cap.set(cv2.CAP_PROP_POS_MSEC,seconds*1000)
            ok,pixels = cap.read()
            actual = cap.get(cv2.CAP_PROP_POS_MSEC)/1000
            frame_index = max(0,int(cap.get(cv2.CAP_PROP_POS_FRAMES))-1)
        finally:
            cap.release()
        if not ok:
            raise ValueError('当前帧解码失败，请换一个时间点')
        key = uuid4().hex
        image = self.output/(key+'.jpg')
        encoded_ok, encoded = cv2.imencode('.jpg', pixels)
        if not encoded_ok:
            raise ValueError('当前帧保存失败')
        image.write_bytes(encoded.tobytes())
        stat = path.stat()
        fingerprint = (str(path),stat.st_size,stat.st_mtime_ns)
        if fingerprint not in self.hashes:
            digest = hashlib.sha256()
            with path.open('rb') as stream:
                for block in iter(lambda:stream.read(1024*1024),b''):
                    digest.update(block)
            self.hashes[fingerprint] = digest.hexdigest()
        provenance = dict(source='USER_PROVIDED_LOCAL_VIDEO',video_id=video_id,video_path=str(path),
            video_sha256=self.hashes[fingerprint],requested_seconds=seconds,actual_seconds=actual,
            decoded_frame_index=frame_index,timestamp_kind='DECODER_REPORTED_SEEK_APPROXIMATE',
            image_path=str(image),image_sha256=hashlib.sha256(image.read_bytes()).hexdigest(),
            source_stat=[stat.st_size,stat.st_mtime_ns],model_api_calls=0)
        observations,warnings = [], ['自动读取只是候选；请对照当前截图逐项核对。时间为解码器报告的近似定位时间。']
        if info['supported_layout']:
            try:
                from .pipeline_contracts import Frame
                from .video_source import DecodedFrame
                from .vision_backends.recording_layout import RecordingHandBackend,v01_layout
                layout = v01_layout()
                f = Frame(session_id='trial:'+video_id,frame_id=key,source='VIDEO',
                    pts_ns=max(0,round(actual*1_000_000_000)),window_id='manual-review',
                    layout_version=layout.version,image_ref=str(image),width=pixels.shape[1],height=pixels.shape[0])
                for row in RecordingHandBackend(owner='P1').observe(DecodedFrame(f,pixels),layout):
                    face = dict(row.visible_fields.get('face',{}))
                    observations.append(dict(name=face.get('name'),suit=face.get('suit'),rank=face.get('rank'),
                        status=row.status,bbox=list(row.bbox)))
            except Exception as exc:
                warnings.append('手牌候选读取失败，可直接手动填写：'+str(exc))
        else:
            warnings.append('这段录像尚未校准自动手牌读取，请手动填写；不会拉伸套用V01标定。')
        players = [dict(id=f'P{i}',label=label,general_id='',hp=None,max_hp=None,
            hand_count=None,team=None,in_range=False,equipment=[])
            for i,label in enumerate(('自己','上方','左侧','右侧'),1)]
        response = dict(frame_key=key,video_id=video_id,requested_seconds=seconds,actual_seconds=actual,
            image_url='/frame?id='+key,observations=observations,players=players,warnings=warnings)
        with self.lock:
            self.frames[key] = dict(provenance=provenance,response=response)
            while len(self.frames)>64:
                self.frames.pop(next(iter(self.frames)))
        (self.output/(key+'.frame.json')).write_text(json.dumps(dict(response=response,provenance=provenance),
            ensure_ascii=False,indent=2),encoding='utf-8')
        return response

    def recommend(self, body):
        key = body.get('frame_key')
        with self.lock:
            entry = self.frames.get(key)
        if entry is None:
            raise ValueError('当前帧已失效，请重新读取画面后核对')
        source = Path(entry['provenance']['video_path'])
        stat = source.stat()
        if [stat.st_size,stat.st_mtime_ns] != entry['provenance']['source_stat']:
            raise ValueError('源录像已变化，请重新读取画面')
        result = advise(body)
        result['provenance'] = dict(entry['provenance'],manual_confirmed=True,
            manual_correction_source='USER_EDITED_SNAPSHOT',recorded_at=datetime.now().astimezone().isoformat())
        path = self.output/(key+'.advice-'+uuid4().hex[:8]+'.json')
        result['saved_path'] = str(path)
        path.write_text(json.dumps(result,ensure_ascii=False,indent=2),encoding='utf-8')
        return result

    def work(self):
        from .development_status import dashboard
        result=dashboard(ROOT/'docs/协作/grokbuild')
        result['ui_revision']=work_ui_revision()
        return result



def handler(trial):
    class Handler(BaseHTTPRequestHandler):
        def log_message(self, fmt, *args):
            pass

        def json_response(self, body, code=200):
            data = json.dumps(body,ensure_ascii=False).encode('utf-8')
            self.send_response(code)
            self.send_header('Content-Type','application/json; charset=utf-8')
            self.send_header('Cache-Control','no-store')
            self.send_header('Content-Length',str(len(data)))
            self.end_headers(); self.wfile.write(data)

        def serve_file(self,path,mime,range_enabled=False):
            size = path.stat().st_size
            start,end,status = 0,size-1,200
            value = self.headers.get('Range') if range_enabled else None
            if value:
                match = re.fullmatch(r'bytes=(\d*)-(\d*)',value)
                if not match or not any(match.groups()):
                    self.send_error(416);return
                lo,hi = match.groups()
                if not lo:
                    start = max(0,size-int(hi))
                else:
                    start = int(lo);end = min(size-1,int(hi)) if hi else size-1
                if start> end or start>=size:
                    self.send_response(416);self.send_header('Content-Range',f'bytes */{size}')
                    self.end_headers();return
                status = 206
            self.send_response(status)
            self.send_header('Content-Type',mime)
            self.send_header('Cache-Control','no-store')
            self.send_header('X-Content-Type-Options','nosniff')
            self.send_header('Content-Length',str(end-start+1))
            if range_enabled:self.send_header('Accept-Ranges','bytes')
            if status==206:self.send_header('Content-Range',f'bytes {start}-{end}/{size}')
            self.end_headers()
            try:
                with path.open('rb') as stream:
                    stream.seek(start);remaining=end-start+1
                    while remaining:
                        chunk=stream.read(min(256*1024,remaining))
                        if not chunk:break
                        self.wfile.write(chunk);remaining-=len(chunk)
            except (BrokenPipeError,ConnectionResetError,ConnectionAbortedError):
                pass

        def do_GET(self):
            target = urlparse(self.path);query=parse_qs(target.query)
            key = query.get('id',[''])[0]
            if target.path=='/api/health':self.json_response({'app':'sgs-video-trial','version':1})
            elif target.path=='/favicon.ico':
                self.send_response(204);self.end_headers()
            elif target.path=='/api/catalog':self.json_response(trial.catalog())
            elif target.path=='/api/work':self.json_response(trial.work())
            elif target.path=='/api/timeline':
                try:self.json_response(trial.timeline.load(query.get('video_id',['V01'])[0]))
                except (ValueError,OSError,KeyError) as exc:self.json_response({'error':str(exc)},400)
            elif target.path=='/timeline':
                page=Path(__file__).parent/'pipeline_web/timeline.html'
                if page.exists():self.serve_file(page,'text/html; charset=utf-8')
                else:self.json_response({'status':'WAITING_UI','message':'Grok正在制作真实录像时间线页面'})
            elif target.path=='/work':
                page=(Path(__file__).parent/'pipeline_web/work.html').read_text(encoding='utf-8')
                page=page.replace('<title>','<meta name="ui-revision" content="'+work_ui_revision()+'"><title>',1)
                raw=page.encode('utf-8');self.send_response(200)
                self.send_header('Content-Type','text/html; charset=utf-8')
                self.send_header('Cache-Control','no-store');self.send_header('Content-Length',str(len(raw)))
                self.end_headers();self.wfile.write(raw)
            elif target.path=='/':
                page=(Path(__file__).parent/'pipeline_web/trial.html').read_text(encoding='utf-8')
                page=page.replace('<body>','<body><div style="padding:16px;background:#edf7ed;border-bottom:1px solid #b6ceb6;font-size:18px"><a href="/timeline">打开真实录像时间线试用 →</a><small style="display:block;margin-top:6px">播放录像、核对四人状态、查看已复核的体力变化。建议操作区正在接入。</small></div><style>#workStatus{display:block;width:100%;height:300px;border:0;border-bottom:1px solid #cbd9ce}@media(max-width:700px){#workStatus{height:490px}}</style><iframe id="workStatus" title="双方实时工作状态与进度" src="/work"></iframe>',1)
                raw=page.encode('utf-8');self.send_response(200)
                self.send_header('Content-Type','text/html; charset=utf-8')
                self.send_header('Cache-Control','no-store');self.send_header('Content-Length',str(len(raw)))
                self.end_headers();self.wfile.write(raw)
            elif target.path=='/video' and key in trial.paths:self.serve_file(trial.paths[key],'video/mp4',True)
            elif target.path=='/frame' and re.fullmatch('[a-f0-9]{32}',key) and (trial.output/(key+'.jpg')).exists():
                self.serve_file(trial.output/(key+'.jpg'),'image/jpeg')
            else:self.send_error(404)

        def do_POST(self):
            origin = self.headers.get('Origin')
            if origin and origin != 'http://'+self.headers.get('Host',''):
                self.json_response({'error':'只接受当前本地页面的请求'},403);return
            try:
                length=int(self.headers.get('Content-Length','0'))
                if not 0<length<128*1024:raise ValueError('请求大小不正确')
                body=json.loads(self.rfile.read(length))
                if not isinstance(body,dict):raise ValueError('请求必须是JSON对象')
                if self.path=='/api/work/control':
                    pause=ROOT/'docs/协作/grokbuild/PAUSE'
                    if body.get('action')=='pause':pause.write_text('Paused by user from local trial page',encoding='utf-8')
                    elif body.get('action')=='resume':
                        pause.unlink(missing_ok=True)
                        subprocess.run(['powershell.exe','-NoProfile','-Command',
                            'Enable-ScheduledTask -TaskName SgsGrokBuildSupervisor | Out-Null; Start-ScheduledTask -TaskName SgsGrokBuildSupervisor'],
                            capture_output=True,timeout=15,check=True)
                    else:raise ValueError('未知控制动作')
                    result=trial.work()
                elif self.path=='/api/frame':result=trial.frame(body.get('video_id'),body.get('time_seconds'))
                elif self.path=='/api/timeline/correct':result=trial.timeline.correct(body)
                elif self.path=='/api/timeline/recommend':result=trial.timeline.recommend(body)
                elif self.path=='/api/recommend':result=trial.recommend(body)
                else:self.send_error(404);return
                self.json_response(result)
            except (ValueError,TypeError,KeyError,OSError) as exc:self.json_response({'error':str(exc)},400)
            except Exception as exc:self.json_response({'error':'本地处理失败：'+type(exc).__name__+': '+str(exc)},500)
    return Handler


def main():
    parser=argparse.ArgumentParser(description='本地录像纠正与条件性基础牌建议试用')
    parser.add_argument('--port',type=int,default=8787)
    args=parser.parse_args()
    server=ThreadingHTTPServer(('127.0.0.1',args.port),handler(Trial()))
    print(f'http://127.0.0.1:{args.port}',flush=True)
    server.serve_forever()


if __name__=='__main__':main()
