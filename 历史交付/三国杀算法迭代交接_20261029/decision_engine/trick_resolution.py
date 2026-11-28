"""Explicit trick effects, counterspell chains and delayed turn continuations."""
from copy import deepcopy
import random
from .tricks import DELAYED,action_order
from .equipment import equipment_name,effective_color,WEAPONS

class TrickResolution:
    def _trick_choice(self,actor,tag,frame,choices):
        self._window(actor,frame['target'],None,'trick_choice',frame)
        self.state['response_window'].update(trick_choice=tag,trick_name=frame['card_name'],choices=choices)

    def _declare_trick(self,action,cards,use_id):
        actor=action['actor'];name=action['effective_card_name']
        for target in action['targets']:
            self.event('target_specified',actor=actor,target=target,use_id=use_id)
        if name in DELAYED:
            card=cards[0];self.state['processing'].remove(card)
            self.state['players'][action['targets'][0]]['judgment'].append(card)
            self.event('delayed_placed',actor=actor,target=action['targets'][0],card_name=name,card_uids=[card['uid']])
            return
        if name=='五谷丰登':
            self._push('harvest_prepare',source=actor,target=actor,card_name=name,targets=action['targets'],amount=len(action['targets']),use_id=use_id)
            return
        targets=action['targets'][:1] if name=='借刀杀人' else action['targets']
        for target in reversed(targets):
            effect={'kind':'trick_effect','event_id':use_id,'source':actor,'target':target,'card_name':name,'use_id':use_id}
            if name=='借刀杀人':effect['victim']=action['targets'][1]
            self._push('trick_gate',effect=effect)

    def _gate(self,frame):
        effect=frame['effect'];target=effect['target']
        if not self.state['players'][target]['alive']:return
        if effect['card_name'] in {'南蛮入侵','万箭齐发'} and equipment_name(self.state,target,'armor')=='藤甲':
            self.event('card_effect_invalid',target=target,source_equipment='藤甲',card_name=effect['card_name']);return
        if 'order' not in frame:
            start=effect.get('source') or target
            frame.update(order=action_order(self.state,start,True),index=0,cancelled=False)
        while frame['index']<len(frame['order']):
            pid=frame['order'][frame['index']]
            if self.state['players'][pid]['alive'] and any(c['name']=='无懈可击' for c in self.state['hands'][pid]):break
            frame['index']+=1
        if frame['index']>=len(frame['order']):
            if frame['cancelled']:
                self.event('trick_cancelled',target=target,card_name=effect['card_name'])
                if effect['kind']=='delayed_effect':self._finish_delayed(effect,cancelled=True)
            else:self.stack.append(effect)
            for use in frame.get('nullification_uses',[]):
                self._push('finish_use',actor=use['actor'],card_uids=[],use_id=use['use_id'])
            return
        actor=frame['order'][frame['index']]
        self._window(actor,target,'无懈可击','nullification',frame)
        self.state['response_window'].update(trick_name=effect['card_name'],effect_source=effect.get('source'),
                                             cancellation_active=frame['cancelled'],
                                             effect_targets=[target]+([effect['victim']] if 'victim' in effect else []))

    def _zone_choices(self,target):
        choices=[]
        if self.state['hands'][target]:choices.append({'type':'choose_cards','zone':'hand','random_hidden_hand':True})
        for zone in ('equipment','judgment'):
            choices.extend({'type':'choose_cards','zone':zone,'selected_uid':c['uid']} for c in self.state['players'][target][zone])
        return choices

    def _move_zone_card(self,target,action,destination=None):
        zone=action['zone']
        if zone=='hand':
            card=random.Random(self.state.get('random_seed',0)+self.serial).choice(self.state['hands'][target])
            self._take(target,[card['uid']])
        elif zone=='equipment':
            card=self._remove_equipment(target,action['selected_uid']);self.state['discard'].remove(card)
        else:
            cards=self.state['players'][target]['judgment'];card=next(c for c in cards if c['uid']==action['selected_uid']);cards.remove(card)
        if destination:self.state['hands'][destination].append(card);self._counts()
        else:self.state['discard'].append(card)
        self.event('card_obtained' if destination else 'cards_discarded',actor=destination or target,target=target,
                   card_uids=[card['uid']],from_zone=zone,hidden_transfer=bool(destination and zone=='hand'))

    def _trick_response(self,action,w):
        kind=w['kind'];frame=w['frame'];actor=action['actor']
        if kind not in {'nullification','trick_choice','trick_response','collateral'}:return False
        self.state['response_window']={'active':False};self.status='ready'
        if kind=='nullification':
            if action['type']=='decline_response':frame['index']+=1
            else:
                cards=self._take(actor,[action['card_uid']]);self.state['discard'].extend(cards)
                use_id=self.event('card_using',actor=actor,card_name='无懈可击',card_uids=[c['uid'] for c in cards],is_response=True)
                from .skills import SkillRuntime
                if SkillRuntime.has(self.state,actor,'limited.谋刘赪'):
                    frame.setdefault('nullification_uses',[]).append({'actor':actor,'use_id':use_id})
                frame['cancelled']=not frame['cancelled'];frame['index']=0
                self.event('nullification_changed',actor=actor,target=frame['effect']['target'],card_name=frame['effect']['card_name'],cancelled=frame['cancelled'])
            self.stack.append(frame)
        elif kind=='collateral':
            if action['type']=='decline_response':
                weapon=next((c for c in self.state['players'][actor]['equipment'] if c['name'] in WEAPONS),None)
                if weapon:self._move_zone_card(actor,{'zone':'equipment','selected_uid':weapon['uid']},frame['source'])
            else:self._forced_slash(action,frame['victim'])
        elif kind=='trick_response':
            if action['type']=='activate_equipment':
                frame['armor_attempted']=True
                self._push('trick_armor_judge',actor=actor,target=actor,card_name=frame['card_name'],effect=frame,amount=1)
            elif action['type']=='decline_response':
                source=frame['source'] if frame['card_name']!='决斗' else frame['opponent']
                self._push('damage',source=source,target=actor,amount=1,nature='normal',card_name=frame['card_name'])
            else:
                cards=self._take(actor,action.get('subcards') or [action['card_uid']]);self.state['discard'].extend(cards)
                self.event('card_played',actor=actor,card_name=action['effective_card_name'],card_uids=[c['uid'] for c in cards])
                if action['effective_card_name']=='闪':self._dodge_continuation(actor)
                if frame['card_name']=='决斗':
                    opponent=frame['opponent'];frame['opponent']=actor;frame['target']=opponent
                    self._window(opponent,opponent,'杀','trick_response',frame);self.state['response_window']['required_operation']='play_card'
                    self.state['response_window'].update(trick_name='决斗',source=actor)
        else:
            tag=w['trick_choice']
            if tag=='zone_pick':self._move_zone_card(frame['target'],action,frame['source'] if frame['card_name']=='顺手牵羊' else None)
            elif tag=='harvest_pick':
                card=next(c for c in self.state['harvest_pool'] if c['uid']==action['selected_uid'])
                self.state['harvest_pool'].remove(card);self.state['hands'][actor].append(card);self._counts()
                self.event('card_obtained',actor=actor,target=actor,card_uids=[card['uid']],from_zone='harvest')
            elif tag=='fire_show':
                card=next(c for c in self.state['hands'][actor] if c['uid']==action['selected_uid'])
                if card.get('suit') not in {'heart','diamond','club','spade'}:
                    self.status='need_info';self.missing_fields=['火攻展示牌需要明确花色'];return True
                self.event('card_revealed',actor=actor,card_uids=[card['uid']],reason='火攻')
                choices=[{'type':'decline_skill'}]+[{'type':'choose_cards','subcards':[c['uid']]} for c in self.state['hands'][frame['source']] if c.get('suit')==card['suit']]
                self._trick_choice(frame['source'],'fire_pay',frame,choices)
                self.state['response_window']['revealed_card']=deepcopy(card)
            elif tag=='fire_pay' and action['type']!='decline_skill':
                cards=self._take(actor,action['subcards']);self.state['discard'].extend(cards)
                self.event('cards_discarded',actor=actor,card_uids=action['subcards'],reason='火攻')
                self._push('damage',source=actor,target=frame['target'],amount=1,nature='fire',card_name='火攻')
        return True

    def _forced_slash(self,action,target):
        actor=action['actor'];uids=action.get('subcards') or [action['card_uid']]
        cards=self._take(actor,uids);self.state['processing'].extend(cards)
        use_id=self.event('card_using',actor=actor,card_name=action['effective_card_name'],card_uids=uids,reason='借刀杀人')
        self._push('finish_use',actor=actor,card_uids=uids,use_id=use_id)
        self.event('target_specified',actor=actor,target=target,use_id=use_id)
        from .skills import SkillRuntime
        if action.get('source_skill')=='standard.zhang_fei.skill_2':self.state['skill_counters']['shemao']+=1
        self._push('slash',source=actor,target=target,amount=1+self.state['drunk'].pop(actor,0),use_id=use_id,
            card_name=action['effective_card_name'],color=effective_color(cards),nature={'火杀':'fire','雷杀':'thunder'}.get(action['effective_card_name'],'normal'),
            ignore_armor=equipment_name(self.state,actor,'weapon')=='青釭剑',
            forbid_dodge=SkillRuntime.has(self.state,actor,'standard.huang_zhong') and len(self.state['hands'][actor])>=len(self.state['hands'][target]),
            source_hand_count=len(self.state['hands'][actor]),target_hand_count=len(self.state['hands'][target]))
        self._ji_offer_use({**action,'targets':[target]},use_id)

    def _finish_delayed(self,frame,cancelled=False):
        actor=frame['target'];card=next((c for c in self.state['players'][actor]['judgment'] if c['uid']==frame['delayed_uid']),None)
        if not card:return
        self.state['players'][actor]['judgment'].remove(card)
        if card['name']=='闪电' and (cancelled or not frame.get('lightning_hit')):
            for pid in action_order(self.state,actor):
                if all(c['name']!='闪电' for c in self.state['players'][pid]['judgment']):
                    self.state['players'][pid]['judgment'].append(card)
                    self.event('delayed_moved',actor=actor,target=pid,card_name='闪电',card_uids=[card['uid']]);return
        self.state['discard'].append(card)

    def _trick_frame(self,frame):
        kind=frame['kind']
        if kind=='trick_gate':self._gate(frame);return True
        if kind=='trick_effect':
            name=frame['card_name'];target=frame['target'];source=frame['source']
            if not self.state['players'][target]['alive']:return True
            if self.state['players'][target].get('zhichi_active'):
                from .drafted_skills import CHEN
                self.event('card_effect_invalid',target=target,card_name=name,source_skill=CHEN+'.skill_2');return True
            self.event('trick_effect',actor=source,target=target,card_name=name)
            if name=='无中生有':self._push('draw',actor=target,amount=2)
            elif name=='桃园结义':self._recover(target,source)
            elif name=='铁索连环':
                p=self.state['players'][target];p['chained']=not p['chained'];self.event('chain_changed',target=target,chained=p['chained'])
            elif name in {'过河拆桥','顺手牵羊'}:
                choices=self._zone_choices(target)
                if choices:self._trick_choice(source,'zone_pick',frame,choices)
            elif name=='五谷丰登':
                choices=[{'type':'choose_cards','selected_uid':c['uid']} for c in self.state['harvest_pool']]
                if choices:self._trick_choice(target,'harvest_pick',frame,choices)
            elif name=='火攻':
                choices=[{'type':'choose_cards','selected_uid':c['uid']} for c in self.state['hands'][target]]
                if choices:self._trick_choice(target,'fire_show',frame,choices)
            elif name=='借刀杀人':
                self._window(target,frame['victim'],'杀','collateral',frame);self.state['response_window']['trick_name']=name
            elif name in {'南蛮入侵','万箭齐发','决斗'}:
                frame['opponent']=source
                self._window(target,target,'闪' if name=='万箭齐发' else '杀','trick_response',frame)
                self.state['response_window'].update(required_operation='play_card',trick_name=name)
            return True
        if kind=='harvest_prepare':
            if len(self.state['deck'])<frame['amount']:
                self.stack.append(frame);self.status='await_draw';self.missing_fields=['五谷丰登需要明确展示牌'];return True
            pool=self.state['deck'][:frame['amount']];del self.state['deck'][:frame['amount']]
            self.state['harvest_pool']=pool
            self.event('harvest_revealed',actor=frame['source'],card_uids=[c['uid'] for c in pool])
            self._push('harvest_finish')
            for target in reversed(frame['targets']):
                self._push('trick_gate',effect={'kind':'trick_effect','event_id':frame['event_id'],'source':frame['source'],'target':target,'card_name':'五谷丰登'})
            return True
        if kind=='harvest_finish':
            self.state['discard'].extend(self.state.pop('harvest_pool',[]));return True
        if kind=='trick_armor_judge':
            self._start_judge(frame['actor'],'八卦阵',{'kind':'trick_armor_judge_result','actor':frame['actor'],'effect':frame['effect']})
            return True
        if kind=='trick_armor_judge_result':
            card=frame['judge_card']
            if effective_color([card])!='red':
                self._window(frame['actor'],frame['actor'],'闪','trick_response',frame['effect'])
                self.state['response_window'].update(required_operation='play_card',trick_name='万箭齐发')
            else:
                self.event('virtual_dodge',actor=frame['actor'],source_equipment='八卦阵')
                self._dodge_continuation(frame['actor'])
            return True
        if kind=='delayed_effect':
            actor=frame['target']
            if not self.state['players'][actor]['alive']:return True
            self._start_judge(actor,frame['card_name'],{**{k:v for k,v in frame.items() if k not in {'kind','event_id'}},'kind':'delayed_judge_result'})
            return True
        if kind=='delayed_judge_result':
            actor=frame['target'];card=frame['judge_card']
            name=frame['card_name']
            if name=='乐不思蜀' and card['suit']!='heart':self.state['turn_skips']['play']=True
            if name=='兵粮寸断' and card['suit']!='club':self.state['turn_skips']['draw']=True
            frame['lightning_hit']=name=='闪电' and card['suit']=='spade' and 2<=card['rank']<=9
            self._finish_delayed(frame)
            if frame['lightning_hit']:self._push('damage',source=None,target=actor,amount=3,nature='thunder',card_name='闪电')
            return True
        if kind=='normal_judge':
            actor=frame['actor']
            if not self.state['players'][actor]['alive']:return True
            self.state['current_phase']='judge';self.event('judge_phase_started',actor=actor)
            self._push('normal_draw',actor=actor,turn_id=frame['turn_id'],amount=frame['amount'])
            for card in self.state['players'][actor]['judgment']:
                self._push('trick_gate',effect={'kind':'delayed_effect','event_id':self.serial,'source':None,'target':actor,
                    'card_name':card['name'],'delayed_uid':card['uid'],'amount':1})
            return True
        if kind=='normal_draw':
            actor=frame['actor']
            if not self.state['players'][actor]['alive']:return True
            self._push('normal_play',actor=actor,turn_id=frame['turn_id'])
            if self.state['players'][actor].get('ji_skip_draw'):
                self.state['players'][actor]['ji_skip_draw']=False;self.event('phase_skipped',actor=actor,phase='draw',source_skill='ji.张春华.skill_3')
            elif self.state['turn_skips'].get('draw'):self.event('phase_skipped',actor=actor,phase='draw')
            else:
                self.state['current_phase']='draw';self.event('draw_phase_started',actor=actor)
                self._push('draw',actor=actor,amount=frame['amount'])
            return True
        if kind=='normal_play':
            actor=frame['actor']
            if not self.state['players'][actor]['alive']:return True
            if self.state['turn_skips'].get('play'):
                self.state['current_phase']='discard';self.status='phase_finished';self.event('phase_skipped',actor=actor,phase='play')
            else:self.begin_play_phase(actor,frame['turn_id']+'.play')
            return True
        return False
