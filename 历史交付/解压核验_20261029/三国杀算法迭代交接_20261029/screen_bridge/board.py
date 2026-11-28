"""Visible portrait health and relationship badges; no hidden-card inference."""
import cv2
import numpy as np


PORTRAITS={
    'TOP':{'hp':[169,192,178,249],'badge':[248,110,268,133],'target':[218,180]},
    'LEFT':{'hp':[27,390,36,445],'badge':[104,305,125,329],'target':[78,375]},
    'RIGHT':{'hp':[314,390,323,445],'badge':[393,305,414,329],'target':[360,375]},
    'SELF':{'hp':[314,698,323,748],'badge':None,'target':[361,673]},
}


def read_board(image):
    hsv=cv2.cvtColor(image,cv2.COLOR_BGR2HSV);result={}
    for role,spec in PORTRAITS.items():
        x1,y1,x2,y2=spec['hp'];a=hsv[y1:y2,x1:x2]
        live=(a[:,:,0]>=65)&(a[:,:,0]<=80)&(a[:,:,1]>120)&(a[:,:,2]>140)
        if role=='SELF':
            live|=(a[:,:,0]>=17)&(a[:,:,0]<=28)&(a[:,:,1]>150)&(a[:,:,2]>185)
        active=np.sum(live,axis=1)>=2
        runs=[];start=None
        for y,value in enumerate(list(active)+[False]):
            if value and start is None:start=y
            if not value and start is not None:
                if 3<=y-start<=14:runs.append((start,y))
                start=None
        hp=len(runs) if runs else None
        relationship='SELF' if role=='SELF' else 'UNKNOWN'
        if spec['badge']:
            x1,y1,x2,y2=spec['badge'];a=hsv[y1:y2,x1:x2]
            red=np.sum((a[:,:,1]>100)&(a[:,:,2]>100)&((a[:,:,0]<12)|(a[:,:,0]>168)))
            blue=np.sum((a[:,:,1]>100)&(a[:,:,2]>100)&(a[:,:,0]>90)&(a[:,:,0]<125))
            if max(red,blue)>35 and abs(int(red)-int(blue))>20:relationship='ALLY' if blue>red else 'ENEMY'
        result[role]={'hp':hp,'relationship':relationship,'target':spec['target']}
    return result
