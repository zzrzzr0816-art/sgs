import unittest
from test_standard_models import setup,pick,give


class ReviewFollowupTests(unittest.TestCase):
    def test_paoxiao_query_source_is_recorded_without_changing_card_origin(self):
        w=setup('标/虎/张飞',['咆哮'])
        uid=pick(w,'杀'); give(w,'P1',uid)
        eid=w.command('use_card',player='P1',uid=uid,targets=['P2'])
        event=next(e for e in w.events if e.event_id==eid)
        rule=event.payload['usage_rule']
        self.assertEqual(rule['base_limit'],1)
        self.assertIsNone(rule['limit'])
        sid=next(s['skill_id'] for s in w.templates['标/虎/张飞']['skills'] if s['name']=='咆哮')
        self.assertEqual(rule['modifiers'][0]['source_skill'],sid)
        self.assertEqual(rule['modifiers'][0]['owner'],'P1')
        self.assertEqual(rule['modifiers'][0]['before'],1)
        self.assertIsNone(event.skill)  # Physical slash origin is distinct from permission provenance.
        w.command('respond',window_id=w.response_windows[-1].window_id)
        self.assertEqual(w.digest(),w.replay().digest())

    def test_rende_four_single_gifts_open_exactly_one_choice(self):
        w=setup('标/主/刘备')
        cards=list(w.cards_in('P1','手牌'))
        self.assertEqual(len(cards),4)
        for uid in cards:
            w.command('activate_skill',player='P1',skill='仁德',cards=[uid],target='P2')
        self.assertEqual(len([e for e in w.events if e.event_type=='CHOICE_WINDOW']),1)
        self.assertEqual([e.payload['new'] for e in w.events if e.event_type=='COUNTER' and e.payload.get('counter')=='cards_given'],[1,2,3,4])
        self.assertEqual(w.digest(),w.replay().digest())

    def test_intermediate_card_timing_changes_damage_before_resolution(self):
        w=setup('标/猛/黄盖',[])
        observed=[]
        def hook(world,event):
            observed.append((event.stage,event.status,len([e for e in world.events if e.event_type=='DAMAGE'])))
            def boost(w,damage): damage.payload['amount']+=1
            world.triggers.register('DAMAGE_MODIFY','fixture.child',boost,owner='P1')
        w.triggers.register('CARD_USE_CONFIRMED','fixture.middle',hook,owner='P1')
        uid=pick(w,'杀'); give(w,'P1',uid)
        w.command('use_card',player='P1',uid=uid,targets=['P2'])
        self.assertEqual(observed,[('CARD_USE_CONFIRMED','RESOLVING',0)])
        w.command('respond',window_id=w.response_windows[-1].window_id)
        self.assertEqual(w.players['P2'].hp,2)


if __name__=='__main__': unittest.main()
