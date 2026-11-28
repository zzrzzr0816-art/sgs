"""Shared card effects, response continuations and equipment hooks.

All choices are external actions. No tactical defaults or character branches.
"""
from .card_scope import CARD_EFFECT_SCOPES

def error(message):
    from .core import RuleError
    return RuleError(message)


class CardRulesMixin:
    def effect_selection_cards(self,name,target):
        if name not in CARD_EFFECT_SCOPES: raise error('Card needs explicit selection scope')
        return self.cards_in_zones(target,CARD_EFFECT_SCOPES[name])
    TRICKS={'决斗','万箭齐发','南蛮入侵','桃园结义','五谷丰登','无中生有',
        '过河拆桥','顺手牵羊','火攻','借刀杀人','铁索连环','乐不思蜀','兵粮寸断','闪电'}

    def weapon_name(self,player):
        if player not in self.players: return None
        uid=self.players[player].equipment_slots.get('weapon')
        return self.cards[uid].printed_name if uid else None

    def armor_name(self,player,source=None):
        permission=getattr(self,'_active_skill_use_permission',None) or {}
        if source and (self.weapon_name(source)=='青釭剑' or self.standard_runtime.query(self,'ignore_armor',source,False)
                       or player in (self.standard_runtime.query(self,'ignore_armor_against',source,[]) or [])
                       or (permission.get('owner')==source and permission.get('ignore_armor'))):
            return None
        uid=self.players[player].equipment_slots.get('armor')
        if uid: return self.cards[uid].printed_name
        # A skill may treat the owner as wearing an armor while the slot is
        # empty ("始终视为你装备着【八卦阵】"). The name comes from character IR.
        return self.standard_runtime.query(self,'virtual_armor',player,None)

    def set_chained(self,player,value):
        if not isinstance(value,bool) or not self.players[player].alive: raise error('Invalid chain state')
        e=self._new('CHAIN_STATE',target=player,payload={'old':self.players[player].chained,'value':value})
        self._stage(e,'BEFORE_CHAIN_CHANGE')
        if not e.cancelled:
            self.players[player].chained=e.payload['value']; self._stage(e,'CHAIN_CHANGE_APPLY')
        self._end(e)

    def continue_chains(self):
        while self.pending_chains and not self.resolution_stack and not self.match_state['ended']:
            chain=self.pending_chains[0]
            if not chain['targets']:
                self.pending_chains.pop(0); continue
            target=chain['targets'].pop(0)
            if not self.players[target].alive or not self.players[target].chained: continue
            root=next(e for e in self.events if e.event_id==chain['parent_event'])
            self.event_stack.append(root)
            try:
                self.damage(chain['source'],target,chain['amount'],chain['nature'],chain['card'],chain['skill'],
                    chain['card_view'],chain['subcards'],chain['card_use'],propagated=True)
            finally: self.event_stack.pop()
        if self.match_state['ended']: self.pending_chains.clear()

    def install_card_rules(self):
        def damage_hook(w,e):
            name=e.payload.get('card_view',{}).get('name')
            # A skill-declared use may ignore the target's armor. The flag rides
            # on the card view because damage can resolve after the declaring
            # skill returned (a slash may suspend for the dodge window).
            armor=None if e.payload.get('card_view',{}).get('ignore_armor') else \
                w.armor_name(e.target,e.source if name in ('杀','火杀','雷杀') else None)
            if armor=='藤甲':
                if name in ('杀','南蛮入侵','万箭齐发'):
                    e.cancelled=True; e.payload['prevented_by']='藤甲'
                elif e.payload['nature']=='FIRE': e.payload['amount']+=1
            if name in ('杀','火杀','雷杀') and not e.payload.get('propagated') and w.weapon_name(e.source)=='古锭刀' and not w.cards_in(e.target,'手牌'):
                e.payload['amount']+=1
            ice_cards=[c for c in w.cards_in(e.target,'区域内的牌') if w.locate(c)[0] in ('HAND','EQUIPMENT')]
            if name in ('杀','火杀','雷杀') and not e.payload.get('propagated') and w.weapon_name(e.source)=='寒冰剑' and ice_cards:
                choice=w.equipment_choice(e.source,'寒冰剑',e,{'type':'prevent_damage_and_discard','target':e.target,'candidates':ice_cards})
                if choice:
                    cards=choice.get('cards',[]) if isinstance(choice,dict) else []
                    allowed=ice_cards
                    if len(cards)!=min(2,len(allowed)) or len(set(cards))!=len(cards) or any(c not in allowed for c in cards): raise error('Ice sword must discard up to two target cards')
                    e.cancelled=True
                    w.move_cards(cards,'DISCARD_PILE',reason='discard',actor=e.source)
            if armor=='白银狮子': e.payload['amount']=min(1,e.payload['amount'])
        def bow(w,e):
            if w.weapon_name(e.source)!='麒麟弓' or e.payload.get('propagated') or e.payload.get('card_view',{}).get('name') not in ('杀','火杀','雷杀'): return
            cards=[c for c in w.players[e.target].equipment_slots.values() if w.cards[c].category.startswith('坐骑')]
            if not cards: return
            choice=w.equipment_choice(e.source,'麒麟弓',e,{'type':'discard_one_mount','target':e.target,'candidates':cards})
            if choice:
                uid=choice.get('card') if isinstance(choice,dict) else choice
                if uid not in cards: raise error('Bow must select target mount')
                w.move_cards([uid],'DISCARD_PILE',reason='discard',actor=e.source)
        def dual(w,e):
            if w.weapon_name(e.source)!='雌雄双股剑' or e.payload.get('card_view',{}).get('name') not in ('杀','火杀','雷杀'): return
            genders=[w.gender_of(p) for p in (e.source,e.target)]
            if None in genders or genders[0]==genders[1]: return
            choice=w.equipment_choice(e.source,'雌雄双股剑',e,{'type':'activate_or_pass','target':e.target})
            if not choice: return
            hand=w.cards_in(e.target,'手牌')
            if not hand: w.draw(e.source,1,reason='dual_swords'); return
            decision=w.equipment_choice(e.target,'雌雄双股剑',e,{'type':'discard_or_source_draw','candidates':hand})
            if decision is False or decision=='draw': w.draw(e.source,1,reason='dual_swords')
            else:
                uid=decision.get('card') if isinstance(decision,dict) else decision
                if uid not in hand: raise error('Dual swords requires own hand card')
                w.move_cards([uid],'DISCARD_PILE',reason='discard',actor=e.target)
        def lion_loss(w,e):
            for uid,old in e.payload['from'].items():
                if old[0]=='EQUIPMENT' and w.cards[uid].printed_name=='白银狮子' and tuple(e.payload['to'])!=tuple(old) and w.players[old[1]].alive:
                    w.recover(old[1],source=old[1])
        self.triggers.register('DAMAGE_MODIFY','card.equipment.damage',damage_hook,priority=100)
        self.triggers.register('AFTER_CARD_MOVE','card.equipment.lion',lion_loss)
        self.triggers.register('AFTER_DAMAGE','card.equipment.bow',bow)
        self.triggers.register('TARGET_CONFIRMED','card.equipment.dual',dual)
        self._native_skill_ids.update({'card.equipment.damage','card.equipment.lion','card.equipment.bow','card.equipment.dual'})

    def equipment_choice(self,player,name,event,request):
        from .standard_runtime import SkillChoiceRequired
        key=player+':card.'+name
        choices=self._skill_choices.get(key,[])
        if not choices: raise SkillChoiceRequired(player,'card.'+name,event,request,world=self)
        return choices.pop(0)

    def axe_choice(self,e,p):
        source=p['source']; weapon=self.players[source].equipment_slots.get('weapon')
        candidates=[c for c in self.cards_in(source,'区域内的牌') if self.locate(c)[0] in ('HAND','EQUIPMENT') and c!=weapon]
        if len(candidates)<2: return False
        choice=self.equipment_choice(source,'贯石斧',e,{'type':'discard_two_for_hit','candidates':candidates})
        if not choice: return False
        cards=choice.get('cards',[]) if isinstance(choice,dict) else []
        if len(cards)!=2 or len(set(cards))!=2 or any(c not in candidates for c in cards): raise error('Axe cost is two hand/equipment cards excluding itself')
        self.move_cards(cards,'DISCARD_PILE',reason='discard',actor=source)
        return True

    def validate_trick(self,player,name,targets,view):
        if any(t not in self.players or not self.players[t].alive for t in targets) or len(set(targets))!=len(targets):
            raise error('Trick requires distinct living targets')
        if name in ('万箭齐发','南蛮入侵','桃园结义','五谷丰登'): return
        if name=='铁索连环':
            if len(targets)>2: raise error('Iron chain has at most two targets')
            return
        if name=='借刀杀人':
            if len(targets)!=2 or targets[0]==player or not self.players[targets[0]].equipment_slots.get('weapon') or targets[0]==targets[1] or self.distance(targets[0],targets[1])>self.attack_range(targets[0]):
                raise error('Borrowed sword requires armed other player and a victim in their range')
            return
        if name=='决斗' and len(targets)>1 and len(targets)<=1+view.get('extra_target_count',0):
            for target in targets:self.validate_trick(player,name,[target],{**view,'extra_target_count':0})
            return
        if len(targets)!=1: raise error('Exactly one trick target required')
        target=targets[0]
        if name in ('无中生有','闪电'):
            if target!=player: raise error('Trick requires self target')
        elif name!='火攻' and target==player: raise error('Trick cannot target self')
        if name in ('过河拆桥','顺手牵羊') and not self.effect_selection_cards(name,target): raise error('Target has no cards in effect scope')
        if name=='火攻' and not self.cards_in(target,'手牌'): raise error('Fire attack target needs hand cards')
        if name in ('顺手牵羊','兵粮寸断') and not view.get('distance_unlimited') and not self.standard_runtime.query(self,'trick_distance_unlimited',player,False) and self.distance(player,target)>1:
            exempt=list(self.standard_runtime.query(self,'trick_distance_unlimited_against',player,None) or [])
            if target not in exempt:
                raise error('Trick target out of distance one')
        if name in ('乐不思蜀','兵粮寸断','闪电') and any(self.effective(c,'name',target)==name for c in self.zones[('JUDGE',target,None)]):
            raise error('Duplicate delayed trick')

    def begin_slash(self,e,targets):
        if len(set(targets))!=len(targets): raise error('Redirected slash targets must remain distinct')
        self.pending_uses[e.event_id]={'event':e.event_id,'name':e.payload['name'],'source':e.source,'target':targets[0],
            'remaining_targets':targets[1:],'window':None}
        self.apply_slash_target(e)

    def apply_slash_target(self,e):
        p=self.pending_uses[e.event_id]; target=p['target']; view=e.payload['card_view']
        if not self.players[target].alive:
            self.next_slash_target(e);return
        e.payload['current_target']=target
        self._stage(e,'TARGET_EFFECT_BEGIN')
        if self.black_slash_prevented(target,view,e.source):
            self._stage(e,'CARD_EFFECT_PREVENTED'); self.next_slash_target(e); return
        flags=e.payload.get('target_flags',{}).get(target,{})
        if e.payload.get('no_response'):
            # 整张牌“不能被响应”（往烈/奇才等）：所有目标都无法用【闪】响应。
            flags={'no_response':True}
        if flags.get('effect_nullified'):
            self._stage(e,'CARD_EFFECT_PREVENTED');self.next_slash_target(e);return
        if flags.get('no_response') or flags.get('no_dodge'):
            self.damage(e.source,target,amount=1+e.payload.get('damage_bonus',0),
                nature={'火杀':'FIRE','雷杀':'THUNDER'}.get(p['name'],'NORMAL'),card=e.card,card_view=view,
                subcards=e.payload['subcards'],card_use=e.event_id)
            if self.resolution_stack:
                p['waiting_dying']=True; p['window']=None; self.suspend_trick(e)
            else: self.next_slash_target(e)
            return
        window=self.open_response(target,'闪','use_card',total_required=self.standard_runtime.query(self,'slash_response_count',e.source,1))
        p['window']=window.window_id; self.suspend_trick(e)

    def next_slash_target(self,e):
        p=self.pending_uses[e.event_id]; self._stage(e,'TARGET_EFFECT_END')
        remaining=p['remaining_targets']
        while remaining and not self.players[remaining[0]].alive: remaining.pop(0)
        if remaining and not self.match_state['ended']:
            p['target']=remaining.pop(0); p.pop('waiting_dying',None); self.apply_slash_target(e)
        else: self._finish_use(e)

    def suspend_trick(self,e):
        e.status='SUSPENDED'
        if self.event_stack and self.event_stack[-1] is e: self.event_stack.pop()

    def begin_trick(self,e):
        name=e.payload['name']; targets=list(e.payload['targets'])
        if e.payload.get('effect_nullified_card'):
            # 技能已声明整张牌无效：仍算使用，但不产生任何目标效果。
            self._stage(e,'TRICK_EFFECT_NULLIFIED')
            for uid in e.payload.get('subcards') or []:
                if self.locate(uid)[0]=='PROCESSING':
                    self.move_cards([uid],'DISCARD_PILE',reason='effect_nullified')
            self._finish_use(e); return
        if name=='铁索连环' and not targets:
            self._stage(e,'CARD_RECAST'); self.draw(e.source,1,reason='recast'); self._finish_use(e); return
        if not targets:
            # 全体目标被禁止指定或已死亡（帷幕、免疫、阵亡）时，锦囊仍算被使用，
            # 但不产生任何目标效果；不能按“缺少目标”崩溃。
            self._finish_use(e); return
        if name in ('乐不思蜀','兵粮寸断','闪电'):
            if len(e.payload['subcards'])!=1: raise error('Delayed trick requires a physical carrier')
            carrier=e.payload['subcards'][0]
            self.delayed_cards[carrier]={'name':name,'source':e.source,'use_id':e.event_id}
            self.move_cards([carrier],'JUDGE',targets[0],reason='delayed_trick')
            self._finish_use(e); return
        pending={'catalog':True,'event':e.event_id,'name':name,'source':e.source,'target':targets[0],
            'remaining_targets':targets[1:],'window':None,'null_windows':[],'null_history':[],
            'negated':False,'borrow_victim':targets[1] if name=='借刀杀人' else None}
        if name=='借刀杀人': pending['remaining_targets']=[]
        if name=='五谷丰登': pending['pool']=self.take_top_cards(len(targets),reason='harvest')
        self.pending_uses[e.event_id]=pending
        self.begin_target_effect(e)

    def begin_target_effect(self,e):
        p=self.pending_uses[e.event_id]
        e.payload['current_target']=p['target']
        self._stage(e,'TARGET_EFFECT_BEGIN')
        if e.payload.get('target_flags',{}).get(p['target'],{}).get('effect_nullified'):
            self._stage(e,'CARD_EFFECT_PREVENTED');self.next_trick_target(e);return
        p['negated']=False; p['null_history']=[]
        self.open_nullifications(e)

    def open_nullifications(self,e):
        p=self.pending_uses[e.event_id]; p['stage']='NULLIFICATION'; p['null_windows']=[]
        if e.payload.get('no_response'):
            # 不能被响应的锦囊不打开【无懈可击】窗口，直接结算效果。
            p['negated']=False; self.apply_trick(e); return
        previous=p['null_history'][-1] if p['null_history'] else None
        for player in self.seat_order:
            if not self.players[player].alive: continue
            w=self.open_response(player,'无懈可击','use_card',chain_parent=previous)
            w.source_event=previous or e.event_id
            p['null_windows'].append(w.window_id)
        self.suspend_trick(e)

    def respond_catalog(self,window_id,uid):
        p=next((p for p in self.pending_uses.values() if p.get('catalog') and (window_id in p.get('null_windows',[]) or p.get('window')==window_id)),None)
        if p is None: return False
        w=next(w for w in self.response_windows if w.window_id==window_id)
        if w.result is not None: raise error('Response window already closed')
        if self.resolution_stack: raise error('Dying resolution must finish first')
        e=next(e for e in self.events if e.event_id==p['event'])
        view=self.card_view(uid,w.responder) if uid is not None else None
        materials=uid.get('subcards',[]) if isinstance(uid,dict) else [uid] if uid else []
        zones=uid.get('allowed_material_zones',['HAND']) if isinstance(uid,dict) else ['HAND']
        if uid is not None and (not self.response_matches(view['name'],w.requested_response) or any(self.locate(c)[1]!=w.responder or self.locate(c)[0] not in zones for c in materials)):
            raise error('Illegal response')
        self.event_stack.append(e); e.status='RESOLVING'
        if p['name']=='借刀杀人' and p['stage']=='EFFECT' and uid is not None:
            w.result=uid; p['authorized_slash']=uid; p['stage']='BORROW_CHILD'; p['window']=None
            self.use_card(w.responder,uid,[p['borrow_victim']],borrow_id=e.event_id)
            if e.event_id in self.pending_uses: self.suspend_trick(e)
            return True
        response=self._new('CARD_RESPONSE',w.responder,payload={'window_id':window_id,'name':view['name'] if view else None,
            'card_view':view or {},'subcards':materials,'operation':w.operation,'responds_to':p.get('null_history',[])[-1] if p.get('null_history') else e.event_id},card=uid if isinstance(uid,str) else None)
        if p['stage']=='NULLIFICATION' and p['null_history']: response.parent_event=p['null_history'][-1]
        self._response_lifecycle(e,p,w,uid,response,catalog=True)
        return True

    def _after_catalog_response(self,e,p,w,uid,response):
        if p['stage']=='NULLIFICATION':
            if uid is not None:
                p['negated']=not p['negated']; p['null_history'].append(response.event_id)
                for other in self.response_windows:
                    if other.window_id in p['null_windows'] and other.result is None: other.result='SUPERSEDED'
                self.open_nullifications(e)
            elif all(next(w for w in self.response_windows if w.window_id==wid).result is not None for wid in p['null_windows']):
                if p['negated']:
                    if p.get('delayed'):
                        if p['name']=='闪电': self.pass_lightning(e.card,p['target'])
                        else: self.move_cards([e.card],'DISCARD_PILE',reason='delayed_nullified')
                    self._stage(e,'TRICK_EFFECT_NULLIFIED'); self.next_trick_target(e)
                else: self.apply_trick(e)
            else: self.suspend_trick(e)
        else:
            self.finish_trick_response(e,p,w,uid)

    def finish_borrowed(self,use_id):
        if use_id not in self.pending_uses: return
        e=next(e for e in self.events if e.event_id==use_id)
        if not self.event_stack or self.event_stack[-1] is not e: self.event_stack.append(e)
        self.next_trick_target(e)

    def apply_trick(self,e):
        p=self.pending_uses[e.event_id]; name=p['name']; target=p['target']
        if not self.players[target].alive:
            self.next_trick_target(e); return
        p['stage']='EFFECT'; p['null_windows']=[]
        if name in ('万箭齐发','南蛮入侵','决斗','借刀杀人'):
            immune=self.standard_runtime.query(self,'card_effect_immune',target,[])
            if name in (immune or []):
                # The card still targets this player; only its effect on that
                # player is void, so "becomes target" triggers have already run.
                e.payload['prevented_by']='card_effect_immune'
                e.payload.setdefault('effect_immune_targets',[]).append(target)
                self._stage(e,'CARD_EFFECT_PREVENTED'); self.next_trick_target(e); return
            armor=self.armor_name(target,e.source)
            if name in ('万箭齐发','南蛮入侵') and armor=='藤甲':
                self._stage(e,'CARD_EFFECT_PREVENTED'); self.next_trick_target(e); return
            requested='闪' if name=='万箭齐发' else '杀'
            required=self._numeric_rule('duel_response_count',1,e.source) if name=='决斗' else 1
            if e.payload.get('no_response') and name!='借刀杀人':
                # 整张牌不能被响应：目标无法作出响应，直接按“未响应”结算伤害。
                if name=='决斗': e.payload.update(duel_winner=e.source,duel_loser=target)
                self.damage(e.source,target,card=e.card,card_view=e.payload['card_view'],
                    subcards=e.payload.get('subcards'),card_use=e.event_id)
                if self.resolution_stack:
                    p['window']=None;p['waiting_dying']=True;self.suspend_trick(e)
                else: self.next_trick_target(e)
                return
            window=self.open_response(target,requested,'use_card' if name=='借刀杀人' else 'play_card',total_required=required)
            p['window']=window.window_id; self.suspend_trick(e); return
        if name in ('过河拆桥','顺手牵羊','五谷丰登'):
            if name != '五谷丰登' and not self.effect_selection_cards(name,target):
                # 目标在结算前失去了全部可选项（如谦雅交空手牌）：效果直接落空。
                self.next_trick_target(e); return
            p['awaiting_card_selection']=True
            p['selection_player']=target if name=='五谷丰登' else e.source
            self.suspend_trick(e); return
        if name=='火攻':
            # The target must reveal a hand card; if it lost its last hand card
            # between target validation and resolution (for example by
            # nullifying with it) the effect simply has nothing to reveal.
            if not self.cards_in(target,'手牌'):
                self.next_trick_target(e); return
            p['stage']='FIRE_REVEAL'; self.suspend_trick(e); return
        before=self.pending_ids()
        if name=='无中生有': self.draw(target,2,reason='ex_nihilo')
        elif name=='桃园结义': self.recover(target,source=e.source)
        elif name=='铁索连环': self.set_chained(target,not self.players[target].chained)
        elif p.get('delayed'):
            self.apply_delayed(e)
            return
        else: raise error('Unknown catalog effect')
        dependencies=self.pending_ids()-before
        if self.resolution_stack or dependencies:
            p.update(continuation='TRICK_NEXT',dependencies=list(dependencies))
            self.suspend_trick(e);return
        self.next_trick_target(e)

    def finish_trick_response(self,e,p,w,uid):
        name=p['name']; source=e.source; target=p['target']
        if uid is not None and w.remaining_required>1:
            nxt=self.open_response(w.responder,w.requested_response,w.operation,chain_parent=w.window_id,total_required=w.total_required,remaining_required=w.remaining_required-1)
            p['window']=nxt.window_id; self.suspend_trick(e); return
        if name=='决斗' and uid is not None:
            opponent=source if w.responder==target else target
            nxt=self.open_response(opponent,'杀','play_card',chain_parent=w.window_id,total_required=self._numeric_rule('duel_response_count',1,w.responder))
            p['window']=nxt.window_id; self.suspend_trick(e); return
        if name=='借刀杀人' and p['stage']!='BORROW_DODGE':
            if uid is None:
                weapon=self.players[target].equipment_slots.get('weapon')
                if weapon: self.move_cards([weapon],'HAND',source,reason='obtain',actor=source)
                self.next_trick_target(e)
            else:
                p['stage']='BORROW_DODGE'; p['borrow_slash']=self.card_view(uid,target)
                nxt=self.open_response(p['borrow_victim'],'闪','use_card'); p['window']=nxt.window_id
                self.suspend_trick(e)
            return
        if p['stage']=='BORROW_DODGE':
            if uid is None:
                self.damage(target,p['borrow_victim'],nature={'火杀':'FIRE','雷杀':'THUNDER'}.get(p['borrow_slash']['name'],'NORMAL'),card_view=p['borrow_slash'])
        elif uid is None:
            actual_target=w.responder if name=='决斗' else target
            actual_source=(target if actual_target==source else source) if name=='决斗' else source
            if name=='决斗':e.payload.update(duel_winner=actual_source,duel_loser=actual_target)
            self.damage(actual_source,actual_target,card=e.card,card_view=e.payload['card_view'],subcards=e.payload.get('subcards'),card_use=e.event_id)
        if self.resolution_stack:
            p['window']=None; p['waiting_dying']=True; self.suspend_trick(e)
        else: self.next_trick_target(e)

    def next_trick_target(self,e):
        p=self.pending_uses[e.event_id]
        if self.pending_chains:
            self.continue_chains()
            if self.resolution_stack:
                p['window']=None; p['waiting_dying']=True; self.suspend_trick(e); return
        self._stage(e,'TARGET_EFFECT_END')
        remaining=p['remaining_targets']
        while remaining and not self.players[remaining[0]].alive: remaining.pop(0)
        if remaining and not self.match_state['ended']:
            p['target']=remaining.pop(0); p.pop('waiting_dying',None); self.begin_target_effect(e)
        else:
            if p.get('pool'):
                self.move_cards([uid for uid in p['pool'] if self.locate(uid)[0]=='PROCESSING'],'DISCARD_PILE',reason='harvest_cleanup')
            if p.get('delayed'):
                self.pending_uses.pop(e.event_id); self._stage(e,'DELAYED_TRICK_END'); self._end(e)
                if not self.resolution_stack and not self.match_state['ended']: self.begin_delayed(p['target'],p['delayed_remaining'])
            else: self._finish_use(e)

    def choose_trick_card(self,player,use_id,uid):
        p=self.pending_uses.get(use_id)
        if not p or not p.get('awaiting_card_selection') or p['selection_player']!=player: raise error('Wrong card choice owner')
        candidates=p['pool'] if p['name']=='五谷丰登' else self.effect_selection_cards(p['name'],p['target'])
        if uid not in candidates: raise error('Invalid selected card')
        e=next(e for e in self.events if e.event_id==use_id); self.event_stack.append(e)
        if p['name']=='过河拆桥': self.move_cards([uid],'DISCARD_PILE',reason='discard',actor=player)
        else: self.move_cards([uid],'HAND',player,reason='obtain',actor=player)
        if p.get('pool'): p['pool'].remove(uid)
        p.pop('awaiting_card_selection'); self.next_trick_target(e)

    def choose_fire_attack(self,player,use_id,uid=None):
        p=self.pending_uses.get(use_id)
        if not p or p['name']!='火攻': raise error('No fire attack choice')
        e=next(e for e in self.events if e.event_id==use_id)
        if p['stage']=='FIRE_REVEAL':
            if player!=p['target'] or uid not in self.cards_in(player,'手牌'): raise error('Target must reveal own hand card')
            self.event_stack.append(e)
            reveal=self._new('CARD_REVEAL',player,payload={'cards':[uid],'visible_to':list(self.players)})
            self._stage(reveal,'CARD_REVEALED'); self._end(reveal)
            p['revealed_suit']=self.effective(uid,'suit',player,'use'); p['stage']='FIRE_COST'
            self.suspend_trick(e); return
        if p['stage']!='FIRE_COST' or player!=p['source']: raise error('Only source can pay fire attack cost')
        if uid is not None and (uid not in self.cards_in(player,'手牌') or self.effective(uid,'suit',player,'use')!=p['revealed_suit']): raise error('Need same suit hand card')
        self.event_stack.append(e)
        if uid is not None:
            self.move_cards([uid],'DISCARD_PILE',reason='discard',actor=player)
            p['stage']='FIRE_EFFECT_APPLIED'
            self.damage(player,p['target'],nature='FIRE',card=e.card,card_view=e.payload['card_view'],card_use=e.event_id)
        if self.resolution_stack:
            p['waiting_dying']=True; self.suspend_trick(e)
        else: self.next_trick_target(e)

    def begin_delayed(self,player,remaining=None):
        remaining=list(reversed(self.zones[('JUDGE',player,None)])) if remaining is None else remaining
        while remaining:
            uid=remaining.pop(0)
            if self.locate(uid)!=('JUDGE',player,None): continue
            name=self.effective(uid,'name',player)
            e=self._new('DELAYED_TRICK',target=player,payload={'name':name,'card_view':self.card_view(uid,player),'subcards':[]},card=uid)
            p={'catalog':True,'delayed':True,'delayed_remaining':remaining,'event':e.event_id,'name':name,'source':None,'target':player,
                'remaining_targets':[],'window':None,'null_windows':[],'null_history':[],'negated':False}
            self.pending_uses[e.event_id]=p
            self._stage(e,'DELAYED_TRICK_BEGIN'); self.open_nullifications(e); return

    def apply_delayed(self,e):
        p=self.pending_uses[e.event_id]; target=p['target']; name=p['name']
        from .card_models import rule_for
        result=self.judge(target,purpose={'kind':'DELAYED_TRICK','name':name,'condition':rule_for(name)['delayed']['condition']})
        if name in ('乐不思蜀','兵粮寸断'):
            suit='heart' if name=='乐不思蜀' else 'club'
            if result['suit']!=suit:
                phase='PLAY' if name=='乐不思蜀' else 'DRAW'
                self.skip_phase(target,phase,card=name)
            self.move_cards([e.card],'DISCARD_PILE',reason='delayed_cleanup')
        elif name=='闪电':
            if result['suit']=='spade' and 2<=result['rank']<=9:
                self.move_cards([e.card],'DISCARD_PILE',reason='delayed_cleanup')
                self.damage(None,target,3,'THUNDER',card=e.card,card_view=e.payload['card_view'])
            else: self.pass_lightning(e.card,target)
        else: raise error('Unknown delayed trick')
        if self.resolution_stack:
            p['waiting_dying']=True; self.suspend_trick(e)
        else: self.next_trick_target(e)

    def pass_lightning(self,uid,target):
        idx=self.seat_order.index(target)
        for step in range(1,len(self.seat_order)):
            other=self.seat_order[(idx+step)%len(self.seat_order)]
            if self.players[other].alive and self.target_allowed(target,other,uid) and not any(self.effective(c,'name',other)=='闪电' for c in self.zones[('JUDGE',other,None)]):
                self.move_cards([uid],'JUDGE',other,reason='lightning_pass'); return
        self.move_cards([uid],'DISCARD_PILE',reason='delayed_cleanup')

    def respond_equipment(self,player,window_id):
        window=next((w for w in self.response_windows if w.window_id==window_id and w.result is None),None)
        if not window or window.responder!=player or window.requested_response!='闪': raise error('Eight diagrams needs own open dodge response')
        p=next((p for p in self.pending_uses.values() if p.get('window')==window_id),None)
        if not p or self.armor_name(player,p.get('source') if p['name'] in ('杀','火杀','雷杀') else None)!='八卦阵': raise error('Eight diagrams not enabled')
        e=next(e for e in self.events if e.event_id==p['event']); self.event_stack.append(e)
        result=self.judge(player,purpose={'kind':'EQUIPMENT','name':'八卦阵','source_player':player,
                                        'condition':{'color':'red'}}); self.event_stack.pop()
        if result['color']=='red':
            card=self.virtual_card('闪',[],color=None); card['category']='基本牌'; card['source_skill']='card.八卦阵'
            self.respond(window_id,card)
        return result

    def use_weapon_card(self,player,cards,targets=None,window_id=None):
        if self.weapon_name(player)!='丈八蛇矛' or len(cards)!=2 or len(set(cards))!=2 or any(c not in self.cards_in(player,'手牌') for c in cards):
            raise error('Zhangba requires equipped weapon and two own hand cards')
        view=self.zhangba_slash(player,cards,context='response' if window_id else 'use')
        if window_id:
            window=next((w for w in self.response_windows if w.window_id==window_id and w.result is None),None)
            if not window or window.responder!=player or window.requested_response!='杀': raise error('Zhangba only responds to slash request')
            return self.respond(window_id,view)
        return self.use_card(player,view,targets or [])
