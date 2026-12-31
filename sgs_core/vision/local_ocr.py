from sgs_core.paths import PROJECT_ROOT  # noqa: E402
"""Windows built-in offline OCR, used for interface text, never a model service.

The in-process WinRT engine is ~30x faster than spawning PowerShell per call
(about 10-30 ms per region instead of 2-4 s), which is what keeps the live
frame rate usable. The PowerShell helper stays as a fallback.
"""
import asyncio
import copy
import hashlib
import json
from pathlib import Path
import subprocess
import tempfile
import threading

import cv2
import numpy as np

ROOT=PROJECT_ROOT
_ENGINE=[None]
_OCR_FAILED=[False]
# OCR 结果是“像素 → 文字”的纯函数：同一块区域像素没变就没必要再跑一次引擎。
# read_prompt_evidence 每帧都会读提示区，未变化时这一步原本要白烧 ~40ms。
_RESULT_CACHE={}
_RESULT_CACHE_LOCK=threading.Lock()
_RESULT_CACHE_MAX=96


def _region_digest(crop):
    return hashlib.sha256(np.ascontiguousarray(crop).tobytes()).digest()


# 缓存 key = (区域名, 原始 rect, 预处理后像素摘要)。
# 预处理（white_text / game_log / dark_text / 放大）已经包含在摘要里，所以同一块区域
# 被不同预处理读多少次都不会串号；反过来，只要预处理后的像素一样，OCR 结果必然一样。
def _cache_get(key, digest):
    with _RESULT_CACHE_LOCK:
        row=_RESULT_CACHE.get((key,digest))
    return copy.deepcopy(row) if row is not None else None


def _cache_put(key, digest, row):
    with _RESULT_CACHE_LOCK:
        if len(_RESULT_CACHE)>=_RESULT_CACHE_MAX:
            _RESULT_CACHE.pop(next(iter(_RESULT_CACHE)))
        _RESULT_CACHE[(key,digest)]=copy.deepcopy(row)


def clear_cache():
    with _RESULT_CACHE_LOCK:
        _RESULT_CACHE.clear()


def _engine():
    if _ENGINE[0] is None and not _OCR_FAILED[0]:
        try:
            from winsdk.windows.globalization import Language
            from winsdk.windows.media.ocr import OcrEngine
            _ENGINE[0]=(OcrEngine.try_create_from_language(Language('zh-Hans-CN'))
                        or OcrEngine.try_create_from_user_profile_languages())
        except Exception:
            _OCR_FAILED[0]=True
        if _ENGINE[0] is None:_OCR_FAILED[0]=True
    return _ENGINE[0]


def preload():
    """Load the WinRT OCR engine at startup instead of on the first frame."""
    _engine()


def _bitmap(gray):
    from winsdk.windows.graphics.imaging import (BitmapAlphaMode,BitmapPixelFormat,
                                                 SoftwareBitmap)
    from winsdk.windows.security.cryptography import CryptographicBuffer
    bgra=cv2.cvtColor(gray,cv2.COLOR_GRAY2BGRA)
    buffer=CryptographicBuffer.create_from_byte_array(bgra.tobytes())
    return SoftwareBitmap.create_copy_from_buffer(buffer,BitmapPixelFormat.BGRA8,
                                                  int(bgra.shape[1]),int(bgra.shape[0]),
                                                  BitmapAlphaMode.PREMULTIPLIED)


def _winsdk_regions(crops):
    engine=_engine()
    bitmaps={key:_bitmap(crop) for key,crop in crops.items()}

    async def recognize():
        rows={}
        for key,bitmap in bitmaps.items():
            result=await engine.recognize_async(bitmap)
            lines=[];text=[]
            for line in result.lines:
                words=[]
                for word in line.words:
                    box=word.bounding_rect
                    words.append({'text':word.text,'x':float(box.x),'y':float(box.y),
                                  'width':float(box.width),'height':float(box.height)})
                lines.append({'text':line.text,'words':words})
                text.append(line.text)
            rows[key]={'id':key,'text':' '.join(text),'lines':lines,
                       'engine':'WINDOWS_LOCAL_OCR_INPROCESS','model_api_calls':0}
        return rows

    return asyncio.run(recognize())


def _prepare(crop,spec):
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
    elif spec.get('dark_text'):
        gray=cv2.cvtColor(crop,cv2.COLOR_BGR2GRAY) if crop.ndim==3 else crop
        crop=np.where(gray<120,0,255).astype(np.uint8)
    elif crop.ndim==3:crop=cv2.cvtColor(crop,cv2.COLOR_BGR2GRAY)
    scale=min(4,1500/max(crop.shape[:2]));scale=max(1,scale)
    crop=cv2.resize(crop,None,fx=scale,fy=scale,interpolation=cv2.INTER_CUBIC)
    return cv2.copyMakeBorder(crop,16,16,16,16,cv2.BORDER_CONSTANT,value=255),scale


def _powershell_regions(image,regions,prepared):
    with tempfile.TemporaryDirectory(prefix='sgs-local-ocr-') as directory:
        directory=Path(directory);jobs=[]
        for key,spec in regions.items():
            crop,scale=prepared[key]
            path=directory/(key+'.png');path.write_bytes(cv2.imencode('.png',crop)[1].tobytes())
            jobs.append({'id':key,'path':str(path),'scale':scale,'origin':list(spec['rect'][:2])})
        path=directory/'jobs.json';path.write_text(json.dumps(jobs),encoding='utf-8')
        result=subprocess.run(['powershell','-NoProfile','-ExecutionPolicy','Bypass','-File',
                               str(ROOT/'脚本/windows_local_ocr.ps1'),'-InputJson',str(path)],
                              capture_output=True,encoding='utf-8',timeout=15)
        if result.returncode:raise RuntimeError('local_ocr_failed: '+result.stderr[-500:])
        rows=json.loads(result.stdout)
        by_id={job['id']:job for job in jobs}
        for row in rows:
            job=by_id[row['id']]
            for line in row['lines']:
                for word in line['words']:
                    word['x']=job['origin'][0]+(word['x']-16)/job['scale']
                    word['y']=job['origin'][1]+(word['y']-16)/job['scale']
                    word['width']/=job['scale'];word['height']/=job['scale']
            row['region']=regions[row['id']]['rect']
            row['engine']='WINDOWS_LOCAL_OCR_POWERSHELL'
        return {row['id']:{**row,'compact_text':''.join(row['text'].split())} for row in rows}


def recognize_regions(image,regions):
    prepared={}
    digests={}
    for key,spec in regions.items():
        x1,y1,x2,y2=spec['rect'];crop=image[y1:y2,x1:x2]
        if crop.size==0:raise ValueError('empty_ocr_region')
        prepared[key]=_prepare(crop,spec)
        digests[key]=(tuple(int(value) for value in spec['rect']),
                      _region_digest(prepared[key][0]))
    result={}
    missing={}
    for key in regions:
        cached=_cache_get(key,digests[key])
        if cached is not None:
            result[key]=cached
        else:
            missing[key]=regions[key]
    if not missing:
        return result
    rows=_recognize_prepared(image,missing,prepared)
    for key,row in rows.items():
        _cache_put(key,digests[key],row)
        result[key]=row
    return result


def _recognize_prepared(image,regions,prepared):
    if _engine() is not None:
        try:
            rows=_winsdk_regions({key:crop for key,(crop,scale) in prepared.items()
                                  if key in regions})
            result={}
            for key,row in rows.items():
                spec=regions[key];scale=prepared[key][1];x1,y1=spec['rect'][:2]
                for line in row['lines']:
                    for word in line['words']:
                        word['x']=x1+(word['x']-16)/scale
                        word['y']=y1+(word['y']-16)/scale
                        word['width']/=scale;word['height']/=scale
                row['region']=spec['rect']
                result[key]={**row,'compact_text':''.join(row['text'].split())}
            return result
        except Exception:
            _OCR_FAILED[0]=True
    return _powershell_regions(image,regions,prepared)


INTERFACE_REGIONS={
    'left_button':{'rect':[114,502,205,530],'white_text':True},
    'right_button':{'rect':[228,502,319,530],'white_text':True},
    'prompt':{'rect':[88,536,368,600]},
    'own_seat':{'rect':[315,762,389,780],'white_text':True},
}

# Used only when template staging is unknown or has no controls. These cover the
# general pick, the centre card-pick prompt, skill titles and the death notice.
EXTRA_REGIONS={
    'general_hint':{'rect':[70,50,360,100],'white_text':True},
    'general_hint2':{'rect':[60,165,370,200],'white_text':True},
    'center_title':{'rect':[120,225,320,258],'white_text':True},
    'center_prompt':{'rect':[50,415,380,452],'white_text':True},
    'play_prompt':{'rect':[100,542,340,566]},
    'play_left_button':{'rect':[98,500,205,532]},
    'play_right_button':{'rect':[215,500,342,532]},
    'play_left_button_dark':{'rect':[98,500,205,532],'dark_text':True},
    'play_right_button_dark':{'rect':[215,500,342,532],'dark_text':True},
    'death_prompt':{'rect':[20,625,410,715],'white_text':True},
    'return_room_btn':{'rect':[150,718,290,765],'white_text':True},
    'room_start_btn':{'rect':[100,690,330,740]},
    'lobby_bar':{'rect':[0,535,431,645]},
    'room_list':{'rect':[0,255,431,640]},
    'mode_list':{'rect':[0,80,431,660],'white_text':True},
    'mode_list_bottom':{'rect':[0,600,431,788],'white_text':True},
    'room_title':{'rect':[0,155,431,225],'white_text':True},
}
