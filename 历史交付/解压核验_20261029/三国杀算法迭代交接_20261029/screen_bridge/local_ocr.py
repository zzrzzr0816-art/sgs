"""Windows built-in offline OCR, used for interface text, never a model service."""
import json
from pathlib import Path
import subprocess
import tempfile

import cv2
import numpy as np
from PIL import Image

ROOT=Path(__file__).resolve().parents[1]


def recognize_regions(image,regions):
    with tempfile.TemporaryDirectory(prefix='sgs-local-ocr-') as directory:
        directory=Path(directory);jobs=[]
        for key,spec in regions.items():
            x1,y1,x2,y2=spec['rect'];crop=image[y1:y2,x1:x2]
            if crop.size==0:raise ValueError('empty_ocr_region')
            if spec.get('white_text'):
                low=crop.min(axis=2);high=crop.max(axis=2)
                mask=(low>165)&((high-low)<100)
                crop=np.where(mask,0,255).astype(np.uint8)
            elif spec.get('game_log'):
                # The native log uses white, orange and red glyphs on a dark panel.
                # Retain all bright/colored ink, rather than erasing red suits.
                colors=crop.astype(np.int16);high=colors.max(axis=2);low=colors.min(axis=2)
                ink=(high>150)&((low>115)|((colors[:,:,2]>155)&(colors[:,:,2]>colors[:,:,0]+20)))
                crop=np.where(ink,0,255).astype(np.uint8)
            elif crop.ndim==3:crop=cv2.cvtColor(crop,cv2.COLOR_BGR2GRAY)
            scale=min(4,1500/max(crop.shape[:2]));scale=max(1,scale)
            crop=cv2.resize(crop,None,fx=scale,fy=scale,interpolation=cv2.INTER_CUBIC)
            crop=cv2.copyMakeBorder(crop,16,16,16,16,cv2.BORDER_CONSTANT,value=255)
            path=directory/(key+'.png');path.write_bytes(cv2.imencode('.png',crop)[1].tobytes())
            jobs.append({'id':key,'path':str(path),'scale':scale,'origin':[x1,y1]})
        path=directory/'jobs.json';path.write_text(json.dumps(jobs),encoding='utf-8')
        result=subprocess.run(['powershell','-NoProfile','-ExecutionPolicy','Bypass','-File',
                               str(ROOT/'scripts/windows_local_ocr.ps1'),'-InputJson',str(path)],
                              capture_output=True,encoding='utf-8',timeout=15)
        if result.returncode:raise RuntimeError('local_ocr_failed: '+result.stderr[-500:])
        rows=json.loads(result.stdout)
        by_id={j['id']:j for j in jobs}
        for row in rows:
            job=by_id[row['id']]
            for line in row['lines']:
                for word in line['words']:
                    word['x']=job['origin'][0]+(word['x']-16)/job['scale']
                    word['y']=job['origin'][1]+(word['y']-16)/job['scale']
                    word['width']/=job['scale'];word['height']/=job['scale']
            row['region']=regions[row['id']]['rect']
        return {r['id']:{**r,'compact_text':''.join(r['text'].split())} for r in rows}


INTERFACE_REGIONS={
    'left_button':{'rect':[114,502,205,530],'white_text':True},
    'right_button':{'rect':[228,502,319,530],'white_text':True},
    'prompt':{'rect':[90,539,365,575],'white_text':True},
    'own_seat':{'rect':[315,762,389,780],'white_text':True},
}
