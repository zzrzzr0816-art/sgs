"""Offline comparison of public Windows fonts against labelled screen glyphs."""
from pathlib import Path
import sys
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import cv2
import numpy as np
from PIL import Image, ImageDraw, ImageFont

SOURCE = Path('对局记录/识屏试接_20261015/codex-shot-2026-10-15_20-09-11.png')

def normalize(a):
    ink = a < 90
    ys, xs = np.where(ink)
    if len(xs) < 3:
        return np.zeros((24, 24), np.float32)
    a = ink[ys.min():ys.max()+1,xs.min():xs.max()+1].astype(np.float32)
    return cv2.resize(a, (24,24), interpolation=cv2.INTER_AREA)

def main():
    image=np.array(Image.open(SOURCE).convert('L'))
    examples=[]
    for x,name in zip([19,76,133,190],['骅骝','乐不思蜀','雷杀','万箭齐发']):
        for j,ch in enumerate(name):
            y=690+round(j*13.5)
            examples.append((ch,normalize(image[y:y+15,x+3:x+21])))
    fonts=['simkai.ttf','simsun.ttc','simfang.ttf','simhei.ttf','msyh.ttc','Deng.ttf']
    rows=[]
    for name in fonts:
        for size in range(11,19):
            for stroke in (0,1):
                values=[]
                for ch,observed in examples:
                    canvas=Image.new('L',(40,40),255)
                    font=ImageFont.truetype('C:/Windows/Fonts/'+name,size)
                    ImageDraw.Draw(canvas).text((4,2),ch,font=font,fill=0,stroke_width=stroke)
                    glyph=normalize(np.array(canvas))
                    values.append(float(np.mean((observed-glyph)**2)))
                rows.append((round(sum(values)/len(values),4),name,size,stroke))
    print(sorted(rows)[:20])

if __name__=='__main__': main()
