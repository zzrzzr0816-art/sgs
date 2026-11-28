"""Pinned Mou Liu Cheng: shared persistent Zhui marks and queued card followups."""
from .skills import SkillRuntime
from .tricks import TRICKS,DELAYED
from .rules import distance
from .equipment import equipment_name,attack_range

GID='limited.谋刘赪'
SLASH={'杀','火杀','雷杀'}

class LiuChengResolution:
    def _liucheng_target(self,actor,target,use_id):
        if not SkillRuntime.has(self.state,actor,GID):return
        use=self._use_records.get(use_id)
        if not use or use['actor']!=actor or target in use['targets']:return
        name=use['card_name']
        if name not in SLASH and name not in TRICKS-DELAYED:return
        use['targets'].add(target)
        mark=self.state['players'][actor]['marks'];before=mark['椎'];mark['椎']+=1
        self.event('mark_changed',actor=actor,mark='椎',before=before,after=mark['椎'],
                   reason='掠影' if name in SLASH else '莺舞',use_id=use_id,target=target)

    def _liucheng_finished(self,frame):
        actor=frame['actor'];use=self._use_records.get(frame['use_id'])
        if not use or not self.state['players'][actor]['alive'] or not SkillRuntime.has(self.state,actor,GID):return
        name=use['card_name']
        if name not in SLASH and name not in TRICKS-DELAYED:return
        marks=self.state['players'][actor]['marks']
        if marks['椎']<2:return
        before=marks['椎'];marks['椎']-=2
        skill=GID+('.skill_1' if name in SLASH else '.skill_2')
        self.event('mark_changed',actor=actor,mark='椎',before=before,after=marks['椎'],reason='skill_cost',source_skill=skill)
        self.event('skill_triggered',actor=actor,source_skill=skill,use_id=frame['use_id'])
        self._push('liucheng_followup',actor=actor,card_name='过河拆桥' if name in SLASH else '杀',source_skill=skill)
        self._push('draw',actor=actor,amount=1)

    def _liucheng_frame(self,frame):
        if frame['kind']!='liucheng_followup':return False
        actor=frame['actor'];name=frame['card_name']
        if not self.state['players'][actor]['alive']:return True
        choices=[{'type':'decline_skill','source_skill':frame['source_skill']}]
        for pid,p in self.state['players'].items():
            if pid==actor or not p['alive']:continue
            if name=='杀' and distance(self.state,actor,pid)>attack_range(self.state,actor):continue
            if name=='过河拆桥' and not (p['hand_count'] or p['equipment'] or p['judgment']):continue
            choices.append({'type':'use_card','effective_card_name':name,'targets':[pid],
                'virtual':True,'subcards':[],'source_skill':frame['source_skill'],
                'quota_policy':'ignore_limit_count_use' if name=='杀' else 'not_applicable'})
        if len(choices)>1:
            self._window(actor,actor,None,'skill_choice',frame)
            self.state['response_window'].update(skill_choice='liucheng_followup',source_skill=frame['source_skill'],
                followup_card=name,choices=choices)
        return True

    def _liucheng_response(self,action,w):
        if w.get('skill_choice')!='liucheng_followup':return False
        actor=action['actor'];self.state['response_window']={'active':False};self.status='ready'
        if action['type']=='decline_skill':
            self.event('skill_followup_declined',actor=actor,source_skill=w['frame']['source_skill']);return True
        name=action['effective_card_name'];target=action['targets'][0]
        use_id=self.event('card_using',actor=actor,card_name=name,card_uids=[],virtual=True,source_skill=action['source_skill'])
        self._push('finish_use',actor=actor,card_uids=[],use_id=use_id)
        if name=='杀':
            self.event('target_specified',actor=actor,target=target,use_id=use_id)
            if self.state['current_player']==actor and self.state['current_phase']=='play':self.state['slash_used']+=1
            self._push('slash',source=actor,target=target,amount=1+self.state['drunk'].pop(actor,0),use_id=use_id,
                card_name='杀',color=None,nature='normal',ignore_armor=equipment_name(self.state,actor,'weapon')=='青釭剑',
                forbid_dodge=False,source_hand_count=len(self.state['hands'][actor]),target_hand_count=len(self.state['hands'][target]))
        else:self._declare_trick(action,[],use_id)
        return True
