"""Executable skill registry pinned to the user's exact source text."""
from pathlib import Path
import hashlib
import json
from itertools import combinations
from copy import deepcopy

IMPLEMENTED_GENERALS = {'standard.sun_quan', 'standard.huang_gai', 'standard.zhang_fei', 'standard.huang_zhong'}
IMPLEMENTED_GENERALS.add('limited.谋刘赪')
from .drafted_skills import GIDS,PINS,extend as drafted_extend
IMPLEMENTED_GENERALS.update(GIDS)
from .boundary_skills import GIDS as BOUNDARY_GIDS,PINS as BOUNDARY_PINS,extend as boundary_extend
IMPLEMENTED_GENERALS.update(BOUNDARY_GIDS)
from .ji_zhangchunhua import GID as JI_GID, PIN as JI_PIN
IMPLEMENTED_GENERALS.add(JI_GID)
REVISION = 'user_text_20261005'

class MissingSkillInfo(ValueError):
    pass

class SkillRuntime:
    def __init__(self, library):
        self.library = library

    def blockers(self, players):
        blockers = []
        for pid, p in players.items():
            if not p.get('alive') or p.get('skill_state') == 'none_confirmed_fixture':
                continue
            gid = p.get('general_id')
            if p.get('skill_state') != 'user_text_enabled' or gid not in IMPLEMENTED_GENERALS:
                blockers.append(f'{pid}.skills:未实现或未明确启用资料版本')
                continue
            entry = self.library.get_general(gid, product_id='wechat_miniprogram_target',
                ruleset_version=REVISION, mode_id='2v2', skill_revision=p.get('skill_revision'))
            if not entry:
                blockers.append(f'{pid}.skill_revision:版本不匹配')
                continue
            # A handler must never silently execute after imported wording changes.
            expected = SOURCE_HASHES[gid]
            if entry['source']['sha256'] != expected:
                blockers.append(f'{pid}.skills:文本已变更，需要修订执行器')
            if p.get('disabled_skills') or p.get('dynamic_skills'):
                blockers.append(f'{pid}.skills:动态/失效技能尚未覆盖')
            if gid=='limited.谋刘赪' and (not isinstance(p.get('marks'),dict) or type(p['marks'].get('椎')) is not int or p['marks']['椎']<0):
                blockers.append(f'{pid}.marks.椎:需要明确非负整数标记数')
        return blockers

    @staticmethod
    def has(state, actor, general_id):
        p = state['players'][actor]
        return p.get('skill_state') == 'user_text_enabled' and p.get('general_id') == general_id and p.get('skill_revision') == REVISION

    def validate_context(self, state, actor):
        for pid,p in state['players'].items():
            if p.get('alive') and self.has(state,pid,JI_GID):
                if type(p.get('ji_qingshi_used')) is not int or not 0<=p['ji_qingshi_used']<=2:
                    raise MissingSkillInfo(f'{pid}.ji_qingshi_used')
                for key in ('ji_empty_hand_seen','ji_qingjue_used','ji_skip_draw'):
                    if type(p.get(key)) is not bool:raise MissingSkillInfo(f'{pid}.{key}')
        if any(p.get('alive') and p.get('general_id') in GIDS for p in state['players'].values()):
            for key in ('phase_skill_used','round_skill_used'):
                if not isinstance(state.get(key),dict):raise MissingSkillInfo(key)
            if type(state.get('round_id')) is not int or state['round_id']<1:raise MissingSkillInfo('round_id')
            for pid,p in state['players'].items():
                if type(p.get('turn_disabled_nonlocked')) is not bool or type(p.get('zhichi_active')) is not bool:
                    raise MissingSkillInfo(f'{pid}.回合技能状态')
        if state['response_window']['active']:
            w = state['response_window']
            if w.get('kind') in {None,'slash'} and w.get('card_name') == '闪' and any(self.has(state,pid,'standard.huang_zhong') for pid in state['players']):
                if w.get('source') not in state['players']:
                    raise MissingSkillInfo('response_window.source（烈弓响应来源）')
                if self.has(state,w['source'],'standard.huang_zhong'):
                    for field in ('source_hand_count_at_target_specified','target_hand_count_at_target_specified'):
                        if type(w.get(field)) is not int or w[field] < 0:
                            raise MissingSkillInfo('response_window.' + field)
            return
        for gid in ('standard.sun_quan', 'standard.zhang_fei'):
            if self.has(state, actor, gid):
                if not state.get('phase_id') or not isinstance(state.get('skill_counters'), dict):
                    raise MissingSkillInfo('phase_id与当前阶段skill_counters')
                key = 'zhiheng' if gid == 'standard.sun_quan' else 'shemao'
                count = state['skill_counters'].get(key)
                if type(count) is not int or count < 0:
                    raise MissingSkillInfo(f'skill_counters.{key}')
        if self.has(state, actor, 'standard.huang_zhong'):
            for pid,p in state['players'].items():
                if p['alive'] and pid != actor and type(p.get('hand_count')) is not int:
                    raise MissingSkillInfo(f'players.{pid}.hand_count（烈弓条件）')

    def extend(self, state, actor, actions):
        actions=boundary_extend(state,actor,drafted_extend(state,actor,actions))
        w=state['response_window']
        if w.get('skill_choice','').startswith('ji_zch_'):
            return [{'candidate_id':f'A{i:03d}','actor':actor,'targets':[],**choice,'context':{'window_id':w['window_id']}} for i,choice in enumerate(w['choices'])]
        if w.get('skill_choice')=='liucheng_followup':
            actions.clear()
            for choice in w['choices']:
                actions.append({'candidate_id':f'A{len(actions):03d}','actor':actor,'targets':[],**choice,
                                'context':{'window_id':w['window_id']}})
            return actions
        if state['response_window']['active']:
            return actions
        hand = state['my_hand']
        def append(operation, skill, subcards, targets, **extra):
            actions.append({'candidate_id':f'A{len(actions):03d}', 'type':operation, 'actor':actor,
                'source_skill':skill,'subcards':list(subcards),'targets':list(targets), **extra})
        if self.has(state, actor, 'standard.sun_quan') and state['skill_counters']['zhiheng'] == 0:
            resources=hand+state['players'][actor]['equipment']
            if len(resources)>7:
                append('activate_skill','standard.sun_quan.skill_1',[],[],choices={'select_costs':True})
                return actions
            for size in range(1,len(resources)+1):
                for subset in combinations(resources,size):
                    append('activate_skill','standard.sun_quan.skill_1',[c['uid'] for c in subset],[],
                        choices={'draw_count':size},costs=[{'operation':'discard_card','cards':[c['uid'] for c in subset]}])
        if self.has(state, actor, 'standard.huang_gai'):
            append('activate_skill','standard.huang_gai.skill_1',[],[],
                costs=[{'operation':'lose_hp','amount':1}],choices={'draw_count':2})
        if self.has(state, actor, 'standard.zhang_fei') and state['skill_counters']['shemao'] == 0:
            for subset in combinations(hand,2):
                for pid,p in state['players'].items():
                    if pid != actor and p['alive']:
                        append('use_card','standard.zhang_fei.skill_2',[c['uid'] for c in subset],[pid],
                            effective_card_name='杀',virtual=True,ignore_distance=True,
                            quota_policy='count_normal_use')
                        from .equipment import equipment_name
                        if equipment_name(state,actor,'weapon')=='朱雀羽扇':
                            append('use_card','standard.zhang_fei.skill_2',[c['uid'] for c in subset],[pid],
                                effective_card_name='火杀',virtual=True,ignore_distance=True,
                                quota_policy='count_normal_use',conversion_equipment='朱雀羽扇')
        return actions

    @staticmethod
    def slash_quota_unlimited(state,actor):
        return SkillRuntime.has(state,actor,'standard.zhang_fei')

    @staticmethod
    def slash_no_distance(state,actor):
        return SkillRuntime.has(state,actor,'standard.huang_zhong')

    @staticmethod
    def slash_forbids_dodge(state,actor,target):
        return SkillRuntime.has(state,actor,'standard.huang_zhong') and len(state['my_hand']) - 1 >= state['players'][target]['hand_count']

# Filled from source at implementation time; changing import files cannot change these pins.
SOURCE_HASHES = {'standard.sun_quan': '76ba4df0b1ef35b14eb25ee9c6af4df9adda7dca7b6625418ee27f8f0bf0ba23', 'standard.huang_gai': 'cad7928c964fd023bd020e2e71fa275dbbfef1d14e5b2c2bbc700d121139fdb9', 'standard.zhang_fei': '722d397f77583d3e313c7a9bd43e4078e7672326aa63d9d0ac5868c8f17b3703', 'standard.huang_zhong': 'a0b971b09a991f9f9de856859a7b7b8edf11cd580488e1ae63de99507da784d1'}
SOURCE_HASHES['limited.谋刘赪']='f36cca4b2246b32dd7cb6181eef65eccf965934d84be288fffcfcf209686584d'
SOURCE_HASHES.update(PINS)
SOURCE_HASHES.update(BOUNDARY_PINS)

SOURCE_HASHES[JI_GID]=JI_PIN
