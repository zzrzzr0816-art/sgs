"""Local read-only capture -> OCR -> immutable journal. No game decision/input code."""
from copy import deepcopy
from datetime import datetime
import hashlib
import json
from pathlib import Path
import shutil
from threading import Event, RLock, Thread
import time

import cv2
import numpy as np

from .journal import Journal, SLOTS, stamp
from .log_events import join_wrapped
from sgs_core.vision.local_ocr import recognize_regions
from .window_capture import WindowCapture


class LogCollector:
    def __init__(self, root, live=True):
        self.root=Path(root).resolve();self.root.mkdir(parents=True,exist_ok=True)
        self.assets=self.root/'frames';self.assets.mkdir(exist_ok=True)
        self.journal=Journal(self.root);self.lock=RLock();self.analysis_lock=RLock();self.stop_event=Event()
        self.config_path=self.root/'config.json'
        self.config={'log_rect':None,'reference_size':None,'roster':{slot:{} for slot in SLOTS},'interval_seconds':1.5}
        if self.config_path.exists():self.config.update(json.loads(self.config_path.read_text(encoding='utf-8')))
        self.journal.set_roster(self.config['roster'])
        self.capture=WindowCapture(self.root/'capture_work');self.enabled=live;self.thread=None
        self.status={'message':'等待游戏窗口置前' if live else '图片核验模式','captured_frames':0,
                     'latest_frame':None,'latest_ocr':None,'last_error':None,'read_only':True,
                     'automatic_play_enabled':False,'model_api_calls':0,'external_api_calls':0}
        self.status['input_mode']='LIVE_WINDOW' if live else 'IMPORTED_IMAGE'
        self.latest_path=None;self.ocr_cache={};self._last_digest=None

    def configure(self, value):
        with self.analysis_lock,self.lock:
            if 'log_rect' in value:
                rect=value['log_rect']
                if rect is not None and (not isinstance(rect,list) or len(rect)!=4 or
                    not all(isinstance(v,int) and 0<=v<=16000 for v in rect) or rect[2]<=rect[0] or rect[3]<=rect[1]):
                    raise ValueError('日志区域无效')
                self.config['log_rect']=rect;self.ocr_cache.clear();self.journal.tracker.previous=[]
                self.config['reference_size']=(self.status.get('latest_frame') or {}).get('size')
                self.journal.start_gap=bool(self.journal.records)
            if 'roster' in value:
                roster=value['roster']
                for slot in SLOTS:
                    name=roster.get(slot,{}).get('general_name','')
                    if not isinstance(name,str) or len(name)>32:raise ValueError('角色名称无效')
                self.journal.set_roster(roster);self.config['roster']=deepcopy(self.journal.roster)
            path=self.config_path.with_suffix('.next.json')
            path.write_text(json.dumps(self.config,ensure_ascii=False,indent=2),encoding='utf-8');path.replace(self.config_path)
            return deepcopy(self.config)

    def process_image(self, path):
        with self.analysis_lock:return self._process_image(path)

    def _process_image(self, path):
        path=Path(path).resolve();data=path.read_bytes();digest=hashlib.sha256(data).hexdigest()
        image=cv2.imdecode(np.frombuffer(data,np.uint8),cv2.IMREAD_COLOR)
        if image is None:raise ValueError('图像无法解码')
        height,width=image.shape[:2]
        name=digest[:24]+'.png';destination=self.assets/name
        if not destination.exists():destination.write_bytes(cv2.imencode('.png',image)[1].tobytes())
        evidence={'frame_id':digest,'screenshot':'/frames/'+name,'source_sha256':digest,
                  'captured_at':datetime.fromtimestamp(path.stat().st_mtime).astimezone().isoformat(),
                  'size':[width,height],'log_rect':deepcopy(self.config['log_rect'])}
        self.latest_path=destination
        with self.lock:
            self.status.update(latest_frame=evidence,captured_frames=self.status['captured_frames']+1,last_error=None)
        rect=self.config['log_rect']
        if not rect:
            self.status['message']='请在查看器框选牌局记录正文区域';return {'added':[],'issues':['LOG_REGION_NOT_SET']}
        reference=self.config.get('reference_size')
        if reference and reference!=[width,height]:raise ValueError('窗口尺寸变化，请重新框选日志区域')
        if not reference:self.config['reference_size']=[width,height]
        x1,y1,x2,y2=rect
        if x2>width or y2>height:raise ValueError('窗口尺寸变化，日志区域超出画面，请重新框选')
        crop=image[y1:y2,x1:x2]
        key=hashlib.sha256(crop.tobytes()).hexdigest()
        if key not in self.ocr_cache:
            ocr=recognize_regions(image,{'game_log':{'rect':rect,'game_log':True}})['game_log']
            if len(self.ocr_cache)>100:self.ocr_cache.clear()
            self.ocr_cache[key]=ocr
        ocr=deepcopy(self.ocr_cache[key]);self.status['latest_ocr']=ocr
        rows=join_wrapped(ocr['lines'])
        # Portraits covered by a log panel are not classified as healthy or alive.
        # Only bare-board observations can use the old calibrated board reader.
        screen={'captured_at':evidence['captured_at'],'players':{slot:{'player_id':slot,'hp':None,
            'equipment':None,'hand_count':None,'general_name':self.config['roster'].get(slot,{}).get('general_name')}
            for slot in SLOTS},'alignment':'CAPTURE_TIME_NOT_EVENT_TIME','occlusion':'NOT_VERIFIED'}
        result=self.journal.ingest(rows,evidence,screen)
        raw={'evidence':evidence,'ocr':ocr,'result':result,'read_only':True,'external_api_calls':0}
        with (self.root/'captures.jsonl').open('a',encoding='utf-8') as file:file.write(json.dumps(raw,ensure_ascii=False)+'\n')
        self.status['message']=f'已识别 {len(rows)} 条可见文字；新增 {len(result["added"])} 条待核验记录'
        self._last_digest=digest
        return result

    def start(self):
        if self.thread:return
        def run():
            try:
                while not self.stop_event.is_set():
                    if self.enabled:
                        try:self.process_image(self.capture.capture())
                        except Exception as error:
                            with self.lock:self.status.update(message=str(error),last_error=type(error).__name__)
                    self.stop_event.wait(self.config['interval_seconds'])
            finally:self.capture.close()
        self.thread=Thread(target=run,name='read-only-game-capture',daemon=True);self.thread.start()

    def state(self):
        with self.lock:
            return {'status':{**deepcopy(self.status),'enabled':self.enabled},'config':deepcopy(self.config),
                    'metrics':self.journal.metrics(),'records':self.journal.summaries(),
                    'session_directory':str(self.root)}

    def close(self):
        self.stop_event.set()
        if self.thread:self.thread.join(timeout=4)
        self.capture.close()
