from sgs_core.paths import PROJECT_ROOT  # noqa: E402
"""Loopback-only journal viewer. All recognition and storage remain on this PC."""
import argparse
from datetime import datetime
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
from pathlib import Path
import secrets
import webbrowser
from urllib.parse import urlsplit, unquote

from .log_collector import LogCollector
from .journal import stamp

ROOT=PROJECT_ROOT
WEB=Path(__file__).with_name('journal_web')


def create_server(collector, port=8765):
    token=secrets.token_urlsafe(24)
    class Handler(BaseHTTPRequestHandler):
        def log_message(self,*args):pass

        def respond(self,value,status=200):
            data=json.dumps(value,ensure_ascii=False).encode('utf-8')
            self.send_response(status);self.send_header('Content-Type','application/json; charset=utf-8')
            self.send_header('Cache-Control','no-store');self.end_headers();self.wfile.write(data)

        def file(self,path,kind):
            data=path.read_bytes();self.send_response(200);self.send_header('Content-Type',kind)
            self.send_header('Cache-Control','no-store');self.send_header('X-Content-Type-Options','nosniff')
            self.end_headers();self.wfile.write(data)

        def do_GET(self):
            path=unquote(urlsplit(self.path).path)
            try:
                if path=='/':
                    data=(WEB/'index.html').read_text(encoding='utf-8').replace('__LOCAL_TOKEN__',token).encode('utf-8')
                    self.send_response(200);self.send_header('Content-Type','text/html; charset=utf-8')
                    self.send_header('Cache-Control','no-store');self.end_headers();self.wfile.write(data)
                elif path=='/state':self.respond(collector.state())
                elif path.startswith('/record/'):
                    self.respond(collector.journal.get(path.removeprefix('/record/')))
                elif path=='/export':
                    self.file(collector.journal.path,'application/x-ndjson; charset=utf-8')
                elif path.startswith('/frames/'):
                    name=path.removeprefix('/frames/')
                    if '/' in name or '\\' in name or not name.endswith('.png'):raise ValueError('无效图片路径')
                    self.file(collector.assets/name,'image/png')
                elif path in ('/app.js','/style.css'):
                    self.file(WEB/path[1:],'text/javascript; charset=utf-8' if path.endswith('.js') else 'text/css; charset=utf-8')
                else:self.respond({'error':'未找到'},404)
            except (KeyError,StopIteration,FileNotFoundError):self.respond({'error':'记录或文件不存在'},404)
            except ValueError as error:self.respond({'error':str(error)},400)

        def do_POST(self):
            if self.headers.get('X-Local-Token')!=token:return self.respond({'error':'仅允许本地查看器操作'},403)
            try:
                length=int(self.headers.get('Content-Length','0'))
                if not 0<length<=65536:raise ValueError('请求长度无效')
                value=json.loads(self.rfile.read(length))
                if not isinstance(value,dict):raise ValueError('请求必须是结构化对象')
                path=urlsplit(self.path).path
                if path=='/config':self.respond(collector.configure(value))
                elif path=='/capture':
                    if collector.status['input_mode']!='LIVE_WINDOW':raise ValueError('导入核验会话不能切换为实时采集')
                    if not isinstance(value.get('enabled'),bool):raise ValueError('采集开关无效')
                    collector.enabled=value['enabled'];self.respond({'enabled':collector.enabled})
                elif path=='/reprocess':
                    if not collector.latest_path:raise ValueError('暂无截图')
                    self.respond(collector.process_image(collector.latest_path))
                elif path=='/review':self.respond(collector.journal.review(value['record_id'],value['verdict'],value.get('expected_text','')))
                elif path=='/quit':
                    from threading import Thread
                    self.respond({'stopping':True});Thread(target=self.server.shutdown,daemon=True).start()
                else:self.respond({'error':'不存在此操作'},404)
            except (ValueError,KeyError) as error:self.respond({'error':str(error)},400)
    return ThreadingHTTPServer(('127.0.0.1',port),Handler)


def main():
    parser=argparse.ArgumentParser(description='三国杀本地只读日志采集与四人状态核验，不调用外部服务')
    parser.add_argument('--session',type=Path)
    parser.add_argument('--port',type=int,default=8765)
    parser.add_argument('--image',type=Path,help='导入本地截图核验，关闭实时采集')
    parser.add_argument('--text-log',type=Path,help='复用已有原生日志作离线回放，明确标记非实机采集')
    parser.add_argument('--rect',nargs=4,type=int,help='日志正文区域 x1 y1 x2 y2')
    parser.add_argument('--open',action='store_true',help='打开本机查看器')
    args=parser.parse_args()
    if args.image and args.text_log:parser.error('--image 与 --text-log 不能同时使用')
    session=args.session or ROOT/'对局记录'/('本地日志采集_'+datetime.now().strftime('%Y%m%d_%H%M%S'))
    from 决策引擎.offline_guard import no_network
    with no_network() as network:
        collector=LogCollector(session,live=not bool(args.image or args.text_log))
        if args.rect:collector.configure({'log_rect':args.rect})
        if args.image:collector.process_image(args.image)
        if args.text_log:
            from .log_events import parse_observed
            from .journal import SLOTS
            lines=[line for line in args.text_log.read_text(encoding='utf-8-sig').splitlines() if line.strip()]
            names=[]
            for line in lines:
                payload=parse_observed(line).payload
                for key in ('player','target','victim'):
                    if payload.get(key) and payload[key] not in names:names.append(payload[key])
            if not collector.journal.records:
                collector.configure({'roster':{slot:{'general_name':name} for slot,name in zip(SLOTS,names[:4])}})
                collector.journal.ingest([{'text':line} for line in lines],
                    {'captured_at':stamp(),'screenshot':None,'source_file':str(args.text_log.resolve()),
                     'engine':'IMPORTED_EXISTING_NATIVE_TEXT','screen_positions_confirmed':False})
            collector.status.update(input_mode='IMPORTED_TEXT_LOG',message='已有文本日志回放；不是实机截图识别')
        server=create_server(collector,args.port);collector.start()
        url=f'http://127.0.0.1:{server.server_port}/'
        (collector.root/'运行信息.json').write_text(json.dumps({'url':url,'started_at':stamp(),'external_api_calls':0,
            'automatic_play_enabled':False},ensure_ascii=False,indent=2),encoding='utf-8')
        print(url,flush=True)
        if args.open:webbrowser.open(url)
        try:server.serve_forever(poll_interval=.3)
        except KeyboardInterrupt:pass
        finally:
            collector.close();server.server_close()
            (collector.root/'网络审计.json').write_text(json.dumps(network,ensure_ascii=False,indent=2),encoding='utf-8')


if __name__=='__main__':main()
