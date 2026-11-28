"""User-confirmed Qing Shi timing; explicit interruptible costs, no strategy scores."""
from .drafted_skills import enabled

GID = 'ji.张春华'
PIN = 'f7841f493d11f3dd6a6cf2a588bdca3c5ca153c4e8c2abdba80dc7cfdfd4809a'

class JiZhangChunHuaResolution:
    def _ji_window(self, actor, tag, frame, choices, **visible):
        self._window(actor, frame.get('other', actor), None, 'skill_choice', frame)
        self.state['response_window'].update(skill_choice='ji_zch_'+tag, choices=choices, **visible)
        use=self._use_records.get(frame.get('use_id'))
        if use:
            self.state['response_window'].update(card_name=use['card_name'],source=use['actor'],
                qingshi_card_targets=sorted(use['targets']) or [frame['other'] if use['actor']==actor else actor],qingshi_timing='单目标牌已使用并指定目标，响应前；弃牌不会撤销该次用牌')

    def _ji_offer_use(self, action, use_id):
        targets=action.get('targets', [])
        if len(targets)!=1 or targets[0]==action['actor']:return
        for actor, other in reversed([(action['actor'], targets[0]), (targets[0], action['actor'])]):
            if enabled(self.state,actor,GID):
                self._push('ji_qingshi_offer',actor=actor,other=other,use_id=use_id)

    def _ji_finish_use(self, frame):
        for pending in self._ji_pending.pop(frame['use_id'], []):
            if pending['damaged'] and self.state['players'][pending['actor']]['alive']:
                self._push('draw',actor=pending['actor'],amount=pending['x'],source_skill=GID+'.skill_2')

    def _ji_end_turn(self):
        for actor in reversed(self.state['seat_order']):
            if enabled(self.state,actor,GID,locked=True) and self.state['players'][actor].get('ji_empty_hand_seen'):
                self._push('ji_juejue',actor=actor)

    def _ji_frame(self, f):
        kind=f['kind']; actor=f.get('actor')
        if kind=='ji_declare_trick':self._declare_trick(f['action'],f['cards'],f['use_id'])
        elif kind=='ji_recover':self._recover(f['target'],f['source'])
        elif kind=='ji_qingshi_offer':
            p=self.state['players'][actor]
            if enabled(self.state,actor,GID) and p.get('ji_qingshi_used',0)<2 and self.state['players'][f['other']]['alive']:
                self._ji_window(actor,'offer',f,[{'type':'decline_skill'}, {'type':'activate_skill','source_skill':GID+'.skill_2'}],
                    source_skill=GID+'.skill_2',qingshi_x=max(1,p['max_hp']-p['hp']),qingshi_other=f['other'])
        elif kind=='ji_qingshi_cost':
            owner=f['owners'][f['index']]
            resources=self.state['hands'][owner]+self.state['players'][owner]['equipment']
            if f['remaining']<=0 or not resources:
                f['index']+=1
                if f['index']<2:f['remaining']=f['x'];self.stack.append(f)
            else:
                # Hidden hands are selectable as a zone, never as leaked entity IDs.
                team=next(t for t in self.state['teams'] if actor in t)
                choices=[]
                if owner in team:
                    choices += [{'type':'select_skill_cost','subcards':[c['uid']], 'choices':{'owner':owner,'zone':'hand'}} for c in self.state['hands'][owner]]
                elif self.state['hands'][owner]:
                    choices.append({'type':'select_skill_cost','choices':{'owner':owner,'zone':'hidden_hand'}})
                choices += [{'type':'select_skill_cost','subcards':[c['uid']], 'choices':{'owner':owner,'zone':'equipment'}} for c in self.state['players'][owner]['equipment']]
                self._ji_window(actor,'cost',f,choices,source_skill=GID+'.skill_2',qingshi_x=f['x'],qingshi_other=f['other'],cost_owner=owner,cost_remaining=f['remaining'])
        elif kind=='ji_juejue':
            if enabled(self.state,actor,GID,locked=True):
                self._ji_window(actor,'juejue',f,[{'type':'activate_skill','source_skill':GID+'.skill_1','targets':[pid]} for pid in self.state['seat_order'] if self.state['players'][pid]['alive']],source_skill=GID+'.skill_1')
        elif kind=='dying' and not f.get('ji_checked'):
            target=f['target'];p=self.state['players'][target];f['ji_checked']=True
            if p['hp']<=0 and enabled(self.state,target,GID) and not p.get('ji_qingjue_used'):
                self._ji_window(target,'qingjue',f,[{'type':'decline_skill'}, {'type':'activate_skill','source_skill':GID+'.skill_3'}],source_skill=GID+'.skill_3')
            else:return False
        else:return False
        return True

    def _ji_response(self,a,w):
        tag=w.get('skill_choice','')
        if not tag.startswith('ji_zch_'):return False
        f=w['frame'];actor=a['actor'];self.state['response_window']={'active':False};self.status='ready'
        if tag=='ji_zch_offer' and a['type']!='decline_skill':
            p=self.state['players'][actor];p['ji_qingshi_used']=p.get('ji_qingshi_used',0)+1
            x=max(1,p['max_hp']-p['hp'])
            self._ji_pending.setdefault(f['use_id'],[]).append({'actor':actor,'x':x,'damaged':False})
            self.event('qingshi_activated',actor=actor,use_id=f['use_id'],x=x)
            self._push('ji_qingshi_cost',actor=actor,other=f['other'],use_id=f['use_id'],x=x,owners=[actor,f['other']],index=0,remaining=x)
        elif tag=='ji_zch_cost':
            owner=f['owners'][f['index']]
            if a['choices']['zone']=='hidden_hand':
                # Existing simulator convention: deterministic random hidden-zone selection.
                import random
                uid=random.Random(self.serial).choice(self.state['hands'][owner])['uid']
            else:uid=a['subcards'][0]
            cards=self._pay_cards(owner,[uid]);self.state['discard'].extend(cards)
            self.event('cards_discarded',actor=owner,card_uids=[uid],source_skill=GID+'.skill_2')
            f['remaining']-=1;self.stack.append(f)
        elif tag=='ji_zch_juejue':self._push('lose_hp',target=a['targets'][0],source=actor,amount=1,source_skill=GID+'.skill_1')
        elif tag=='ji_zch_qingjue':
            if a['type']=='decline_skill':self.stack.append(f)
            else:
                p=self.state['players'][actor];before=p['hp'];p['hp']=1;p['ji_qingjue_used']=True;p['ji_skip_draw']=True
                self.event('hp_recovered',target=actor,source=actor,amount=1-before,source_skill=GID+'.skill_3')
        return True
