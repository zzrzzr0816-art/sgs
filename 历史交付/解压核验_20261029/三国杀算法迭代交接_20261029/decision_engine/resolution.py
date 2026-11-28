"""Explicit offline simulation. Never applies advisor suggestions to observed facts."""
from copy import deepcopy
from datetime import datetime, timezone, timedelta
from .engine import generate_legal_actions, SLASH
from .skills import SkillRuntime
from .rules import RuleLibrary
from pathlib import Path

from .equipment import EQUIPMENT,equipment_candidates,validate_equipment,equipment_name,effective_color
from .equipment_resolution import EquipmentResolution
from .trick_resolution import TrickResolution
from .tricks import TRICKS,validate_judgment
from .liucheng_resolution import LiuChengResolution
from .drafted_resolution import DraftedResolution
from .boundary_resolution import BoundaryResolution

from .ji_zhangchunhua import JiZhangChunHuaResolution

class ResolutionSimulator(JiZhangChunHuaResolution,BoundaryResolution,DraftedResolution,LiuChengResolution,TrickResolution,EquipmentResolution):
    def __init__(self, state):
        self.state = deepcopy(state)
        self.stack = []
        self.events = []
        self.status = 'ready'
        self.missing_fields = []
        self.serial = 0
        self.current_parent = None
        self._use_records={}
        self._event_use_ids={}
        self._ji_pending={}
        self._ji_tracking=False
        self.state.setdefault('deck', [])
        self.runtime = SkillRuntime(RuleLibrary(Path(__file__).resolve().parents[1]/'generals'))
        if any(p['alive'] and p['hp'] <= 0 for p in self.state['players'].values()):
            raise ValueError('初始濒死需要已知结算上下文，不能直接开始出牌')
        if self.runtime.blockers(self.state['players']):
            raise ValueError('模拟器只接受已实现技能或明确无技能fixture')
        if validate_equipment(self.state['players']) or validate_judgment(self.state['players']) or self.state.get('modifiers'):
            raise ValueError('无效装备、判定区或未支持修改器')
        if not isinstance(self.state.get('hands'), dict) or set(self.state['hands']) != set(self.state['players']):
            raise ValueError('离线模拟需要显式hands，不允许补造隐藏手牌')
        cards=[c for hand in self.state['hands'].values() for c in hand]+self.state.get('deck',[])+self.state.get('discard',[])+[c for p in self.state['players'].values() for zone in ('equipment','judgment') for c in p[zone]]
        ids=[c['uid'] for c in cards]
        if len(set(ids))!=len(ids): raise ValueError('模拟实体UID重复')
        self.state.setdefault('processing',[])
        self.state.setdefault('discard',[])
        if self.state.get('response_window', {}).get('active'):
            raise ValueError('模拟初始状态必须无窗口；已有窗口通过后续动作建立，不静默丢弃')
        self.state['response_window']={'active':False}
        self.state.setdefault('slash_used',0)
        self.state.setdefault('alcohol_used',0)
        self.state.setdefault('drunk',{})
        self.state.setdefault('phase_skill_used',{pid:[] for pid in self.state['players']})
        self.state.setdefault('round_skill_used',{})
        self.state.setdefault('round_id',1)
        self.state.setdefault('turn_damaged_roles',[])
        for p in self.state['players'].values():
            p.setdefault('zhichi_active',False);p.setdefault('turn_disabled_nonlocked',False)
        for p in self.state['players'].values():p.setdefault('chained',False)
        for p in self.state['players'].values():
            if p.get('general_id')=='ji.张春华':
                for key,default in (('ji_qingshi_used',0),('ji_empty_hand_seen',False),('ji_qingjue_used',False),('ji_skip_draw',False)):p.setdefault(key,default)
        self._counts()
        self._ji_tracking=True

    def _counts(self):
        for pid,p in self.state['players'].items():
            if self._ji_tracking and p.get('general_id')=='ji.张春华' and p.get('hand_count',0)>0 and not self.state['hands'][pid]:p['ji_empty_hand_seen']=True
            p['hand_count']=len(self.state['hands'][pid])

    def view(self, actor):
        view=deepcopy(self.state)
        view['my_hand']=deepcopy(self.state['hands'][actor])
        # Full hands exist only inside offline simulation, never exported as an observer's knowledge.
        view.pop('hands')
        view.pop('deck',None)
        return view

    def legal_actions(self, actor):
        if self.status in {'game_over','need_info','await_draw'}: return []
        if not self.state['players'][actor]['alive']: return []
        w=self.state['response_window']
        if w['active'] and w['actor']!=actor: return []
        if not w['active'] and (self.state['current_player']!=actor or self.state['current_phase']!='play'): return []
        view=self.view(actor)
        self.runtime.validate_context(view,actor)
        actions=self.runtime.extend(view,actor,generate_legal_actions(view,actor))
        if w.get('kind')=='rescue' and actor==w['target']:
            for c in self.state['hands'][actor]:
                if c['name']=='酒':
                    actions.append({'candidate_id':f'A{len(actions):03d}','type':'use_card','actor':actor,
                        'card_uid':c['uid'],'effective_card_name':'酒','targets':[actor],
                        'context':{'is_response':True,'window_id':w['window_id'],'remaining':w['remaining']}})
        return actions

    def event(self,timing,**fields):
        self.serial+=1
        self.events.append({'event_id':f'E{self.serial}', 'parent_event_id':self.current_parent,
                            'timing_id':timing,**fields})
        event_id=f'E{self.serial}'
        use_id=fields.get('use_id') or self._event_use_ids.get(self.current_parent)
        if use_id:self._event_use_ids[event_id]=use_id
        if timing=='damage_after' and fields.get('amount',0)>0 and fields.get('card_name')==self._use_records.get(use_id,{}).get('card_name'):
            for pending in self._ji_pending.get(use_id,[]):pending['damaged']=True
        if timing=='card_using':self._event_use_ids[event_id]=event_id
        if timing=='card_using':self._use_records[event_id]={'actor':fields['actor'],'card_name':fields['card_name'],'targets':set()}
        if timing=='target_specified':self._liucheng_target(fields['actor'],fields['target'],fields['use_id'])
        return event_id

    def apply(self, action):
        self.current_parent=None
        actor=action['actor']
        legal=self.legal_actions(actor)
        if action not in legal: raise ValueError('非法或过期动作；须来自当前legal_actions')
        if action['type']=='end_play_phase':
            self.state['current_phase']='discard'
            self.event('play_phase_finished',actor=actor)
            self.status='phase_finished'
            return
        if self.state['response_window']['active']:
            self._respond(action)
            self._run()
            return
        skill=action.get('source_skill')
        if action['type']=='recast_card':
            cards=self._take(actor,[action['card_uid']])
            self.state['discard'].extend(cards)
            self.event('card_recast',actor=actor,card_uids=[action['card_uid']])
            self._push('draw',actor=actor,amount=1)
        elif self._draft_apply(action):pass
        elif skill=='standard.sun_quan.skill_1' and action.get('choices',{}).get('select_costs'):
            frame={'event_id':self.event('skill_cost_selecting',actor=actor),'actor':actor,'selected':[]}
            self._zhiheng_select_window(frame)
        elif skill=='standard.sun_quan.skill_1':
            self.state['skill_counters']['zhiheng']+=1
            cards=self._pay_cards(actor,action['subcards'])
            self.state['discard'].extend(cards)
            self.event('cards_discarded',actor=actor,card_uids=action['subcards'],source_skill=skill)
            self._push('draw',actor=actor,amount=len(cards))
        elif skill=='standard.huang_gai.skill_1':
            self._push('draw',actor=actor,amount=2)
            self._push('lose_hp',target=actor,amount=1,source=actor)
        else:
            uids=action.get('subcards') or [action['card_uid']]
            cards=self._take(actor,uids)
            self.state['processing'].extend(cards)
            self.event('use_declared',actor=actor,card_name=action['effective_card_name'])
            use_id=self.event('card_using',actor=actor,card_name=action['effective_card_name'],card_uids=uids)
            self._push('finish_use',actor=actor,card_uids=uids,use_id=use_id)
            if action['effective_card_name'] in SLASH:
                self.state['slash_used']+=1
                if skill=='standard.zhang_fei.skill_2': self.state['skill_counters']['shemao']+=1
                amount=1+self.state['drunk'].pop(actor,0)
                from .skills import SkillRuntime
                for target in reversed(action['targets']):
                    self.event('target_specifying',actor=actor,target=target,use_id=use_id)
                    self.event('target_confirming',actor=target,source=actor,use_id=use_id)
                    self.event('target_specified',actor=actor,target=target,use_id=use_id)
                    self.event('target_confirmed',actor=target,source=actor,use_id=use_id)
                    forbidden=SkillRuntime.has(self.state,actor,'standard.huang_zhong') and len(self.state['hands'][actor])>=len(self.state['hands'][target])
                    self._push('slash',source=actor,target=target,amount=amount,use_id=use_id,
                               card_name=action['effective_card_name'],color=effective_color(cards),
                               nature={'火杀':'fire','雷杀':'thunder'}.get(action['effective_card_name'],'normal'),
                               ignore_armor=equipment_name(self.state,actor,'weapon')=='青釭剑',
                               forbid_dodge=forbidden,source_hand_count=len(self.state['hands'][actor]),
                               target_hand_count=len(self.state['hands'][target]))
            elif action['effective_card_name'] in EQUIPMENT:
                self._equip_card(actor,cards[0])
            elif action['effective_card_name']=='酒':
                self.state['alcohol_used']+=1
                self.state['drunk'][actor]=1
                self.event('alcohol_buff',actor=actor)
            elif action['effective_card_name'] in TRICKS:
                self._push('ji_declare_trick',action=deepcopy(action),cards=cards,use_id=use_id)
            elif action['effective_card_name']=='桃':
                self._push('ji_recover',target=action['targets'][0],source=actor,use_id=use_id)
            else: raise ValueError('主动牌效果未实现')
            self._ji_offer_use(action,use_id)
        self._run()

    def _take(self,actor,uids):
        hand=self.state['hands'][actor]
        cards=[next(c for c in hand if c['uid']==uid) for uid in uids]
        hand[:]=[c for c in hand if c['uid'] not in uids]
        self._counts()
        return cards

    def _push(self,kind,**data):
        event_id=self.event(kind+'_queued',**data)
        self.stack.append({'kind':kind,'event_id':event_id,**data})

    def _window(self,actor,target,card_name,kind,frame,remaining=1):
        self.event('response_opened',actor=actor,target=target,kind=kind)
        self.state['response_window']={'active':True,'window_id':f'W{self.serial}','actor':actor,'target':target,
            'required_operation':'use_card','card_name':card_name,'remaining':remaining,
            'kind':kind,'frame':frame,'source':frame.get('source'),
            'armor_attempted':frame.get('armor_attempted',False),'ignore_armor':frame.get('ignore_armor',False),
            'response_forbidden':frame.get('forbid_dodge',False),
            'source_hand_count_at_target_specified':frame.get('source_hand_count',0),
            'target_hand_count_at_target_specified':frame.get('target_hand_count',0),'deadline':(datetime.now(timezone.utc)+timedelta(seconds=30)).isoformat()}
        self.status='await_response'

    def _recover(self,target,source):
        p=self.state['players'][target]
        before=p['hp'];p['hp']=min(p['max_hp'],p['hp']+1)
        self.event('hp_recovered',target=target,source=source,amount=p['hp']-before)

    def _respond(self,action):
        w=self.state['response_window'];frame=w['frame'];actor=action['actor']
        self.current_parent=frame['event_id']
        if self._ji_response(action,w):return
        if self._boundary_response(action,w):return
        if self._draft_response(action,w):return
        if self._liucheng_response(action,w):return
        if self._trick_response(action,w):return
        if self._equipment_response(action,w):return
        if action['type']!='decline_response':
            cards=self._take(actor,action.get('subcards') or [action['card_uid']])
            self.state['discard'].extend(cards)
            self.event('card_using',actor=actor,card_name=action['effective_card_name'],card_uids=[c['uid'] for c in cards],is_response=True)
            if w['kind']=='rescue':self._recover(w['target'],actor)
        self.state['response_window']={'active':False}
        self.status='ready'
        if w['kind']=='slash':
            if action['type']=='decline_response':
                self._push('damage',**{k:v for k,v in frame.items() if k in ('source','target','amount','nature','ignore_armor','color','card_name','use_id')})
            else:
                self.event('slash_cancelled',target=w['target'],use_id=frame['use_id'])
                self._dodge_continuation(actor,frame)
        else:
            if self.state['players'][w['target']]['hp']>0:
                self.event('dying_finished',target=w['target'])
            else:
                # A successful peach can be followed by another peach from the same actor.
                if action['type']=='decline_response':frame['index']+=1
                self.stack.append(frame)

    def _run(self):
        while self.stack and not self.state['response_window']['active'] and self.status not in {'game_over','await_draw','need_info'}:
            frame=self.stack.pop();kind=frame['kind']
            self.current_parent=frame['event_id']
            target=frame.get('target')
            if self._ji_frame(frame):continue
            if self._boundary_frame(frame):continue
            if self._draft_frame(frame):continue
            if self._liucheng_frame(frame):continue
            if self._trick_frame(frame):continue
            if self._equipment_frame(frame):continue
            if kind=='slash':
                if not self.state['players'][target]['alive']:continue
                if self._draft_slash_before(frame):continue
                if self._slash_equipment_before(frame):continue
                if frame['forbid_dodge']:
                    self.event('response_forbidden',target=target,use_id=frame['use_id'])
                    self._push('damage',**{k:v for k,v in frame.items() if k in ('source','target','amount','nature','ignore_armor','color','card_name','use_id')})
                else:self._window(target,target,'闪','slash',frame)
            elif kind in {'damage','lose_hp'}:
                p=self.state['players'][target]
                if not p['alive']:continue
                if kind=='damage' and not frame.get('equipment_processed'):
                    if self._damage_equipment_before(frame):continue
                    frame['equipment_processed']=True
                if kind=='damage' and self._draft_damage_before(frame):continue
                if kind=='damage' and p['chained'] and frame.get('nature','normal')!='normal':
                    if not frame.get('chain_transfer'):
                        ring=self.state['seat_order'];start=ring.index(target)
                        others=(ring[start+1:]+ring[:start])
                        for pid in reversed(others):
                            if self.state['players'][pid]['alive'] and self.state['players'][pid]['chained']:
                                self._push('damage',source=frame['source'],target=pid,amount=frame['amount'],
                                           nature=frame['nature'],chain_transfer=True,card_name=frame.get('card_name'),use_id=frame.get('use_id'))
                    p['chained']=False
                    self.event('chain_changed',target=target,chained=False)
                p['hp']-=frame['amount']
                self.event('damage_after' if kind=='damage' else 'hp_lost',target=target,source=frame['source'],amount=frame['amount'],nature=frame.get('nature','normal'),card_name=frame.get('card_name'),use_id=frame.get('use_id') or self._event_use_ids.get(frame['event_id']))
                if kind=='damage':self._draft_damage_after(frame)
                if p['hp']<=0:
                    order=self.state.get('rescue_order')
                    self._push('dying',target=target,index=0,order=order)
                    if not isinstance(order,list) or sorted(order)!=sorted(self.state['players']):
                        self.status='need_info';self.missing_fields=['rescue_order：需明确目标平台的救援顺序']
            elif kind=='dying':
                if self.state['players'][target]['hp']>0:continue
                while frame['index']<len(frame['order']) and not self.state['players'][frame['order'][frame['index']]]['alive']:
                    frame['index']+=1
                if frame['index']>=len(frame['order']):self._death(target)
                else:self._window(frame['order'][frame['index']],target,'桃','rescue',frame,1-self.state['players'][target]['hp'])
            elif kind=='draw':
                actor=frame['actor']
                if not self.state['players'][actor]['alive']:continue
                deck=self.state.get('deck',[])
                if len(deck)<frame['amount']:
                    self.stack.append(frame);self.status='await_draw';self.missing_fields=['显式draw结果或已知牌堆（不猜抽到的牌、不自动洗牌）'];return
                drawn=deck[:frame['amount']];del deck[:frame['amount']]
                self.state['hands'][actor].extend(drawn);self._counts()
                self.event('cards_drawn',actor=actor,card_uids=[c['uid'] for c in drawn])
            elif kind=='finish_use':
                cards=[c for c in self.state['processing'] if c['uid'] in frame['card_uids']]
                self.state['processing'][:]=[c for c in self.state['processing'] if c['uid'] not in frame['card_uids']]
                self.state['discard'].extend(cards)
                self.event('use_finished',actor=frame['actor'],use_id=frame['use_id'])
                self._liucheng_finished(frame)
                self._ji_finish_use(frame)
            else:raise ValueError(f'未知事件: {kind}')
        if not self.stack and not self.state['response_window']['active'] and self.status not in {'game_over','phase_finished','need_info','await_draw'}:self.status='ready'

    def _death(self,target):
        p=self.state['players'][target];p['alive']=False
        for card in list(p['equipment']):self._remove_equipment(target,card['uid'])
        self.state['discard'].extend(p['judgment']);p['judgment']=[]
        self.state['discard'].extend(self.state['hands'][target]);self.state['hands'][target]=[];self._counts()
        self.event('player_died',target=target)
        if any(not any(self.state['players'][pid]['alive'] for pid in team) for team in self.state['teams']):
            self.status='game_over';self.state['response_window']={'active':False}
            self.event('game_over',losing_team=next(team for team in self.state['teams'] if not any(self.state['players'][pid]['alive'] for pid in team)))
            return
        team=next(t for t in self.state['teams'] if target in t)
        survivor=next((pid for pid in team if self.state['players'][pid]['alive']),None)
        if survivor:self._push('draw',actor=survivor,amount=1)

    def inject_effect(self, operation, target, amount, source=None):
        """Explicit test/replay effect input, separate from card-use inference."""
        if self.status != 'ready' or self.stack or self.state['response_window']['active']:
            raise ValueError('已有结算，不允许插入未关联的外部效果')
        if operation not in {'damage', 'lose_hp'} or target not in self.state['players'] or not self.state['players'][target]['alive']:
            raise ValueError('效果类型/目标无效')
        if type(amount) is not int or amount <= 0 or (source is not None and source not in self.state['players']):
            raise ValueError('效果数量/来源无效')
        self._push(operation, target=target, amount=amount, source=source)
        self._run()

    def reshuffle_discard(self,seed):
        """Explicit offline input: reshuffle only discard, never hands or processing."""
        if self.status!='await_draw' or not self.state['discard']:raise ValueError('无待补充牌堆的结算或弃牌堆为空')
        import random
        cards=self.state['discard'];random.Random(seed).shuffle(cards)
        self.state['deck'].extend(cards);self.state['discard']=[]
        self.event('deck_reshuffled',count=len(cards))
        self.status='ready';self.missing_fields=[];self._run()

    def provide_draw_cards(self,cards):
        if self.status!='await_draw':raise ValueError('当前没有等待摸牌结果')
        amount=self.stack[-1]['amount']-len(self.state['deck'])
        if len(cards)!=amount:raise ValueError('摸牌结果数量不符')
        used={c['uid'] for hand in self.state['hands'].values() for c in hand}
        used.update(c['uid'] for zone in ('deck','discard','processing') for c in self.state.get(zone,[]))
        used.update(c['uid'] for p in self.state['players'].values() for zone in ('equipment','judgment') for c in p[zone])
        used.update(c['uid'] for c in self.state.get('harvest_pool',[]))
        ids=[c['uid'] for c in cards]
        if len(set(ids))!=len(ids) or any(uid in used for uid in ids):raise ValueError('摸牌实体UID冲突')
        self.state['deck'].extend(deepcopy(cards))
        self.status='ready';self.missing_fields=[];self._run()

    def provide_rescue_order(self, order):
        if self.status != 'need_info' or not self.stack or self.stack[-1]['kind'] != 'dying':
            raise ValueError('当前未等待救援顺序')
        if not isinstance(order, list) or sorted(order) != sorted(self.state['players']):
            raise ValueError('救援顺序必须包含四名稳定玩家且不重复')
        self.stack[-1]['order'] = list(order)
        self.state['rescue_order'] = list(order)
        self.status = 'ready'; self.missing_fields = []; self._run()

    def begin_play_phase(self, actor, phase_id):
        if self.status not in {'ready', 'phase_finished'} or self.stack or self.state['response_window']['active']:
            raise ValueError('尚有结算，不能切换阶段')
        if not self.state['players'][actor]['alive'] or not phase_id or phase_id == self.state.get('phase_id'):
            raise ValueError('新阶段必须使用新ID及存活玩家')
        self.state['current_player'] = actor
        self.state['current_phase'] = 'play'
        self.state['phase_id'] = phase_id
        self.state['slash_used'] = 0
        self.state['skill_counters'] = {'zhiheng': 0, 'shemao': 0}
        self.state['phase_skill_used'][actor]=[]
        self.status = 'ready'
        self.event('play_phase_started', actor=actor, phase_id=phase_id)

    def begin_turn(self, actor, turn_id, first_normal_turn=False):
        """Restricted normal turn: these four generals have no prepare/judge/draw triggers."""
        from .rules import normal_draw_count
        if self.status not in {'ready', 'phase_finished'} or self.stack or self.state['response_window']['active']:
            raise ValueError('存在未结束结算')
        if not self.state['players'][actor]['alive']:
            raise ValueError('死亡玩家没有正常回合')
        position = self.state['players'][actor].get('initial_position')
        if position not in {1, 2, 3, 4}:
            raise ValueError('正常摸牌需要稳定初始位置')
        self.state['current_player'] = actor
        self.state['turn_damaged_roles']=[]
        for p in self.state['players'].values():p['ji_qingshi_used']=0;p['ji_empty_hand_seen']=False
        for p in self.state['players'].values():p['zhichi_active']=False;p['turn_disabled_nonlocked']=False
        self.state['alcohol_used'] = 0
        self.state['drunk'].pop(actor, None)
        self.state['current_phase'] = 'prepare'
        self.state['turn_skips'] = {}
        self.status = 'ready'
        self.event('turn_started', actor=actor, turn_id=turn_id)
        self.event('prepare_phase_started', actor=actor)
        self._push('normal_judge',actor=actor,turn_id=turn_id,amount=normal_draw_count(position,first_normal_turn))
        self._boundary_prepare(actor)
        self._run()

    def finish_turn(self, discard_uids):
        if self.status != 'phase_finished' or self.stack or self.state['response_window']['active']:
            raise ValueError('必须先结束出牌阶段')
        actor = self.state['current_player']
        hp = self.state['players'][actor]['hp']
        needed = max(0, len(self.state['hands'][actor]) - max(0, hp))
        if len(discard_uids) != needed or len(set(discard_uids)) != len(discard_uids):
            raise ValueError('弃牌数量不符')
        owned = {c['uid'] for c in self.state['hands'][actor]}
        if not set(discard_uids) <= owned:
            raise ValueError('弃牌不属于当前玩家')
        if discard_uids:
            self.state['discard'].extend(self._take(actor, discard_uids))
            self.event('cards_discarded', actor=actor, card_uids=list(discard_uids), reason='hand_limit')
        self.state['drunk'].pop(actor, None)
        self.state['current_phase'] = 'finish'
        self.event('finish_phase_started', actor=actor)
        self.status='ready'
        self._draft_finish_turn(actor)
