"""Bounded screen pilot: IR-based proposals, with client UI confirmation.

These are explicitly partial UI intents, not the world's canonical legal list.
The client must accept a use before the pilot records any gameplay success.
"""
from collections import Counter
import time

import numpy as np
from decision_engine.play_policy import WEIGHTS
from world_model.card_models import rule_for


def signature(card):return (card.get('name'),card.get('suit'),card.get('rank'))


class UiPilot:
    def __init__(self):
        self.pending=None;self.history=[];self.banned=set();self.turn_active=False
        self.confirmed_uses=0;self.phase_uses=Counter();self.equipment={};self.wine=False

    def plan(self,frame):
        controls={c['id']:c for c in frame['controls']}
        stage=frame['stage'];hand=frame.get('hand',[]);board=frame.get('board',{})
        labels={c['label_zh']:c for c in frame['controls']}
        prompt=frame.get('prompt','')
        def click(control,reason,**data):
            return {'kind':'CLICK','point':control['center'],'reason_zh':reason,
                    'source_sha256':frame['source_sha256'],'legality_authority':'VISIBLE_CLIENT_INTERFACE',
                    'candidate_completeness':'PARTIAL_UI_INTENTS','optimality':'APPROXIMATE_NOT_GLOBAL_OPTIMUM',**data}
        def wait(reason):return {'kind':'WAIT','reason_zh':reason}
        if stage=='MULLIGAN':return click(controls['keep_hand'],'保留初始手牌；不使用换牌资源')
        if stage=='HUMAN_ROOM':return wait('人机好友房已就绪；启动由控制器限定一次')
        if stage=='MATCH_RESULT':return wait('本局已经结束')
        if stage=='DEAD_SPECTATING':return wait('自身阵亡，等待本局结束')
        confirm=labels.get('出牌') or labels.get('确定')
        cancel=labels.get('取消') or labels.get('不发动')
        end=labels.get('结束') or labels.get('结束出牌') or labels.get('弃牌')
        if self.pending:
            pending=self.pending
            current=Counter(signature(c) for c in hand if c.get('name'))
            if frame.get('hand_complete') and current[pending['card_signature']]<pending['before_count']:
                self.confirmed_uses+=1
                self.history.append({'status':'MATERIAL_LEFT_HAND_AFTER_CLIENT_INPUT','name':pending['name'],
                                     'target':pending['target'],'rule_ref':pending['rule_ref']})
                self.phase_uses[pending['name']]+=1
                if pending['slot']:self.equipment[pending['slot']]=pending['name']
                if pending['name']=='酒':self.wine=True
                if pending['name'] in ('杀','火杀','雷杀'):self.wine=False
                self.pending=None
            elif time.monotonic()-pending['started']>5:
                self.banned.add((pending['card_signature'],pending['target']))
                self.history.append({'status':'NO_CONFIRMED_MATERIAL_CHANGE','name':pending['name']})
                self.pending=None
                if cancel:return click(cancel,'未确认出牌成功，取消选择并重新读屏')
                return wait('未确认出牌成功，重新读取界面')
            else:
                if pending['step']=='SELECT_TARGET':
                    pending['step']='CONFIRM'
                    target=board.get(pending['target'])
                    if target:return click({'center':target['target']},'选择已识别的敌方目标',target=pending['target'])
                if pending['step']=='CONFIRM' and confirm:
                    pending['step']='WAIT_ACCEPTANCE'
                    return click(confirm,'请求客户端校验并执行选牌；等待手牌变化确认',card=pending['name'])
                return wait('等待客户端结算或显示确认按钮')
        if stage=='DISCARD_SELECTION':
            own_hp=board.get('SELF',{}).get('hp')
            required=frame.get('discard_count')
            if required is None and isinstance(own_hp,int):required=max(0,len(hand)-own_hp)
            if required is None:return wait('未读准弃牌数量或体力，暂停弃牌')
            selected=[c for c in hand if c.get('selected')]
            if len(selected)==required and confirm:return click(confirm,'已选择界面要求的弃牌数量，确认弃牌')
            def keep(c):
                return {'桃':6,'闪':4,'无懈可击':4,'酒':3}.get(c.get('name'),2)
            if len(selected)>required:
                chosen=max(selected,key=keep)
            else:
                options=[c for c in hand if not c.get('selected')]
                if not options:return wait('弃牌选择与数量不一致')
                chosen=min(options,key=keep)
            return click(chosen,'按保留价值调整弃牌选择',card=chosen.get('name'))
        requested=frame.get('requested_response')
        if requested:
            candidates=[c for c in hand if c.get('name') in requested]
            if candidates:
                chosen=min(candidates,key=lambda c: {'酒':0,'杀':1,'火杀':2,'雷杀':2,'桃':3}.get(c['name'],1))
                return self.select(chosen,None,hand,click,'响应当前界面明确要求的牌')
            if cancel:return click(cancel,'没有识别到当前所需响应牌，放弃本次响应')
            return wait('等待响应界面明确显示放弃按钮')
        if '发动' in prompt and cancel:return click(cancel,'未接入的可选技能明确放弃，保留规则边界')
        active=bool(end)
        if not active:
            if self.turn_active:
                self.phase_uses.clear();self.wine=False;self.banned.clear()
            self.turn_active=False
            return wait('当前不是已识别的主动出牌窗口')
        self.turn_active=True
        if not frame.get('hand_complete'):
            return wait('手牌未全部识别，不把不完整候选当成最大收益结果')
        enemies=[role for role,p in board.items() if p.get('relationship')=='ENEMY']
        preferred=min(enemies,key=lambda role:board[role].get('hp') or 10) if enemies else None
        rows=[]
        for card in hand:
            rule=rule_for(card['name']);ops={e['op'] for e in rule['effects']}
            target=None;score=None;slot=None
            if ops=={'EQUIP'}:
                slot=rule['effects'][0]['slot'];score=1 if slot not in self.equipment else -1
            elif ops=={'DRAW'}:score=sum(e['count'] for e in rule['effects'])*WEIGHTS['draw']-WEIGHTS['card']
            elif ops=={'DAMAGE'}:
                if card['name'] in ('杀','火杀','雷杀') and sum(self.phase_uses[n] for n in ('杀','火杀','雷杀')):
                    continue  # More quota needs a confirmed modifier; do not invent it.
                if rule['target'].get('population')=='OTHER_LIVING':
                    score=WEIGHTS['hp']*sum(1 if p.get('relationship')=='ENEMY' else -1 if p.get('relationship')=='ALLY' else 0
                                          for p in board.values())-WEIGHTS['card']
                elif preferred:
                    target=preferred;score=WEIGHTS['hp']-WEIGHTS['card']+2/max(1,board[target].get('hp') or 4)
            elif ops=={'RECOVER'}:
                hp=board.get('SELF',{}).get('hp');maximum=frame.get('own_max_hp')
                if hp is not None and maximum is not None and hp<maximum:score=WEIGHTS['hp']-WEIGHTS['card']
            elif 'WINE_NEXT_SLASH_BONUS' in ops and not self.wine and not self.phase_uses['酒'] and any(
                    c.get('name') in ('杀','火杀','雷杀') for c in hand):score=WEIGHTS['hp']-2*WEIGHTS['card']
            if score is not None and score>0 and (signature(card),target) not in self.banned:
                rows.append((score,card,target,slot))
        if rows:
            _,card,target,slot=max(rows,key=lambda row:row[0])
            return self.select(card,target,hand,click,'按结构化牌效果比较当前可处理动作',slot)
        return click(end,'当前已处理的动作没有正收益，结束出牌；不是全局最优证明')

    def select(self,card,target,hand,click,reason,slot=None):
        self.pending={'card_signature':signature(card),'name':card['name'],'target':target,
                      'before_count':sum(signature(c)==signature(card) for c in hand),'started':time.monotonic(),
                      'step':'SELECT_TARGET' if target else 'CONFIRM','rule_ref':rule_for(card['name'])['id'],'slot':slot}
        return click(card,reason,card=card['name'],target=target,rule_ref=self.pending['rule_ref'])
