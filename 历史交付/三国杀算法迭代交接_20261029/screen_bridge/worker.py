"""Persistent offline screen-analysis worker. All input is PNG/JSON, no UI input."""
from datetime import datetime,timezone
import hashlib
import json
import re
from pathlib import Path
import sys
import time

import cv2
import numpy as np

from decision_engine.offline_guard import no_network
from .cards import read_hand,atlas,rank_atlas
from .board import read_board
from .recognition import recognize,read_image
from .local_ocr import recognize_regions,INTERFACE_REGIONS
from .state_sync import ScreenStateSync
from .ui_policy import UiPilot

ROOT=Path(__file__).resolve().parents[1]
PROFILE=ROOT/'screen_bridge/profiles/wechat_431/profile.json'


def controls_from_templates(gray):
    profile=json.loads(PROFILE.read_text(encoding='utf-8'));controls=[]
    for spec in profile['templates']:
        if spec['role']!='button':continue
        template,_=read_image(PROFILE.parent/spec['file']);x1,y1,x2,y2=spec['search_rect']
        scores=cv2.matchTemplate(gray[y1:y2,x1:x2],template,cv2.TM_CCOEFF_NORMED)
        _,score,_,point=cv2.minMaxLoc(scores)
        if score>=spec.get('threshold',.94):
            controls.append({'id':spec['id'],'label_zh':spec['label_zh'],
                             'center':[round(x1+point[0]+template.shape[1]/2),round(y1+point[1]+template.shape[0]/2)],
                             'score':round(float(score),4)})
    return controls


class ScreenWorker:
    def __init__(self,output):
        self.output=Path(output);self.output.mkdir(parents=True,exist_ok=True)
        self.pilot=UiPilot();self.own_max_hp=None;self.ocr_cache={};self.frame_number=0
        self.sync=ScreenStateSync('wechat-human-pilot-'+datetime.now().strftime('%Y%m%d_%H%M%S'),'P3')
        self.bank_revision=None
        atlas();rank_atlas()

    def analyze(self,path):
        started=time.perf_counter();path=Path(path);data=path.read_bytes()
        revision=tuple((PROFILE.parent/name).stat().st_mtime_ns for name in ('glyphs.npz','ranks.npz','suits.npz'))
        if self.bank_revision!=revision:
            atlas.cache_clear();rank_atlas.cache_clear();self.bank_revision=revision
        image=cv2.imdecode(np.frombuffer(data,np.uint8),cv2.IMREAD_COLOR)
        if image is None or image.shape[:2]!=(788,431):
            return {'ok':False,'plan':{'kind':'WAIT','reason_zh':'窗口尺寸改变或图像无效，停止输入'}}
        gray=cv2.cvtColor(image,cv2.COLOR_BGR2GRAY)
        frame=recognize(path,PROFILE);frame['controls']=controls_from_templates(gray)
        frame['hand']=[];frame['board']={};frame['hand_complete']=False
        self.frame_number+=1;frame['number']=self.frame_number
        combat=frame['stage'] in ('MULLIGAN','DISCARD_SELECTION','DEAD_SPECTATING')
        # Only the bottom hand panel can establish a combat observation. A room
        # or result screen never becomes a hand because an image has dark edges.
        if frame['stage'] not in ('HUMAN_ROOM','MATCH_RESULT'):
            cards=read_hand(image,PROFILE)
            if cards:
                combat=True;frame['hand']=cards;frame['board']=read_board(image)
                frame['hand_complete']=all(card['status']=='RECOGNIZED' for card in cards)
                for card in cards:
                    x,y=card['left'],card['top'];a=image[max(0,y-1):y+4,x+5:x+23].astype(np.int16)
                    card['selected']=bool(np.sum((a[:,:,0]>a[:,:,2]+40)&(a[:,:,1]>100))>12)
        if combat and frame['stage']!='MULLIGAN':
            cache_key=hashlib.sha256((gray[495:575,90:365]//16).tobytes()).hexdigest()
            if cache_key not in self.ocr_cache:
                raw=recognize_regions(image,{key:value for key,value in INTERFACE_REGIONS.items() if key!='own_seat'})
                self.ocr_cache[cache_key]={key:value['compact_text'] for key,value in raw.items()}
            texts=self.ocr_cache[cache_key];frame['ocr']=texts;frame['prompt']=texts.get('prompt','')
            for key,point in [('left_button',[157,517]),('right_button',[272,517])]:
                text=texts.get(key,'')
                if text in ('出牌','结束','结束出牌','弃牌','确定','取消','不发动') and not any(c['label_zh']==text for c in frame['controls']):
                    frame['controls'].append({'id':key,'label_zh':text,'center':point,'source':'LOCAL_WINDOWS_OCR'})
            compact=frame['prompt']
            discard=re.search(r'弃牌([0-9]+)张',compact)
            if discard:frame['discard_count']=int(discard.group(1));frame['stage']='DISCARD_SELECTION'
            if any(word in compact for word in ('请出','打出','打H','打州','响应')):
                requested=[name for name in ('闪','杀','桃','酒','无懈可击') if name in compact]
                if '杀' in requested:requested=['杀','火杀','雷杀']
                if requested:frame['requested_response']=requested
        if frame['stage']=='MULLIGAN' and frame.get('board',{}).get('SELF',{}).get('hp'):
            self.own_max_hp=frame['board']['SELF']['hp']
        frame['own_max_hp']=self.own_max_hp
        if combat and frame['hand']:
            player_map={'TOP':'P1','LEFT':'P2','SELF':'P3','RIGHT':'P4'}
            observed={player_map[role]:{'hp':p['hp'],'max_hp':self.own_max_hp if role=='SELF' else None,
                                      'team':0 if p['relationship'] in ('SELF','ALLY') else 1 if p['relationship']=='ENEMY' else None,
                                      'alive':None,'general_id':None,'equipment':None,'judge_zone':None}
                      for role,p in frame['board'].items()}
            raw={'observed_at':frame['observed_at'],'source_sha256':frame['source_sha256'],'hand':frame['hand'],
                 'hand_count':len(frame['hand']) if frame['hand_complete'] else None,'players':observed,
                 'current_phase':'PLAY' if any(c['label_zh'] in ('结束','结束出牌') for c in frame['controls']) else None,
                 'current_turn_player':'P3' if any(c['label_zh'] in ('结束','结束出牌') for c in frame['controls']) else None}
            frame['state_sync']=self.sync.ingest(raw)
        frame['plan']=self.pilot.plan(frame);frame['analysis_ms']=round((time.perf_counter()-started)*1000,3)
        frame['confirmed_material_uses']=self.pilot.confirmed_uses
        frame['click_executed']=False;frame['model_api_calls']=0
        with (self.output/'observations.jsonl').open('a',encoding='utf-8') as file:
            file.write(json.dumps(frame,ensure_ascii=False)+'\n')
        (self.output/'latest.json').write_text(json.dumps(frame,ensure_ascii=False,indent=2),encoding='utf-8')
        return {'ok':True,'stage':frame['stage'],'source':str(path),'observed_at':frame['observed_at'],
                'hand':[c.get('name') for c in frame['hand']], 'controls':frame['controls'],
                'analysis_ms':frame['analysis_ms'],'confirmed_material_uses':self.pilot.confirmed_uses,
                'plan':frame['plan'],'prompt':frame.get('prompt','')}


def main():
    output=sys.argv[1]
    with no_network() as audit:
        worker=ScreenWorker(output)
        print(json.dumps({'ready':True,'network':audit}),flush=True)
        for line in sys.stdin:
            request={}
            try:
                request=json.loads(line)
                if request.get('operation')=='stop':break
                if request.get('operation')=='reload':
                    atlas.cache_clear();rank_atlas.cache_clear();atlas();rank_atlas()
                    print(json.dumps({'ok':True,'id':request.get('id')}),flush=True)
                    continue
                result=worker.analyze(request['path']);result['id']=request.get('id')
            except Exception as error:result={'ok':False,'error':str(error),'id':request.get('id')}
            print(json.dumps(result),flush=True)


if __name__=='__main__':main()
