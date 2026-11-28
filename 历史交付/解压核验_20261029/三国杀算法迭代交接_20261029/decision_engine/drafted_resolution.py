"""Queued skill choices; no model-authored state changes or inferred hidden cards."""
from copy import deepcopy
from itertools import combinations
from .drafted_skills import DIAO,CHEN,MA,CAO,enabled
from .rules import distance
from .equipment import attack_range,equipment_name

class DraftedResolution:
    def _draft_window(self,actor,tag,frame,choices,target=None,**public):
        self._window(actor,target or actor,None,'skill_choice',frame)
        self.state['response_window'].update(skill_choice='draft_'+tag,choices=choices,**public)

    def _draft_apply(self,action):
        actor=action['actor'];skill=action.get('source_skill')
        if action['type']!='activate_skill' or skill not in {DIAO+'.skill_1',CHEN+'.skill_1'}:return False
        cards=self._pay_cards(actor,action['subcards'])
        used=self.state.setdefault('phase_skill_used',{}).setdefault(actor,[])
        self.event('skill_activated',actor=actor,source_skill=skill,targets=action['targets'])
        if skill==DIAO+'.skill_1':
            used.append('lijian');self.state['discard'].extend(cards)
            if cards:self.event('cards_discarded',actor=actor,card_uids=action['subcards'],source_skill=skill)
            ring=self.state['seat_order'];at=ring.index(actor)
            order=[p for p in ring[at+1:]+ring[:at] if p in action['targets']]
            for source in reversed(order):
                self._push('draft_lijian_use',source=source,selected=action['targets'],skill_owner=actor)
        else:
            used.append('mingce');recipient,victim=action['targets']
            self.state['hands'][recipient].extend(cards);self._counts()
            self.event('cards_given',actor=actor,target=recipient,card_uids=action['subcards'],source_skill=skill)
            self._push('draft_mingce',actor=recipient,target=victim,source=actor)
        return True

    def _draft_virtual(self,actor,target,name,skill):
        use=self.event('card_using',actor=actor,card_name=name,card_uids=[],virtual=True,source_skill=skill)
        self._push('finish_use',actor=actor,card_uids=[],use_id=use)
        if name=='杀':
            self.event('target_specified',actor=actor,target=target,use_id=use)
            if actor==self.state['current_player'] and self.state['current_phase']=='play':self.state['slash_used']+=1
            self._push('slash',source=actor,target=target,amount=1+self.state['drunk'].pop(actor,0),use_id=use,
                       card_name='杀',color=None,nature='normal',ignore_armor=equipment_name(self.state,actor,'weapon')=='青釭剑',
                       forbid_dodge=False,source_hand_count=len(self.state['hands'][actor]),target_hand_count=len(self.state['hands'][target]))
        else:self._declare_trick({'actor':actor,'effective_card_name':name,'targets':[target]},[],use)

    def _draft_slash_before(self,frame):
        source=frame['source'];target=frame['target']
        if enabled(self.state,source,MA) and not frame.get('tieqi_checked'):
            self._draft_window(source,'tieqi',frame,[{'type':'decline_skill'},
                {'type':'activate_skill','source_skill':MA+'.skill_1','targets':[target]}],target,
                source_skill=MA+'.skill_1')
            return True
        if self.state['players'][target].get('zhichi_active'):
            self.event('card_effect_invalid',target=target,source_skill=CHEN+'.skill_2',card_name=frame['card_name']);return True
        return False

    def _draft_damage_before(self,frame):
        target=frame['target'];p=self.state['players'][target]
        if frame['amount']<p['hp']:return False
        checked=frame.setdefault('renxin_checked',[])
        for actor in self.state['seat_order']:
            if actor==target or actor in checked or not enabled(self.state,actor,CAO):continue
            if self.state.get('round_skill_used',{}).get(actor)==self.state.get('round_id',1):continue
            resources=self.state['hands'][actor]+self.state['players'][actor]['equipment']
            if not resources:continue
            choices=[{'type':'decline_skill'}]+[{'type':'activate_skill','source_skill':CAO+'.skill_2',
                'subcards':[c['uid']],'targets':[target]} for c in resources]
            self._draft_window(actor,'renxin',frame,choices,target,source_skill=CAO+'.skill_2',pending_damage=frame['amount'])
            return True
        return False

    def _draft_damage_after(self,frame):
        target=frame['target'];p=self.state['players'][target]
        self.state.setdefault('turn_damaged_roles',[])
        if target not in self.state['turn_damaged_roles']:self.state['turn_damaged_roles'].append(target)
        if enabled(self.state,target,CHEN,locked=True) and target!=self.state['current_player']:
            p['zhichi_active']=True
            self.event('skill_triggered',actor=target,source_skill=CHEN+'.skill_2')
        if enabled(self.state,target,CAO):self._push('draft_chengxiang',actor=target)
        source=frame.get('source')
        if source and not frame.get('chain_transfer') and frame.get('card_name') in {'杀','火杀','雷杀'} and equipment_name(self.state,source,'weapon')=='麒麟弓':
            self._push('qilin_check',source=source,target=target)

    def _draft_finish_turn(self,actor):
        self._push('draft_turn_finished',actor=actor)
        if enabled(self.state,actor,DIAO,locked=True):
            amount=min(4,len(self.state.get('turn_damaged_roles',[]))+1)
            self.event('skill_triggered',actor=actor,source_skill=DIAO+'.skill_2',draw_count=amount)
            self._push('draw',actor=actor,amount=amount)
        self._run()

    def _draft_frame(self,frame):
        kind=frame['kind']
        if kind=='draft_lijian_use':
            source=frame['source'];ring=self.state['seat_order'];at=ring.index(source)
            if not self.state['players'][source]['alive']:return True
            target=next((ring[(at-i)%len(ring)] for i in range(1,len(ring))
                         if ring[(at-i)%len(ring)] in frame['selected'] and self.state['players'][ring[(at-i)%len(ring)]]['alive']),None)
            if target:self._draft_virtual(source,target,'决斗',DIAO+'.skill_1')
            return True
        if kind=='draft_mingce':
            actor=frame['actor'];target=frame['target']
            if not self.state['players'][actor]['alive']:return True
            choices=[{'type':'choose_option','option':'draw_one','source_skill':CHEN+'.skill_1'}]
            if self.state['players'][target]['alive'] and distance(self.state,actor,target)<=attack_range(self.state,actor):
                choices.append({'type':'use_card','effective_card_name':'杀','virtual':True,'subcards':[],
                                'targets':[target],'source_skill':CHEN+'.skill_1','quota_policy':'forced_use'})
            self._draft_window(actor,'mingce',frame,choices,target,source_skill=CHEN+'.skill_1')
            return True
        if kind=='draft_chengxiang':
            actor=frame['actor']
            if enabled(self.state,actor,CAO):
                self._draft_window(actor,'chengxiang_start',frame,[{'type':'decline_skill'},
                    {'type':'activate_skill','source_skill':CAO+'.skill_1'}],source_skill=CAO+'.skill_1')
            return True
        if kind=='draft_chengxiang_reveal':
            actor=frame['actor']
            if len(self.state['deck'])<4:
                frame['amount']=4;self.stack.append(frame);self.status='await_draw';self.missing_fields=['称象需要4张显式牌堆顶牌'];return True
            if any(type(c.get('rank')) is not int or not 1<=c['rank']<=13 for c in self.state['deck'][:4]):
                self.stack.append(frame);self.status='need_info';self.missing_fields=['称象顶牌点数未知'];return True
            cards=self.state['deck'][:4];del self.state['deck'][:4]
            self.state['skill_reveal_pool']=cards
            self.event('card_revealed',actor=actor,card_uids=[c['uid'] for c in cards],reason='称象')
            choices=[]
            for size in range(5):
                for subset in combinations(cards,size):
                    if sum(c['rank'] for c in subset)<=13:
                        choices.append({'type':'choose_cards','subcards':[c['uid'] for c in subset],'source_skill':CAO+'.skill_1'})
            self._draft_window(actor,'chengxiang_pick',frame,choices,source_skill=CAO+'.skill_1',revealed_cards=deepcopy(cards))
            return True
        if kind=='draft_turn_finished':
            for p in self.state['players'].values():p['zhichi_active']=False;p['turn_disabled_nonlocked']=False
            self.event('turn_finished',actor=frame['actor']);self.status='ready';self._ji_end_turn();return True
        return False

    def _draft_response(self,action,w):
        tag=w.get('skill_choice','')
        if not tag.startswith('draft_'):return False
        actor=action['actor'];frame=w['frame']
        self.state['response_window']={'active':False};self.status='ready'
        if tag=='draft_tieqi':
            frame['tieqi_checked']=True
            if action['type']=='decline_skill':self.stack.append(frame)
            else:
                target=frame['target'];self.state['players'][target]['turn_disabled_nonlocked']=True;frame['forbid_dodge']=True
                self.event('skill_triggered',actor=actor,target=target,source_skill=MA+'.skill_1')
                self.event('skill_status_changed',target=target,nonlocked_disabled=True,expires='current_turn_end')
                self._draft_window(actor,'mouyi_source',frame,[{'type':'choose_option','option':o,'source_skill':MA+'.skill_1'}
                    for o in ('直取敌营','扰阵疲敌')],target,source_skill=MA+'.skill_1')
        elif tag=='draft_mouyi_source':
            # Store the secret choice internally; do not emit it before the target chooses.
            frame['mouyi_source_choice']=action['option']
            self._draft_window(frame['target'],'mouyi_target',frame,[{'type':'choose_option','option':o,'source_skill':MA+'.skill_1'}
                for o in ('直取敌营','扰阵疲敌')],frame['target'],source_skill=MA+'.skill_1')
        elif tag=='draft_mouyi_target':
            source=frame['source'];target=frame['target'];choice=frame['mouyi_source_choice'];self.stack.append(frame)
            self.event('mouyi_finished',actor=source,target=target,source_choice=choice,target_choice=action['option'],success=choice!=action['option'])
            if choice!=action['option']:
                if choice=='扰阵疲敌':self._push('draw',actor=source,amount=2)
                else:
                    choices=self._zone_choices(target)
                    if choices:self._draft_window(source,'mouyi_pick',frame,choices,target,source_skill=MA+'.skill_1')
        elif tag=='draft_mouyi_pick':self._move_zone_card(frame['target'],action,frame['source'])
        elif tag=='draft_mingce':
            if action['type']=='use_card':self._draft_virtual(actor,frame['target'],'杀',CHEN+'.skill_1')
            else:self._push('draw',actor=actor,amount=1)
        elif tag=='draft_renxin':
            frame['renxin_checked'].append(actor)
            if action['type']!='decline_skill':
                cards=self._pay_cards(actor,action['subcards']);self.state['discard'].extend(cards)
                self.state.setdefault('round_skill_used',{})[actor]=self.state.get('round_id',1)
                self.event('cards_discarded',actor=actor,card_uids=action['subcards'],source_skill=CAO+'.skill_2')
                previous=frame['target'];frame['target']=actor;frame['equipment_processed']=False;frame['renxin_transfer']=True
                self.event('damage_transferred',actor=actor,from_target=previous,target=actor,amount=frame['amount'],source=frame.get('source'),source_skill=CAO+'.skill_2')
            self.stack.append(frame)
        elif tag=='draft_chengxiang_start':
            if action['type']!='decline_skill':self._push('draft_chengxiang_reveal',actor=actor,amount=4)
        elif tag=='draft_chengxiang_pick':
            cards=self.state.pop('skill_reveal_pool');selected=[c for c in cards if c['uid'] in action['subcards']]
            self.state['hands'][actor].extend(selected);self._counts()
            self.state['discard'].extend(c for c in cards if c not in selected)
            self.event('card_obtained',actor=actor,target=actor,card_uids=[c['uid'] for c in selected],from_zone='称象')
        else:raise ValueError('未知技能响应')
        return True
