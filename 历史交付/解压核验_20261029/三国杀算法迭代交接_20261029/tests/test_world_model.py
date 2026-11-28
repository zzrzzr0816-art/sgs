import json
from pathlib import Path
import unittest

from world_model import GameWorld, Zone, RuleError, UnsupportedRule

ROOT = Path(__file__).resolve().parents[1]


def world(seed=17):
    return GameWorld(['标/主/刘备'] * 4, seed=seed, strict=False,card_rules=False)


class WorldModelTests(unittest.TestCase):
    def test_all_character_sources_and_packages(self):
        index = json.loads((ROOT/'模型/角色索引.json').read_text(encoding='utf8'))
        self.assertEqual(index['stats']['characters'], 351)
        self.assertEqual(index['stats']['skills'], 701)
        import hashlib
        for row in index['characters']:
            t = json.loads((ROOT/'模型'/row['path']).read_text(encoding='utf8'))
            self.assertEqual(t['template_id'], row['template_id'])
            self.assertEqual(hashlib.sha256((ROOT/t['source']['path']).read_bytes()).hexdigest(), t['source']['sha256'])
        self.assertTrue((ROOT/'模型/极/武/极孙尚香.json').exists())

    def test_strict_does_not_omit_skills(self):
        with self.assertRaises(UnsupportedRule):
            GameWorld(['极/权/极司马懿']*4)

    def test_starting_hands_and_first_normal_turn(self):
        w = world()
        w.command('start_match')
        self.assertEqual([len(w.cards_in(p, '手牌')) for p in w.players], [4,4,4,5])
        w.command('start_turn', player='P1', extra=True)
        w.command('start_phase', phase='DRAW')
        self.assertEqual(len(w.cards_in('P1','手牌')), 6)
        w.command('end_phase'); w.command('end_turn')
        w.command('start_turn', player='P1')
        w.command('start_phase', phase='DRAW')
        self.assertEqual(len(w.cards_in('P1','手牌')), 7)
        w.command('end_phase'); w.command('end_turn')
        w.command('start_turn', player='P1')
        w.command('start_phase', phase='DRAW')
        self.assertEqual(len(w.cards_in('P1','手牌')), 9)
        self.assertEqual(w.digest(), w.replay().digest())

    def test_no_duplicate_draw_phase(self):
        w = world(); w.command('start_match'); w.command('start_turn', player='P1')
        w.command('start_phase', phase='DRAW'); w.command('end_phase')
        before = w.digest()
        with self.assertRaises(RuleError): w.command('start_phase', phase='DRAW')
        self.assertEqual(before, w.digest())

    def test_distance_death_and_seat_team_invariant(self):
        w = world()
        self.assertEqual(w.distance('P1','P3'), 2)
        w.command('swap_seats', a='P1', b='P2')
        self.assertEqual(w.distance('P1','P3'), 1)
        self.assertEqual(w.players['P1'].team, 0)
        self.assertEqual(w.players['P1'].initial_position, 1)
        w.command('lose_hp', target='P2', amount=4)
        w.command('resolve_dying', player='P2', rescue_exhausted=True)
        self.assertEqual(w.distance('P3','P4'), 1)

    def test_scope_special_pile_and_unique_location(self):
        w = world(); ids = list(w.cards)[:4]
        for uid, z in zip(ids, (Zone.HAND, Zone.EQUIPMENT, Zone.JUDGE, Zone.SPECIAL_ZONE)):
            w.command('move_cards', uids=[uid], zone=z.value, owner='P1')
        self.assertEqual(w.cards_in('P1','手牌'), ids[:1])
        self.assertEqual(set(w.cards_in('P1','场上的牌')), set(ids[1:3]))
        self.assertEqual(set(w.cards_in('P1','区域内的牌')), set(ids[:3]))
        with self.assertRaises(UnsupportedRule): w.cards_in('P1','你的牌')
        for uid in w.cards: w.locate(uid)

    def test_pindian_effective_rank_preserves_printed(self):
        w = world(); a,b = list(w.cards)[:2]
        w.command('move_cards',uids=[a],zone='HAND',owner='P1')
        w.command('move_cards',uids=[b],zone='HAND',owner='P2')
        old = w.cards[a].printed_rank
        w.command('add_modifier',property='rank',value=13,player='P1',zone='HAND',contexts=['pindian'])
        result = w.command('pindian',source='P1',target='P2',source_card=a,target_card=b)
        self.assertEqual(result,'WIN')
        self.assertEqual(w.cards[a].printed_rank,old)
        self.assertEqual(w.locate(a)[0],'DISCARD_PILE')
        self.assertEqual(w.digest(),w.replay().digest())

    def test_pindian_choices_require_own_hand_and_no_pass(self):
        w=world(); a,b=list(w.cards)[:2]
        w.command('move_cards',uids=[a],zone='HAND',owner='P1')
        w.command('move_cards',uids=[b],zone='HAND',owner='P2')
        choices=w.pindian_choices('P1','P2')
        self.assertEqual(choices[0]['valid_cards'],[a])
        self.assertEqual(choices[1]['valid_cards'],[b])
        self.assertTrue(all(c['required_count']==1 and not c['allow_pass'] for c in choices))
        before=w.digest()
        with self.assertRaises(RuleError):
            w.command('pindian',source='P1',target='P2',source_card=a,target_card=None)
        self.assertEqual(before,w.digest())
        w.command('pindian',source='P1',target='P2',source_card=a,target_card=b)
        event=next(e for e in w.events if e.event_type=='PINDIAN')
        self.assertFalse(event.payload['target_submission_is_discard'])
        self.assertEqual(event.payload['submission_operation_status'],'USER_CONFIRMED')

    def test_pindian_only_invitee_triggers_play_not_use_or_discard(self):
        w=world(); a,b=list(w.cards)[:2]
        w.command('move_cards',uids=[a],zone='HAND',owner='P1')
        w.command('move_cards',uids=[b],zone='HAND',owner='P2')
        # Generic hook models a skill that draws after the owner plays a card.
        w.triggers.register('CARD_PLAYING','test.on_play',
            lambda world,event: world.draw(event.source,1))
        w.command('pindian',source='P1',target='P2',source_card=a,target_card=b)
        played=[e for e in w.events if e.event_type=='CARD_PLAY']
        self.assertEqual(len(played),1)
        self.assertEqual(played[0].source,'P2')
        self.assertEqual(played[0].card,b)
        self.assertIn('CARD_PLAYING',played[0].payload['timings'])
        self.assertFalse(any(e.event_type in ('CARD_USE','DISCARD') for e in w.events))
        self.assertFalse(any('CARD_USING' in e.payload.get('timings',[]) for e in w.events))
        self.assertEqual(len(w.cards_in('P1','手牌')),0)
        self.assertEqual(len(w.cards_in('P2','手牌')),1)
        self.assertEqual(w.usage_counter,{})
        self.assertEqual(w.digest(),w.replay().digest())

    def test_empty_hand_cannot_initiate_or_be_pindian_target(self):
        w=world(); a=list(w.cards)[0]
        w.command('move_cards',uids=[a],zone='HAND',owner='P1')
        with self.assertRaises(RuleError): w.pindian_choices('P1','P2')
        with self.assertRaises(RuleError): w.pindian_choices('P2','P1')

    def test_rescue_arrival_order_and_self_wine(self):
        w=world()
        peaches=[uid for uid,c in w.cards.items() if c.printed_name=='桃'][:2]
        wine=next(uid for uid,c in w.cards.items() if c.printed_name=='酒')
        for pid,uid in zip(('P1','P3'),peaches):
            w.command('move_cards',uids=[uid],zone='HAND',owner=pid)
        w.command('move_cards',uids=[wine],zone='HAND',owner='P1')
        w.command('damage',source='P4',target='P2',amount=5)
        before=w.digest()
        with self.assertRaises(RuleError): w.command('rescue',actor='P1',target='P2',uid=wine)
        self.assertEqual(before,w.digest())
        w.command('rescue',actor='P3',target='P2',uid=peaches[1])
        self.assertEqual(w.players['P2'].hp,0)
        w.command('rescue',actor='P1',target='P2',uid=peaches[0])
        self.assertEqual(w.players['P2'].hp,1)
        self.assertFalse(w.resolution_stack)
        self.assertEqual([e.source for e in w.events if e.event_type=='RECOVER'],['P3','P1'])
        self.assertEqual(w.digest(),w.replay().digest())
        w.command('damage',source='P4',target='P1',amount=4)
        w.command('rescue',actor='P1',target='P1',uid=wine)
        self.assertEqual(w.players['P1'].hp,1)

    def test_identity_replacement_keeps_original_hp_and_max(self):
        w=GameWorld(['万象/乾/鲍三娘','标/主/刘备','标/主/刘备','标/主/刘备'],strict=False,card_rules=False)
        before=(w.players['P1'].hp,w.players['P1'].max_hp,w.players['P1'].team)
        w.command('replace_character_identity',player='P1',template_id='万象/乾/关索')
        self.assertEqual((w.players['P1'].hp,w.players['P1'].max_hp,w.players['P1'].team),before)
        self.assertEqual(w.players['P1'].character.template_id,'万象/乾/关索')
        self.assertEqual(w.digest(),w.replay().digest())

    def test_chain_order_direct_then_chained_source_then_ccw(self):
        w=world()
        for p in w.players.values(): p.chained=True
        ring=['P1','P4','P3','P2']
        self.assertEqual(w.chain_order('P4','P2',ring),['P2','P4','P1','P3'])
        w.players['P4'].chained=False
        self.assertEqual(w.chain_order('P4','P2',ring),['P2','P1','P3'])
        w.players['P3'].alive=False
        self.assertEqual(w.chain_order('P4','P2',ring),['P2','P1'])

    def test_chain_default_ccw_uses_current_seats_after_swap(self):
        w=world()
        for p in w.players.values(): p.chained=True
        self.assertEqual(w.chain_order('P4','P2'),['P2','P4','P3','P1'])
        w.command('swap_seats',a='P1',b='P3')
        self.assertEqual(w.chain_order('P4','P2'),['P2','P4','P1','P3'])

    def test_death_hooks_claim_remaining_cards_in_order(self):
        for collect_all_first in (True,False):
            w=world()
            clubs=[uid for uid,c in w.cards.items() if c.printed_suit=='club'][:1]
            hearts=[uid for uid,c in w.cards.items() if c.printed_suit=='heart'][:1]
            w.command('move_cards',uids=clubs,zone='HAND',owner='P2')
            w.command('move_cards',uids=hearts,zone='SPECIAL_ZONE',owner='P2',special='test_pile')
            def all_cards(world,event):
                ids=[uid for k,v in world.zones.items() if k[1]==event.target for uid in v]
                if ids: world.move_cards(ids,Zone.HAND,'P1',reason='skill_gain')
            def clubs_only(world,event):
                ids=[uid for k,v in world.zones.items() if k[1]==event.target for uid in v if world.cards[uid].printed_suit=='club']
                if ids: world.move_cards(ids,Zone.HAND,'P3',reason='skill_gain')
            w.triggers.register('DEATH_CARD_DISPOSITION','test.all',all_cards,priority=0 if collect_all_first else 1)
            w.triggers.register('DEATH_CARD_DISPOSITION','test.clubs',clubs_only,priority=1 if collect_all_first else 0)
            w.command('lose_hp',target='P2',amount=4)
            w.command('resolve_dying',player='P2',rescue_exhausted=True)
            self.assertEqual(w.locate(clubs[0])[1],'P1' if collect_all_first else 'P3')
            self.assertEqual(w.locate(hearts[0])[1],'P1')
            self.assertFalse(any(uid in w.zones[('DISCARD_PILE',None,None)] for uid in clubs+hearts))
            self.assertEqual(w.digest(),w.replay().digest())

    def test_simultaneous_skill_order_from_current_actor_by_seat(self):
        w=world(); w.command('start_match'); w.command('start_turn',player='P3')
        for pid in ('P2','P1','P4','P3'):
            w.triggers.register('BEFORE_DAMAGE','test.'+pid,
                lambda world,event,pid=pid: world.draw(pid,1),owner=pid)
        w.command('damage',source='P1',target='P2',amount=1)
        e=next(e for e in w.events if e.event_type=='DAMAGE')
        self.assertEqual([h['owner'] for h in e.payload['trigger_log']],['P3','P4','P1','P2'])
        self.assertEqual(w.digest(),w.replay().digest())

    def test_suit_modification_changes_color_only_in_context(self):
        w = world(); uid = list(w.cards)[0]
        w.command('add_modifier',property='suit',value='heart',card=uid,contexts=['judgment'])
        self.assertEqual(w.effective(uid,'color',context='judgment'),'red')
        self.assertEqual(w.cards[uid].printed_suit,'spade')
        self.assertEqual(w.effective(uid,'color',context='use'),'black')

    def test_damage_loss_recover_and_nested_events(self):
        w = world()
        w.triggers.register('DAMAGE_MODIFY','test_reduce',lambda _,e: e.payload.update(amount=e.payload['amount']-1))
        w.command('damage',source='P1',target='P2',amount=2)
        self.assertEqual(w.players['P2'].hp,3)
        dmg = next(e for e in w.events if e.event_type=='DAMAGE')
        self.assertEqual(dmg.original['amount'],2)
        self.assertEqual(dmg.payload['final_amount'],1)
        self.assertTrue(any(e.event_type=='HP_CHANGE' and e.parent_event==dmg.event_id for e in w.events))
        n = len([e for e in w.events if e.event_type=='DAMAGE'])
        w.command('lose_hp',target='P2',amount=1)
        self.assertEqual(len([e for e in w.events if e.event_type=='DAMAGE']),n)
        w.command('recover',target='P2',amount=9)
        self.assertEqual(w.players['P2'].hp,4)
        self.assertEqual(w.digest(),w.replay().digest())

    def test_prevent_damage(self):
        w = world()
        w.triggers.register('BEFORE_DAMAGE','prevent',lambda _,e: setattr(e,'cancelled',True))
        w.command('damage',source='P1',target='P2',amount=10)
        self.assertEqual(w.players['P2'].hp,4)
        self.assertEqual(w.events[0].payload['final_amount'],0)

    def test_negative_hp_needs_two_recoveries(self):
        w = world(); w.command('damage',source='P1',target='P2',amount=5)
        self.assertEqual(w.players['P2'].hp,-1)
        self.assertTrue(w.players['P2'].alive)
        w.command('recover',target='P2',amount=1)
        with self.assertRaises(RuleError): w.command('resolve_dying',player='P2')
        w.command('recover',target='P2',amount=1)
        w.command('resolve_dying',player='P2')
        self.assertEqual(w.players['P2'].hp,1)

    def test_death_reward_and_terminal_stop(self):
        w = world(); w.command('start_match')
        n = len(w.cards_in('P3','手牌'))
        w.command('lose_hp',target='P2',amount=4)
        w.command('resolve_dying',player='P2',rescue_exhausted=True)
        self.assertEqual(len(w.cards_in('P3','手牌')),n+1)
        a = len(w.cards_in('P1','手牌'))
        w.command('lose_hp',target='P3',amount=4)
        w.command('resolve_dying',player='P3',rescue_exhausted=True)
        self.assertTrue(w.match_state['ended'])
        self.assertEqual(w.match_state['winner'],0)
        self.assertEqual(len(w.cards_in('P1','手牌')),a)

    def test_virtual_cost_is_not_subcard(self):
        w = world(); a = list(w.cards)[0]
        v = w.virtual_card('杀',[],cost_cards=[a])
        self.assertEqual(v['subcards'],[])
        self.assertIsNone(v['rank'])
        with self.assertRaises(RuleError): w.virtual_card('杀',[a],cost_cards=[a])

    def test_zhangba_color_independent_of_suit(self):
        w = world()
        black = [uid for uid,c in w.cards.items() if c.printed_suit in ('spade','club')][:2]
        red = [uid for uid,c in w.cards.items() if c.printed_suit in ('heart','diamond')][:2]
        w.command('move_cards',uids=black+red,zone='HAND',owner='P1')
        for materials, color in ((black,'black'),(red,'red'),([black[0],red[0]],None)):
            card = w.zhangba_slash('P1',materials)
            self.assertEqual(card['color'],color)
            self.assertIsNone(card['suit'])
            self.assertTrue(card['is_virtual'])
            self.assertEqual(card['rank_verification'],'pending')
            self.assertEqual(card['subcards'],materials)
        with self.assertRaises(RuleError): w.zhangba_slash('P1',[black[0],black[0]])

    def test_virtual_black_slash_really_stops_at_renwang(self):
        w = world(); w.command('start_match'); w.command('start_turn',player='P1'); w.command('start_phase',phase='PLAY')
        shield = next(uid for uid,c in w.cards.items() if c.printed_name=='仁王盾')
        black = [uid for uid,c in w.cards.items() if c.printed_suit in ('spade','club') and uid!=shield][:2]
        w.command('move_cards',uids=[shield],zone='HAND',owner='P2'); w.command('equip',player='P2',uid=shield)
        w.command('move_cards',uids=black,zone='HAND',owner='P1')
        virtual = w.zhangba_slash('P1',black)
        use_id = w.command('use_card',player='P1',uid=virtual,targets=['P2'])
        event = next(e for e in w.events if e.event_id==use_id)
        self.assertEqual(event.payload['prevented_by'],'仁王盾')
        self.assertEqual(w.players['P2'].hp,4)
        self.assertFalse(w.response_windows)
        self.assertTrue(all(w.locate(c)[0]=='DISCARD_PILE' for c in black))
        self.assertEqual(w.digest(),w.replay().digest())

    def test_red_and_mixed_slash_are_not_prevented_by_renwang(self):
        for mixed in (False,True):
            w = world(); w.command('start_match'); w.command('start_turn',player='P1'); w.command('start_phase',phase='PLAY')
            shield=next(uid for uid,c in w.cards.items() if c.printed_name=='仁王盾')
            red=[uid for uid,c in w.cards.items() if c.printed_suit in ('heart','diamond')][:2]
            black=next(uid for uid,c in w.cards.items() if c.printed_suit=='spade' and uid!=shield)
            materials=[red[0],black] if mixed else red
            w.command('move_cards',uids=[shield],zone='HAND',owner='P2'); w.command('equip',player='P2',uid=shield)
            w.command('move_cards',uids=materials,zone='HAND',owner='P1')
            w.command('use_card',player='P1',uid=w.zhangba_slash('P1',materials),targets=['P2'])
            self.assertEqual(w.response_windows[-1].responder,'P2')
            w.command('respond',window_id=w.response_windows[-1].window_id)
            self.assertEqual(w.players['P2'].hp,3)

    def test_black_virtual_volley_excludes_weimu_before_response(self):
        w = GameWorld(['神话/火/袁绍','神话/林/贾诩','标/主/刘备','标/主/刘备'],strict=False,card_rules=False)
        w.command('start_match'); w.command('start_turn',player='P1'); w.command('start_phase',phase='PLAY')
        materials=[uid for uid,c in w.cards.items() if c.printed_suit=='spade'][:2]
        w.command('move_cards',uids=materials,zone='HAND',owner='P1')
        virtual=w.converted_card('P1','万箭齐发',materials,'锦囊牌','乱击')
        use_id=w.command('use_card',player='P1',uid=virtual,targets=[])
        event=next(e for e in w.events if e.event_id==use_id)
        self.assertEqual(event.payload['targets'],['P3','P4'])
        self.assertTrue(any(e.payload.get('prohibited_by')=='帷幕' for e in w.events))
        self.assertEqual(w.response_windows[-1].responder,'P3')
        self.assertEqual(w.response_windows[-1].operation,'play_card')
        w.command('respond',window_id=w.response_windows[-1].window_id)
        w.command('respond',window_id=w.response_windows[-1].window_id)
        self.assertEqual(w.players['P2'].hp,3)
        self.assertEqual(w.players['P3'].hp,3)
        self.assertEqual(w.players['P4'].hp,3)
        self.assertFalse(any(e.target=='P2' and e.event_type=='DAMAGE' for e in w.events))
        self.assertEqual(w.digest(),w.replay().digest())

    def test_red_virtual_volley_can_target_weimu(self):
        w=GameWorld(['界限/火界/界袁绍','神话/林/贾诩','标/主/刘备','标/主/刘备'],strict=False,card_rules=False)
        materials=[uid for uid,c in w.cards.items() if c.printed_suit=='heart'][:2]
        w.command('move_cards',uids=materials,zone='HAND',owner='P1')
        virtual=w.converted_card('P1','万箭齐发',materials,'锦囊牌','乱击')
        self.assertTrue(w.command('validate_target',source='P1',target='P2',card=virtual))

    def test_equipment_slot_replacement_and_mount_direction(self):
        w = world()
        weapons = [uid for uid,c in w.cards.items() if c.category=='武器'][:2]
        for uid in weapons:
            w.command('move_cards',uids=[uid],zone='HAND',owner='P1')
            w.command('equip',player='P1',uid=uid)
        self.assertEqual(w.locate(weapons[0])[0],'DISCARD_PILE')
        mount = next(uid for uid,c in w.cards.items() if c.category=='坐骑（-1）')
        w.command('move_cards',uids=[mount],zone='HAND',owner='P1')
        w.command('equip',player='P1',uid=mount)
        self.assertEqual(w.distance('P1','P3'),1)
        self.assertEqual(w.distance('P3','P1'),2)

    def test_change_character_preserves_identity(self):
        w = world()
        w.command('change_character',player='P1',template_id='极/武/极孙尚香',hp_mode='KEEP')
        self.assertEqual(w.players['P1'].team,0)
        self.assertEqual(w.players['P1'].character.template_id,'极/武/极孙尚香')
        self.assertEqual(w.digest(),w.replay().digest())

    def test_card_response_and_duel_semantics(self):
        w = world(); w.command('start_match'); w.command('start_turn',player='P1'); w.command('start_phase',phase='PLAY')
        slash = next(uid for uid,c in w.cards.items() if c.printed_name=='杀')
        dodge = next(uid for uid,c in w.cards.items() if c.printed_name=='闪')
        w.command('move_cards',uids=[slash],zone='HAND',owner='P1')
        w.command('move_cards',uids=[dodge],zone='HAND',owner='P2')
        w.command('use_card',player='P1',uid=slash,targets=['P2'])
        win = w.response_windows[-1]
        self.assertEqual(win.operation,'use_card')
        with self.assertRaises(RuleError): w.command('end_phase')
        w.command('respond',window_id=win.window_id,uid=dodge)
        self.assertEqual(w.players['P2'].hp,4)
        self.assertFalse(w.pending_uses)
        duel = next(uid for uid,c in w.cards.items() if c.printed_name=='决斗')
        w.command('move_cards',uids=[duel],zone='HAND',owner='P1')
        w.command('move_cards',uids=[slash],zone='HAND',owner='P2')
        w.command('use_card',player='P1',uid=duel,targets=['P2'])
        self.assertEqual(w.response_windows[-1].operation,'play_card')
        w.command('respond',window_id=w.response_windows[-1].window_id,uid=slash)
        self.assertEqual(w.response_windows[-1].responder,'P1')
        w.command('respond',window_id=w.response_windows[-1].window_id)
        self.assertEqual(w.players['P1'].hp,3)
        self.assertEqual(w.digest(),w.replay().digest())

    def test_failed_command_rolls_back(self):
        w = world(); before=w.digest()
        with self.assertRaises(RuleError): w.command('move_cards',uids=['missing'],zone='HAND',owner='P1')
        self.assertEqual(before,w.digest())

    def test_shared_skill_program_modifies_damage(self):
        from world_model.skill_program import SkillProgram
        w = world()
        program = SkillProgram({'status':'REVIEWED','source_sha256':'synthetic_test_fixture',
            'skill_id':'test.reduce','stage':'DAMAGE_MODIFY',
            'activation_type':'TRIGGERED_MANDATORY','timing':[{'event':'DAMAGE_MODIFY'}],
            'conditions':[{'field':'target','op':'EQ','value':'$OWNER'}],
            'effects':[{'op':'MODIFY_EVENT','args':{'field':'amount','operation':'ADD','value':-1}}]})
        program.attach(w,'P2')
        w.command('damage',source='P1',target='P2',amount=1)
        self.assertEqual(w.players['P2'].hp,4)
        self.assertFalse(any('AFTER_DAMAGE' in e.payload['timings'] for e in w.events if e.event_type=='DAMAGE'))
        w.command('damage',source='P1',target='P3',amount=1)
        self.assertEqual(w.players['P3'].hp,3)
        self.assertEqual(w.digest(),w.replay().digest())

    def test_unreviewed_program_and_unknown_primitive_blocked(self):
        from world_model.skill_program import SkillProgram
        with self.assertRaises(UnsupportedRule): SkillProgram({'status':'DRAFT'})
        with self.assertRaises(UnsupportedRule):
            SkillProgram({'status':'REVIEWED','source_sha256':'fixture','effects':[{'op':'SET_WINNER'}]})


if __name__ == '__main__': unittest.main()
