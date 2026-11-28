"""Compile explicitly annotated visible card glyphs; no strategic labels."""
import json
from pathlib import Path
import sys
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
import cv2
import numpy as np
from screen_bridge.cards import reading_gray,glyph_mask,rank_mask

ROOT=Path(__file__).resolve().parents[1]
PROFILE=ROOT/'screen_bridge/profiles/wechat_431'


def main():
    labels=json.loads((PROFILE/'card_labels.json').read_text(encoding='utf-8'))
    glyphs={};ranks={};suits={}
    for source in labels['sources']:
        image=cv2.imdecode(np.frombuffer((ROOT/source['image']).read_bytes(),np.uint8),cv2.IMREAD_COLOR)
        gray=reading_gray(image)
        for card in source['cards']:
            x,y=card['left'],card['top']
            for i,ch in enumerate(card['name']):
                top=690+round(i*13.5)
                mask=glyph_mask(gray[top:top+15,x+5:x+21])
                if mask is not None:glyphs.setdefault(ch,[]).append(mask)
            text={1:'A',11:'J',12:'Q',13:'K'}.get(card['rank'],str(card['rank']))
            mask=rank_mask(gray,x,y)
            if mask is not None:ranks.setdefault(text,[]).append(mask)
            for offset in (19,20,21,22):
                mask=glyph_mask(gray[y+offset:y+offset+16,x+5:x+22])
                if mask is not None:suits.setdefault(card['suit'],[]).append(mask)
    for name,bank in [('glyphs',glyphs),('ranks',ranks),('suits',suits)]:
        temporary=PROFILE/(name+'.next.npz')
        np.savez_compressed(temporary,**{key:np.stack(value) for key,value in bank.items()})
        temporary.replace(PROFILE/(name+'.npz'))
    print('已编译人工转录的截图字形；不代表独立识别准确率。')

if __name__=='__main__':main()
