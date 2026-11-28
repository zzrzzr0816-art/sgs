"""Equipment event handlers for the four implemented generals."""
from itertools import combinations
import random
from .equipment import equipped,equipment_name,slot,effective_color

class EquipmentResolution:
    def _remove_equipment(self,pid,uid):
        p=self.state['players'][pid]
        card=next(c for c in p['equipment'] if c['uid']==uid)
        p['equipment'].remove(card);self.state['discard'].append(card)
        self.event('equipment_lost',actor=pid,card_uids=[uid],card_name=card['name'])
        if card['name']=='白银狮子' and p['alive'] and p['hp']>0:self._recover(pid,pid)
        return card

    def _pay_cards(self,actor,uids):
        cards=[]
        own_hand={c['uid'] for c in self.state['hands'][actor]}
        for uid in uids:
            if uid in own_hand:cards.extend(self._take(actor,[uid]))
            else:
                card=self._remove_equipment(actor,uid)
                self.state['discard'].remove(card);cards.append(card)
        return cards

    def _equip_card(self,actor,card):
        old=equipped(self.state,actor,slot(card['name']))
        if old:self._remove_equipment(actor,old['uid'])
        self.state['processing'].remove(card)
        self.state['players'][actor]['equipment'].append(card)
        self.event('equipment_equipped',actor=actor,card_name=card['name'],card_uids=[card['uid']],slot=slot(card['name']))

    def _choice_window(self,actor,tag,frame,choices,target):
        self._window(actor,target,None,'equipment_choice',frame)
        self.state['response_window'].update(choices=choices,equipment_choice=tag)

    def _after_dodge(self,frame):
        source=frame['source'];target=frame['target']
        if not self.state['players'][source]['alive']:return
        weapon=equipment_name(self.state,source,'weapon')
        choices=[{'type':'decline_skill','source_equipment':weapon}]
        if weapon=='青龙偃月刀':
            for c in self.state['hands'][source]:
                if c['name'] in {'杀','火杀','雷杀'}:
                    choices.append({'type':'use_card','card_uid':c['uid'],'effective_card_name':c['name'],
                                    'targets':[target],'source_equipment':weapon,'ignore_distance':True})
            if len(choices)>1:self._choice_window(source,'followup',frame,choices,target)
        elif weapon=='贯石斧':
            resources=self.state['hands'][source]+[c for c in self.state['players'][source]['equipment'] if c['name']!='贯石斧']
            for pair in combinations(resources,2):
                choices.append({'type':'activate_equipment','source_equipment':weapon,'subcards':[c['uid'] for c in pair],'targets':[target]})
            if len(choices)>1:self._choice_window(source,'axe',frame,choices,target)

    def _equipment_response(self,action,w):
        frame=w['frame'];actor=action['actor']
        if w['kind']=='slash' and action['type']=='activate_equipment':
            self.state['response_window']={'active':False};self.status='ready'
            frame['armor_attempted']=True
            self._push('armor_judge',actor=actor,amount=1,slash_frame=frame)
            return True
        if w['kind']!='equipment_choice':return False
        self.state['response_window']={'active':False};self.status='ready'
        tag=w['equipment_choice']
        self.event('equipment_choice',actor=actor,equipment_choice=tag,chosen_type=action['type'])
        if tag=='followup':
            if action['type']!='decline_skill':self._declare_followup(action,frame)
        elif tag=='axe':
            if action['type']!='decline_skill':
                cards=self._pay_cards(actor,action['subcards']);self.state['discard'].extend(cards)
                self.event('cards_discarded',actor=actor,card_uids=action['subcards'],source_equipment='贯石斧')
                self._push('damage',**{k:v for k,v in frame.items() if k in ('source','target','amount','nature','ignore_armor','color','card_name','use_id')})
        elif tag=='zhiheng_select':
            if action['type']=='decline_skill':pass
            elif action.get('option')=='confirm':
                cards=self._pay_cards(actor,frame['selected']);self.state['discard'].extend(cards)
                self.state['skill_counters']['zhiheng']+=1
                self.event('cards_discarded',actor=actor,card_uids=list(frame['selected']),source_skill='standard.sun_quan.skill_1')
                self._push('draw',actor=actor,amount=len(cards))
            else:
                uid=action['selected_uid']
                if uid in frame['selected']:frame['selected'].remove(uid)
                else:frame['selected'].append(uid)
                self._zhiheng_select_window(frame)
        elif tag=='ice_start':
            if action['type']=='decline_skill':frame['ice_checked']=True;self.stack.append(frame)
            else:
                self.event('damage_prevented',target=frame['target'],source_equipment='寒冰剑')
                self._ice_window(actor,frame,2)
        elif tag=='ice_pick':
            target=frame['target']
            if action.get('zone')=='hand':
                card=random.Random(self.state.get('random_seed',0)+self.serial).choice(self.state['hands'][target])
                self.state['discard'].extend(self._take(target,[card['uid']]))
            else:card=self._remove_equipment(target,action['selected_uid'])
            self.event('cards_discarded',actor=target,card_uids=[card['uid']],source_equipment='寒冰剑')
            if frame['ice_remaining']>1:self._ice_window(actor,frame,frame['ice_remaining']-1)
        elif tag=='qilin':
            if action['type']!='decline_skill':self._remove_equipment(frame['target'],action['selected_uid'])
        elif tag=='double_start':
            if action['type']=='decline_skill':frame['double_checked']=True;self.stack.append(frame)
            else:
                choices=[{'type':'choose_option','option':'let_source_draw','source_equipment':'雌雄双股剑'}]
                for c in self.state['hands'][frame['target']]:
                    choices.append({'type':'choose_cards','subcards':[c['uid']],'source_equipment':'雌雄双股剑'})
                self._choice_window(frame['target'],'double_target',frame,choices,frame['target'])
        elif tag=='double_target':
            frame['double_checked']=True;self.stack.append(frame)
            if action['type']=='choose_cards':
                self.state['discard'].extend(self._take(actor,action['subcards']))
                self.event('cards_discarded',actor=actor,card_uids=action['subcards'],source_equipment='雌雄双股剑')
            else:self._push('draw',actor=frame['source'],amount=1)
        else:raise ValueError('未知装备选择窗口')
        return True

    def _ice_window(self,actor,frame,remaining):
        target=frame['target'];choices=[]
        if self.state['hands'][target]:choices.append({'type':'choose_cards','zone':'hand','random_hidden_hand':True,'source_equipment':'寒冰剑'})
        for c in self.state['players'][target]['equipment']:
            choices.append({'type':'choose_cards','zone':'equipment','selected_uid':c['uid'],'source_equipment':'寒冰剑'})
        if choices:
            frame['ice_remaining']=remaining
            self._choice_window(actor,'ice_pick',frame,choices,target)
        else:self.event('damage_prevented',target=target,source_equipment='寒冰剑')

    def _declare_followup(self,action,parent):
        actor=action['actor'];cards=self._take(actor,[action['card_uid']]);self.state['processing'].extend(cards)
        use_id=self.event('card_using',actor=actor,card_name=action['effective_card_name'],card_uids=[action['card_uid']],source_equipment='青龙偃月刀')
        self.event('target_specified',actor=actor,target=parent['target'],use_id=use_id)
        self._push('finish_use',actor=actor,card_uids=[action['card_uid']],use_id=use_id)
        if actor==self.state['current_player'] and self.state['current_phase']=='play':self.state['slash_used']+=1
        target=parent['target']
        from .skills import SkillRuntime
        forbidden=SkillRuntime.has(self.state,actor,'standard.huang_zhong') and len(self.state['hands'][actor])>=len(self.state['hands'][target])
        self._push('slash',source=actor,target=target,amount=1,use_id=use_id,card_name=action['effective_card_name'],
                   nature={'火杀':'fire','雷杀':'thunder'}.get(action['effective_card_name'],'normal'),
                   color=effective_color(cards),ignore_armor=False,forbid_dodge=forbidden,
                   source_hand_count=len(self.state['hands'][actor]),target_hand_count=len(self.state['hands'][target]))
        self._ji_offer_use({**action,'targets':[target]},use_id)

    def _equipment_frame(self,frame):
        kind=frame['kind']
        if kind=='armor_judge':
            self._start_judge(frame['actor'],'八卦阵',{'kind':'armor_judge_result','actor':frame['actor'],'slash_frame':frame['slash_frame']})
            return True
        if kind=='armor_judge_result':
            card=frame['judge_card']
            slash=frame['slash_frame']
            if effective_color([card])=='red':
                self.event('virtual_dodge',actor=frame['actor'],source_equipment='八卦阵')
                self.event('slash_cancelled',target=slash['target'],use_id=slash['use_id'])
                self._dodge_continuation(frame['actor'],slash)
            else:self._window(slash['target'],slash['target'],'闪','slash',slash)
            return True
        if kind=='qilin_check':
            if not self.state['players'][frame['source']]['alive'] or not self.state['players'][frame['target']]['alive']:return True
            choices=[{'type':'decline_skill','source_equipment':'麒麟弓'}]
            for c in self.state['players'][frame['target']]['equipment']:
                if slot(c['name']) in {'offensive_horse','defensive_horse'}:
                    choices.append({'type':'activate_equipment','source_equipment':'麒麟弓','selected_uid':c['uid'],'targets':[frame['target']]})
            if len(choices)>1:self._choice_window(frame['source'],'qilin',frame,choices,frame['target'])
            return True
        return False

    def _slash_equipment_before(self,frame):
        source=frame['source'];target=frame['target'];weapon=equipment_name(self.state,source,'weapon')
        if weapon=='雌雄双股剑' and not frame.get('double_checked'):
            genders=[self.state['players'][pid].get('gender') for pid in (source,target)]
            if any(g not in {'male','female'} for g in genders):
                self.stack.append(frame);self.status='need_info';self.missing_fields=['雌雄双股剑需要双方明确性别'];return True
            if genders[0]!=genders[1]:
                self._choice_window(source,'double_start',frame,[{'type':'decline_skill','source_equipment':weapon},
                    {'type':'activate_equipment','source_equipment':weapon,'targets':[target]}],target);return True
        armor=None if frame.get('ignore_armor') else equipment_name(self.state,target,'armor')
        if (armor=='藤甲' and frame['nature']=='normal') or (armor=='仁王盾' and frame.get('color')=='black'):
            self.event('card_effect_invalid',target=target,source_equipment=armor);return True
        return False

    def _damage_equipment_before(self,frame):
        source=frame.get('source');target=frame['target'];weapon=equipment_name(self.state,source,'weapon') if source else None
        if not frame.get('chain_transfer') and not frame.get('renxin_transfer') and frame.get('card_name') in {'杀','火杀','雷杀'}:
            if weapon=='寒冰剑' and not frame.get('ice_checked') and (self.state['hands'][target] or self.state['players'][target]['equipment']):
                self._choice_window(source,'ice_start',frame,[{'type':'decline_skill','source_equipment':weapon},
                    {'type':'activate_equipment','source_equipment':weapon,'targets':[target]}],target);return True
            if weapon=='古锭刀' and not self.state['hands'][target]:frame['amount']+=1
        armor=None if frame.get('ignore_armor') else equipment_name(self.state,target,'armor')
        if armor=='藤甲' and frame.get('nature')=='fire':frame['amount']+=1
        if armor=='白银狮子':frame['amount']=min(frame['amount'],1)
        return False

    def _zhiheng_select_window(self,frame):
        actor=frame['actor']
        choices=[{'type':'decline_skill','source_skill':'standard.sun_quan.skill_1'}]
        for c in self.state['hands'][actor]+self.state['players'][actor]['equipment']:
            choices.append({'type':'choose_cards','selected_uid':c['uid'],'selection_operation':'deselect' if c['uid'] in frame['selected'] else 'select',
                            'source_skill':'standard.sun_quan.skill_1'})
        if frame['selected']:choices.append({'type':'choose_option','option':'confirm','source_skill':'standard.sun_quan.skill_1'})
        self._choice_window(actor,'zhiheng_select',frame,choices,actor)
        self.state['response_window']['selected_cards']=list(frame['selected'])
