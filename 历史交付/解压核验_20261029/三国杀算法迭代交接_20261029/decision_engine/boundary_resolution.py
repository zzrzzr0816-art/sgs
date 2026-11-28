"""Interruptible judgments, Guidao card exchange, Luoshen and Leiji."""
from copy import deepcopy
from .boundary_skills import JIAO,ZHEN
from .drafted_skills import enabled
from .equipment import effective_color

class BoundaryResolution:
    def _boundary_window(self,actor,tag,frame,choices,**visible):
        self._window(actor,frame.get('target',actor),None,'skill_choice',frame)
        self.state['response_window'].update(skill_choice='boundary_'+tag,choices=choices,**visible)

    def _boundary_prepare(self,actor):
        if enabled(self.state,actor,ZHEN):self._push('boundary_luoshen',actor=actor)

    def _boundary_dodge(self,actor):
        if enabled(self.state,actor,JIAO):self._push('boundary_leiji',actor=actor)

    def _dodge_continuation(self,actor,slash=None):
        if slash:self._push('boundary_after_dodge',slash_frame=slash)
        self._boundary_dodge(actor)

    def _start_judge(self,actor,reason,continuation,obtain=False):
        self._push('boundary_judge',actor=actor,reason=reason,continuation=continuation,obtain=obtain,amount=1)

    def _boundary_frame(self,f):
        kind=f['kind']
        if kind=='boundary_after_dodge':
            self._after_dodge(f['slash_frame'])
        elif kind=='boundary_luoshen':
            actor=f['actor']
            if not enabled(self.state,actor,ZHEN):return True
            self._boundary_window(actor,'luoshen',f,[{'type':'decline_skill'},
                {'type':'activate_skill','source_skill':ZHEN+'.skill_1'}],source_skill=ZHEN+'.skill_1')
        elif kind=='boundary_luoshen_result':
            if effective_color([f['judge_card']])=='black':self._push('boundary_luoshen',actor=f['actor'])
        elif kind=='boundary_leiji':
            actor=f['actor']
            if not enabled(self.state,actor,JIAO):return True
            choices=[{'type':'decline_skill'}]+[{'type':'activate_skill','source_skill':JIAO+'.skill_1','targets':[p]}
                for p in self.state['seat_order'] if p!=actor and self.state['players'][p]['alive']]
            self._boundary_window(actor,'leiji',f,choices,source_skill=JIAO+'.skill_1')
        elif kind=='boundary_leiji_result':
            suit=f['judge_card']['suit'];source=f['source'];target=f['target']
            if suit=='club':self._recover(source,source)
            if suit in {'spade','club'}:
                self._push('damage',source=source,target=target,amount=2 if suit=='spade' else 1,
                           nature='thunder',source_skill=JIAO+'.skill_1')
        elif kind=='boundary_judge':
            if not self.state['players'][f['actor']]['alive']:return True
            if not self.state['deck']:
                self.stack.append(f);self.status='await_draw';self.missing_fields=['判定需要牌堆'];return True
            c=self.state['deck'].pop(0);self.state['processing'].append(c)
            self.event('judge_revealed',actor=f['actor'],reason=f['reason'],card_uids=[c['uid']])
            ring=self.state['seat_order'];start=ring.index(self.state['current_player'])
            self._push('boundary_judge_replace',**{k:v for k,v in f.items() if k not in {'kind','event_id'}},
                       judge_uid=c['uid'],order=ring[start:]+ring[:start],index=0)
        elif kind=='boundary_judge_replace':
            while f['index']<len(f['order']):
                actor=f['order'][f['index']]
                resources=self.state['hands'][actor]+self.state['players'][actor]['equipment']
                black=[c for c in resources if effective_color([c])=='black']
                if enabled(self.state,actor,JIAO) and black:
                    c=next(c for c in self.state['processing'] if c['uid']==f['judge_uid'])
                    choices=[{'type':'decline_skill'}]+[{'type':'play_card','source_skill':JIAO+'.skill_2',
                        'subcards':[c['uid']],'targets':[f['actor']]} for c in black]
                    self._boundary_window(actor,'guidao',f,choices,source_skill=JIAO+'.skill_2',
                        judged_player=f['actor'],judgment_reason=f['reason'],judge_card=deepcopy(c))
                    return True
                f['index']+=1
            c=next(c for c in self.state['processing'] if c['uid']==f['judge_uid'])
            if c.get('suit') not in {'spade','club','heart','diamond'} or type(c.get('rank')) is not int or not 1<=c['rank']<=13:
                self.stack.append(f);self.status='need_info';self.missing_fields=['判定牌需明确合法花色点数'];return True
            self.state['processing'].remove(c)
            if f['obtain'] and self.state['players'][f['actor']]['alive']:
                self.state['hands'][f['actor']].append(c);self._counts()
                self.event('card_obtained',actor=f['actor'],target=f['actor'],card_uids=[c['uid']],from_zone='洛神判定')
            else:self.state['discard'].append(c)
            self.event('judge_finished',actor=f['actor'],card_name=f['reason'],card_uids=[c['uid']],
                       **({'source_equipment':'八卦阵'} if f['reason']=='八卦阵' else {}))
            continuation=deepcopy(f['continuation']);continuation['judge_card']=deepcopy(c)
            self._push(**continuation)
        else:return False
        return True

    def _boundary_response(self,a,w):
        tag=w.get('skill_choice','')
        if not tag.startswith('boundary_'):return False
        f=w['frame'];actor=a['actor'];self.state['response_window']={'active':False};self.status='ready'
        if tag=='boundary_luoshen':
            if a['type']!='decline_skill':
                self.event('skill_triggered',actor=actor,source_skill=ZHEN+'.skill_1')
                self._start_judge(actor,'洛神',{'kind':'boundary_luoshen_result','actor':actor},obtain=True)
        elif tag=='boundary_leiji':
            if a['type']!='decline_skill':
                target=a['targets'][0]
                self.event('skill_triggered',actor=actor,source_skill=JIAO+'.skill_1',target=target)
                self._start_judge(target,'雷击',{'kind':'boundary_leiji_result','source':actor,'target':target})
        elif tag=='boundary_guidao':
            if a['type']!='decline_skill':
                new=self._pay_cards(actor,a['subcards'])[0];old=next(c for c in self.state['processing'] if c['uid']==f['judge_uid'])
                self.state['processing'].remove(old);self.state['processing'].append(new)
                # Explicit human ruling on 2026-10-06; do not silently add to other skills.
                self.state['hands'][actor].append(old);self._counts()
                self.event('card_played',actor=actor,source_skill=JIAO+'.skill_2',card_name=new['name'],card_uids=[new['uid']])
                self.event('card_obtained',actor=actor,target=actor,card_uids=[old['uid']],from_zone='鬼道原判定牌')
                self.event('judge_replaced',actor=actor,target=f['actor'],reason=f['reason'],card_uids=[new['uid']],old_card_uid=old['uid'])
                f['judge_uid']=new['uid']
            f['index']+=1;self.stack.append(f)
        else:raise ValueError('未知界限技能响应')
        return True
