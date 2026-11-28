import unittest
from world_model import GameWorld,RuleError
from world_model.standard_runtime import SkillChoiceRequired


def world():
    w=GameWorld(['标/猛/黄盖']*4,strict=False)
    w.command('start_match'); w.command('start_turn',player='P1'); w.command('start_phase',phase='PLAY')
    for player in w.players:
        w.command('move_cards',uids=list(w.cards_in(player,'手牌')),zone='DRAW_PILE')
    return w


def card(w,name,player='P1',suit=None):
    uid=next(c for c,obj in w.cards.items() if obj.printed_name==name and (suit is None or obj.printed_suit==suit) and w.locate(c)[0]=='DRAW_PILE')
    w.command('move_cards',uids=[uid],zone='HAND',owner=player)
    return uid


def equipment(w,name,player='P1'):
    uid=card(w,name,player); w.command('equip',player=player,uid=uid); return uid


def passes(w):
    for _ in range(20):
        ids=[wid for p in w.pending_uses.values() if p.get('stage')=='NULLIFICATION' for wid in p['null_windows'] if next(r for r in w.response_windows if r.window_id==wid).result is None]
        if not ids: return
        for wid in ids: w.command('respond',window_id=wid)
    raise AssertionError('Nullification loop did not settle')


def response(w,player):
    return next(r.window_id for r in reversed(w.response_windows) if r.responder==player and r.result is None)


class CardRuleTests(unittest.TestCase):
    def judge_phase(self,w):
        w.command('end_phase'); w.command('end_turn'); w.command('start_turn',player='P2'); w.command('start_phase',phase='JUDGE')

    def top(self,w,suit,rank=None):
        uid=next(uid for uid,c in w.cards.items() if c.printed_suit==suit and (rank is None or c.printed_rank==rank) and w.locate(uid)[0]=='DRAW_PILE')
        w.command('move_cards',uids=[uid],zone='DRAW_PILE',top=True)
        return uid

    def test_nullification_actual_arrival_and_counter_nullification(self):
        w=world(); trick=card(w,'无中生有'); first=card(w,'无懈可击','P4'); second=card(w,'无懈可击','P2')
        eid=w.command('use_card',player='P1',uid=trick,targets=['P1'])
        stale=response(w,'P2')
        w.command('respond',window_id=response(w,'P4'),uid=first)
        with self.assertRaises(RuleError): w.command('respond',window_id=stale,uid=second)
        w.command('respond',window_id=response(w,'P2'),uid=second)
        passes(w)
        self.assertEqual(len(w.cards_in('P1','手牌')),2)
        history=[e for e in w.events if e.event_type=='CARD_RESPONSE' and e.payload.get('name')=='无懈可击']
        self.assertEqual(history[1].payload['responds_to'],history[0].event_id)
        self.assertFalse(w.pending_uses); self.assertEqual(w.digest(),w.replay().digest())

    def test_one_nullification_prevents_effect(self):
        w=world(); trick=card(w,'无中生有'); null=card(w,'无懈可击','P3')
        w.command('use_card',player='P1',uid=trick,targets=['P1'])
        w.command('respond',window_id=response(w,'P3'),uid=null); passes(w)
        self.assertEqual(w.cards_in('P1','手牌'),[])

    def test_group_only_nullifies_current_target(self):
        w=world(); trick=card(w,'南蛮入侵'); null=card(w,'无懈可击','P4')
        w.command('use_card',player='P1',uid=trick,targets=[])
        w.command('respond',window_id=response(w,'P4'),uid=null); passes(w)
        self.assertEqual(w.pending_uses[next(iter(w.pending_uses))]['target'],'P3')
        w.command('respond',window_id=response(w,'P3')); passes(w)
        w.command('respond',window_id=response(w,'P4'))
        self.assertEqual([w.players[p].hp for p in ['P2','P3','P4']],[4,3,3])

    def test_chain_direct_source_then_counterclockwise(self):
        w=world()
        for p in w.players: w.command('set_chained',player=p,value=True)
        w.command('damage',source='P1',target='P3',amount=1,nature='FIRE')
        damage=[e for e in w.events if e.event_type=='DAMAGE']
        self.assertEqual([e.target for e in damage],['P3','P1','P4','P2'])
        self.assertEqual([e.payload['propagated'] for e in damage],[False,True,True,True])
        self.assertTrue(all(p.hp==3 and not p.chained for p in w.players.values()))
        self.assertEqual(w.digest(),w.replay().digest())

    def test_chain_dying_pauses_and_resumes_after_rescue(self):
        w=world(); w.command('lose_hp',target='P2',amount=3)
        for p in ['P2','P3']: w.command('set_chained',player=p,value=True)
        peach=card(w,'桃','P4'); w.command('damage',source='P1',target='P2',nature='THUNDER')
        self.assertEqual(w.players['P3'].hp,4)
        with self.assertRaises(RuleError): w.command('resume_chain')
        w.command('rescue',actor='P4',target='P2',uid=peach)
        w.command('resume_chain'); self.assertEqual(w.players['P3'].hp,3)
        self.assertFalse(w.pending_chains)

    def test_normal_or_prevented_damage_does_not_propagate(self):
        w=world()
        for p in ['P2','P3']: w.command('set_chained',player=p,value=True)
        w.command('damage',source='P1',target='P2')
        self.assertTrue(w.players['P2'].chained); self.assertEqual(w.players['P3'].hp,4)
        equipment(w,'藤甲','P2'); slash=card(w,'杀')
        w.command('use_card',player='P1',uid=slash,targets=['P2'])
        self.assertFalse(w.pending_uses); self.assertTrue(w.players['P2'].chained)

    def test_chain_transmits_modified_amount_then_target_armor(self):
        w=world(); equipment(w,'藤甲','P2'); equipment(w,'白银狮子','P3')
        for p in ['P2','P3','P4']: w.command('set_chained',player=p,value=True)
        w.command('damage',source='P1',target='P2',nature='FIRE')
        self.assertEqual([w.players[p].hp for p in ['P2','P3','P4']],[2,3,2])

    def test_iron_chain_and_recast(self):
        w=world(); uid=card(w,'铁索连环')
        w.command('use_card',player='P1',uid=uid,targets=['P1','P3']); passes(w)
        self.assertTrue(w.players['P1'].chained and w.players['P3'].chained)
        uid=card(w,'铁索连环'); w.command('use_card',player='P1',uid=uid,targets=[])
        self.assertEqual(len(w.cards_in('P1','手牌')),1)
        self.assertFalse(w.pending_uses)

    def test_fire_attack_reveal_suit_cost_and_chain(self):
        w=world(); uid=card(w,'火攻'); shown=card(w,'桃','P2','heart'); cost=card(w,'桃','P1','heart')
        w.command('set_chained',player='P2',value=True); w.command('set_chained',player='P3',value=True)
        eid=w.command('use_card',player='P1',uid=uid,targets=['P2']); passes(w)
        w.command('choose_fire_attack',player='P2',use_id=eid,uid=shown)
        w.command('choose_fire_attack',player='P1',use_id=eid,uid=cost)
        self.assertEqual(w.players['P2'].hp,3); self.assertEqual(w.players['P3'].hp,3)
        self.assertEqual(w.locate(shown),('HAND','P2',None))

    def test_snatch_distance_and_gain(self):
        w=world(); uid=card(w,'顺手牵羊'); target=card(w,'桃','P3')
        with self.assertRaises(RuleError): w.command('use_card',player='P1',uid=uid,targets=['P3'])
        target=card(w,'桃','P2'); eid=w.command('use_card',player='P1',uid=uid,targets=['P2']); passes(w)
        w.command('choose_trick_card',player='P1',use_id=eid,uid=target)
        self.assertEqual(w.locate(target),('HAND','P1',None))

    def test_harvest_explicit_choices_and_cleanup(self):
        w=world(); uid=card(w,'五谷丰登'); eid=w.command('use_card',player='P1',uid=uid,targets=[])
        for player in ['P1','P2','P3','P4']:
            passes(w); chosen=w.pending_uses[eid]['pool'][0]
            w.command('choose_trick_card',player=player,use_id=eid,uid=chosen)
            self.assertEqual(w.locate(chosen),('HAND',player,None))
        self.assertFalse(w.pending_uses)

    def test_garden_heals_each_target(self):
        w=world(); w.command('lose_hp',target='P3'); uid=card(w,'桃园结义')
        w.command('use_card',player='P1',uid=uid,targets=[]); passes(w)
        self.assertEqual(w.players['P3'].hp,4)

    def test_borrow_sword_refusal_transfers_weapon(self):
        w=world(); weapon=equipment(w,'青釭剑','P2'); uid=card(w,'借刀杀人')
        w.command('use_card',player='P1',uid=uid,targets=['P2','P3']); passes(w)
        w.command('respond',window_id=response(w,'P2'))
        self.assertEqual(w.locate(weapon),('HAND','P1',None))

    def test_borrow_sword_slash_then_victim_dodge_window(self):
        w=world(); equipment(w,'青釭剑','P2'); uid=card(w,'借刀杀人'); slash=card(w,'杀','P2')
        w.command('use_card',player='P1',uid=uid,targets=['P2','P3']); passes(w)
        w.command('respond',window_id=response(w,'P2'),uid=slash)
        w.command('respond',window_id=response(w,'P3'))
        self.assertEqual(w.players['P3'].hp,3)

    def test_lion_reduces_damage_and_recovers_on_loss(self):
        w=world(); uid=equipment(w,'白银狮子','P2')
        w.command('damage',source='P1',target='P2',amount=3)
        self.assertEqual(w.players['P2'].hp,3)
        w.command('move_cards',uids=[uid],zone='DISCARD_PILE',reason='discard')
        self.assertEqual(w.players['P2'].hp,4)

    def test_qinggang_ignores_armor(self):
        w=world(); equipment(w,'青釭剑'); equipment(w,'藤甲','P2'); slash=card(w,'杀')
        w.command('use_card',player='P1',uid=slash,targets=['P2']); w.command('respond',window_id=response(w,'P2'))
        self.assertEqual(w.players['P2'].hp,3)

    def test_fan_conversion_and_vine_bonus(self):
        w=world(); equipment(w,'朱雀羽扇'); equipment(w,'藤甲','P2'); slash=card(w,'杀')
        w.command('use_card',player='P1',uid=slash,targets=['P2'],weapon_options={'fan':True})
        w.command('respond',window_id=response(w,'P2')); self.assertEqual(w.players['P2'].hp,2)

    def test_crossbow_removes_slash_limit(self):
        w=world(); equipment(w,'诸葛连弩')
        for _ in range(2):
            slash=card(w,'杀'); w.command('use_card',player='P1',uid=slash,targets=['P2']); w.command('respond',window_id=response(w,'P2'))
        self.assertEqual(w.players['P2'].hp,2)

    def test_ancient_blade_empty_hand_bonus(self):
        w=world(); equipment(w,'古锭刀'); slash=card(w,'杀')
        w.command('use_card',player='P1',uid=slash,targets=['P2']); w.command('respond',window_id=response(w,'P2'))
        self.assertEqual(w.players['P2'].hp,2)

    def test_ice_sword_choice_prevents_damage_discards_two(self):
        w=world(); equipment(w,'寒冰剑'); slash=card(w,'杀'); costs=[card(w,'桃','P2'),card(w,'闪','P2')]
        w.command('use_card',player='P1',uid=slash,targets=['P2']); wid=response(w,'P2'); before=w.digest()
        with self.assertRaises(SkillChoiceRequired): w.command('respond',window_id=wid)
        self.assertEqual(w.digest(),before)
        w.command('respond',window_id=wid,skill_choices={'P1:card.寒冰剑':[{'cards':costs}]})
        self.assertEqual(w.players['P2'].hp,4); self.assertEqual(w.cards_in('P2','手牌'),[])

    def test_axe_discards_two_to_hit_after_dodge(self):
        w=world(); equipment(w,'贯石斧'); slash=card(w,'杀'); costs=[card(w,'桃'),card(w,'闪')]; dodge=card(w,'闪','P2')
        w.command('use_card',player='P1',uid=slash,targets=['P2'])
        w.command('respond',window_id=response(w,'P2'),uid=dodge,skill_choices={'P1:card.贯石斧':[{'cards':costs}]})
        self.assertEqual(w.players['P2'].hp,3)

    def test_bow_discards_selected_mount(self):
        w=world(); equipment(w,'麒麟弓'); mount=equipment(w,'的卢','P2'); slash=card(w,'杀')
        w.command('use_card',player='P1',uid=slash,targets=['P2'])
        w.command('respond',window_id=response(w,'P2'),skill_choices={'P1:card.麒麟弓':[{'card':mount}]})
        self.assertEqual(w.locate(mount)[0],'DISCARD_PILE')

    def test_halberd_three_targets_last_hand_card(self):
        w=world(); equipment(w,'方天画戟'); slash=card(w,'杀')
        w.command('use_card',player='P1',uid=slash,targets=['P2','P3','P4'])
        for p in ['P2','P3','P4']: w.command('respond',window_id=response(w,p))
        self.assertEqual([w.players[p].hp for p in ['P2','P3','P4']],[3,3,3])

    def test_eight_diagrams_red_judgment_virtual_dodge(self):
        w=world(); equipment(w,'八卦阵','P2'); slash=card(w,'杀')
        top=next(uid for uid,c in w.cards.items() if c.printed_suit=='heart' and w.locate(uid)[0]=='DRAW_PILE')
        w.command('move_cards',uids=[top],zone='DRAW_PILE',top=True)
        w.command('use_card',player='P1',uid=slash,targets=['P2'])
        result=w.command('respond_equipment',player='P2',window_id=response(w,'P2'))
        self.assertEqual(result['color'],'red'); self.assertEqual(w.players['P2'].hp,4)


    def test_supply_shortage_judgment_skip_draw(self):
        w=world(); uid=card(w,'兵粮寸断'); w.command('use_card',player='P1',uid=uid,targets=['P2'])
        self.top(w,'spade'); self.judge_phase(w); passes(w)
        w.command('end_phase'); w.command('start_phase',phase='DRAW')
        self.assertEqual(w.cards_in('P2','手牌'),[]); self.assertIsNone(w.phase_state['phase'])
        self.assertEqual(w.locate(uid)[0],'DISCARD_PILE'); self.assertFalse(w.delayed_cards)

    def test_indulgence_nullification_skips_judgment_effect(self):
        w=world(); uid=card(w,'乐不思蜀'); null=card(w,'无懈可击','P4')
        w.command('use_card',player='P1',uid=uid,targets=['P2']); self.judge_phase(w)
        w.command('respond',window_id=response(w,'P4'),uid=null); passes(w)
        self.assertNotIn('PLAY',w.turn_state.get('skip_phases',[])); self.assertEqual(w.locate(uid)[0],'DISCARD_PILE')

    def test_lightning_hits_no_source_and_chains(self):
        w=world(); uid=card(w,'闪电','P2'); w.command('move_cards',uids=[uid],zone='JUDGE',owner='P2')
        for p in ['P2','P3']: w.command('set_chained',player=p,value=True)
        self.top(w,'spade',5); self.judge_phase(w); passes(w)
        self.assertEqual(w.players['P2'].hp,1); self.assertEqual(w.players['P3'].hp,1)
        self.assertEqual(w.locate(uid)[0],'DISCARD_PILE'); self.assertEqual(w.digest(),w.replay().digest())

    def test_lightning_miss_passes_to_next_living_seat(self):
        w=world(); uid=card(w,'闪电','P2'); w.command('move_cards',uids=[uid],zone='JUDGE',owner='P2')
        self.top(w,'heart'); self.judge_phase(w); passes(w)
        self.assertEqual(w.locate(uid),('JUDGE','P3',None)); self.assertEqual(w.players['P2'].hp,4)

    def test_multiple_delayed_tricks_reverse_order(self):
        w=world(); first=card(w,'乐不思蜀'); second=card(w,'兵粮寸断')
        w.command('use_card',player='P1',uid=first,targets=['P2']); w.command('use_card',player='P1',uid=second,targets=['P2'])
        self.judge_phase(w); passes(w)
        self.assertEqual([e.card for e in w.events if e.event_type=='DELAYED_TRICK'],[second,first]); self.assertFalse(w.pending_uses)

    def test_qinglong_weapon_followup_uses_same_target(self):
        w=world(); equipment(w,'青龙偃月刀'); first=card(w,'杀'); second=card(w,'杀'); dodge=card(w,'闪','P2')
        eid=w.command('use_card',player='P1',uid=first,targets=['P2']); w.command('respond',window_id=response(w,'P2'),uid=dodge)
        w.command('use_followup_slash',player='P1',previous_use=eid,uid=second); w.command('respond',window_id=response(w,'P2'))
        self.assertEqual(w.players['P2'].hp,3)

    def test_zhangba_permission_black_virtual_slash(self):
        w=world(); equipment(w,'丈八蛇矛'); equipment(w,'仁王盾','P2')
        cards=[card(w,'杀',suit='spade'),card(w,'杀',suit='club')]
        w.command('use_weapon_card',player='P1',cards=cards,targets=['P2'])
        self.assertEqual(w.players['P2'].hp,4); self.assertFalse(w.pending_uses)

    def test_dual_swords_opposite_gender_choice(self):
        w=GameWorld(['标/猛/黄盖','标/华/甄姬','标/猛/黄盖','标/猛/黄盖'],strict=False)
        w.command('start_match'); w.command('start_turn',player='P1'); w.command('start_phase',phase='PLAY')
        equipment(w,'雌雄双股剑'); slash=card(w,'杀'); target_card=w.cards_in('P2','手牌')[0]
        w.command('use_card',player='P1',uid=slash,targets=['P2'],skill_choices={'P1:card.雌雄双股剑':[True],'P2:card.雌雄双股剑':[{'card':target_card}]})
        self.assertEqual(w.locate(target_card)[0],'DISCARD_PILE')

    def test_dismantle_lion_loss_recovers_before_finish(self):
        w=world(); lion=equipment(w,'白银狮子','P2'); w.command('lose_hp',target='P2'); trick=card(w,'过河拆桥')
        eid=w.command('use_card',player='P1',uid=trick,targets=['P2']); passes(w)
        w.command('select_effect_card',player='P1',use_id=eid,uid=lion); self.assertEqual(w.players['P2'].hp,4)

    def test_card_fire_chain_parent_resumes_after_dying(self):
        w=world(); w.command('lose_hp',target='P2',amount=3)
        for p in ['P2','P3']: w.command('set_chained',player=p,value=True)
        slash=card(w,'火杀'); peach=card(w,'桃','P4')
        eid=w.command('use_card',player='P1',uid=slash,targets=['P2']); w.command('respond',window_id=response(w,'P2'))
        w.command('rescue',actor='P4',target='P2',uid=peach); w.command('resume_use',use_id=eid)
        self.assertEqual(w.players['P3'].hp,3); self.assertFalse(w.pending_chains); self.assertFalse(w.pending_uses)

    def test_lubu_duel_double_response_with_nullification_gate(self):
        w=world(); w.command('replace_character_identity',player='P1',template_id='标/名/吕布')
        w.command('enable_standard_rules',player='P1',skills=['无双']); trick=card(w,'决斗'); slash=card(w,'杀','P2')
        w.command('use_card',player='P1',uid=trick,targets=['P2']); passes(w)
        w.command('respond',window_id=response(w,'P2'),uid=slash)
        self.assertEqual(next(r for r in w.response_windows if r.window_id==response(w,'P2')).remaining_required,1)
        w.command('respond',window_id=response(w,'P2')); self.assertEqual(w.players['P2'].hp,3)


    def test_chain_death_then_continue_remaining_living_targets(self):
        w=world(); w.command('lose_hp',target='P2',amount=3)
        for p in ['P2','P3']: w.command('set_chained',player=p,value=True)
        w.command('damage',source='P1',target='P2',nature='FIRE')
        w.command('resolve_dying',player='P2',rescue_exhausted=True)
        slash=card(w,'杀')
        with self.assertRaises(RuleError): w.command('use_card',player='P1',uid=slash,targets=['P4'])
        w.command('resume_chain'); self.assertFalse(w.players['P2'].alive); self.assertEqual(w.players['P3'].hp,3)

    def test_fire_attack_wrong_suit_rolls_back(self):
        w=world(); trick=card(w,'火攻'); shown=card(w,'桃','P2','heart'); wrong=card(w,'杀','P1','spade')
        eid=w.command('use_card',player='P1',uid=trick,targets=['P2']); passes(w)
        w.command('choose_fire_attack',player='P2',use_id=eid,uid=shown); before=w.digest()
        with self.assertRaises(RuleError): w.command('choose_fire_attack',player='P1',use_id=eid,uid=wrong)
        self.assertEqual(before,w.digest())
        w.command('choose_fire_attack',player='P1',use_id=eid)
        self.assertEqual(w.players['P2'].hp,4)

    def test_three_nullifications_leave_effect_invalid(self):
        w=world(); trick=card(w,'无中生有'); cards=[card(w,'无懈可击',p) for p in ['P4','P2','P3']]
        w.command('use_card',player='P1',uid=trick,targets=['P1'])
        for p,uid in zip(['P4','P2','P3'],cards): w.command('respond',window_id=response(w,p),uid=uid)
        passes(w); self.assertEqual(w.cards_in('P1','手牌'),[]); self.assertEqual(w.digest(),w.replay().digest())

    def test_eight_diagrams_black_keeps_response_open(self):
        w=world(); equipment(w,'八卦阵','P2'); slash=card(w,'杀'); self.top(w,'club')
        w.command('use_card',player='P1',uid=slash,targets=['P2']); wid=response(w,'P2')
        result=w.command('respond_equipment',player='P2',window_id=wid)
        self.assertEqual(result['color'],'black'); self.assertEqual(response(w,'P2'),wid)
        w.command('respond',window_id=wid); self.assertEqual(w.players['P2'].hp,3)

    def test_borrowed_slash_full_use_event_and_dying_resume(self):
        w=world(); equipment(w,'青釭剑','P2'); trick=card(w,'借刀杀人'); slash=card(w,'火杀','P2')
        w.command('lose_hp',target='P3',amount=3); peach=card(w,'桃','P4')
        root=w.command('use_card',player='P1',uid=trick,targets=['P2','P3']); passes(w)
        w.command('respond',window_id=response(w,'P2'),uid=slash)
        child=next(e for e in w.events if e.event_type=='CARD_USE' and e.source=='P2' and e.card==slash)
        self.assertEqual(child.parent_event,root)
        w.command('respond',window_id=response(w,'P3')); w.command('rescue',actor='P4',target='P3',uid=peach)
        w.command('resume_use',use_id=child.event_id); self.assertFalse(w.pending_uses)
        self.assertEqual(w.digest(),w.replay().digest())

    def test_all_catalog_cards_have_registered_base_rule(self):
        import json
        from pathlib import Path
        data=json.loads((Path(__file__).resolve().parents[1]/'模型/世界/卡牌模型.json').read_text(encoding='utf8'))
        self.assertEqual(len(data['definitions']),43)
        self.assertTrue(all(c['execution_status']=='EXECUTABLE_BASE_RULE' for c in data['definitions']))


    def test_tianxiang_transfer_uses_actual_chain_recipient(self):
        w=world(); w.command('replace_character_identity',player='P2',template_id='标/华/小乔')
        w.command('enable_standard_rules',player='P2',skills=['天香']); cost=card(w,'桃','P2','heart')
        sid=next(s['skill_id'] for s in w.templates['标/华/小乔']['skills'] if s['name']=='天香')
        for player in w.players: w.command('set_chained',player=player,value=True)
        w.command('damage',source='P1',target='P2',nature='FIRE',skill_choices={'P2:'+sid:[{'activate':True,'cards':[cost],'target':'P4'}]})
        self.assertEqual([e.target for e in w.events if e.event_type=='DAMAGE'],['P4','P1','P2','P3'])
        self.assertEqual(len(w.cards_in('P4','手牌')),1)

    def test_guicai_replacement_affects_supply_judgment(self):
        w=world(); w.command('replace_character_identity',player='P3',template_id='标/谋/司马懿')
        w.command('enable_standard_rules',player='P3',skills=['鬼才'])
        replacement=card(w,'杀','P3','club'); trick=card(w,'兵粮寸断')
        sid=next(s['skill_id'] for s in w.templates['标/谋/司马懿']['skills'] if s['name']=='鬼才')
        w.command('use_card',player='P1',uid=trick,targets=['P2']); self.top(w,'heart'); self.judge_phase(w)
        ids=[wid for p in w.pending_uses.values() for wid in p['null_windows']]
        for wid in ids[:-1]: w.command('respond',window_id=wid)
        w.command('respond',window_id=ids[-1],skill_choices={'P3:'+sid:[{'activate':True,'cards':[replacement]}]})
        self.assertNotIn('DRAW',w.turn_state.get('skip_phases',[])); self.assertEqual(w.locate(replacement)[0],'DISCARD_PILE')

    def test_jizhi_triggers_on_nullification_use(self):
        w=world(); w.command('replace_character_identity',player='P4',template_id='标/华/黄月英')
        w.command('enable_standard_rules',player='P4',skills=['集智']); trick=card(w,'无中生有'); null=card(w,'无懈可击','P4')
        sid=next(s['skill_id'] for s in w.templates['标/华/黄月英']['skills'] if s['name']=='集智')
        w.command('use_card',player='P1',uid=trick,targets=['P1'])
        w.command('respond',window_id=response(w,'P4'),uid=null,skill_choices={'P4:'+sid:[True]}); passes(w)
        self.assertEqual(len(w.cards_in('P4','手牌')),1); self.assertEqual(w.cards_in('P1','手牌'),[])


    def test_halberd_armor_prevention_only_skips_one_target(self):
        w=world(); equipment(w,'方天画戟'); equipment(w,'仁王盾','P2'); slash=card(w,'杀',suit='spade')
        w.command('use_card',player='P1',uid=slash,targets=['P2','P3','P4'])
        w.command('respond',window_id=response(w,'P3')); w.command('respond',window_id=response(w,'P4'))
        self.assertEqual([w.players[p].hp for p in ['P2','P3','P4']],[4,3,3])


if __name__=='__main__': unittest.main()
