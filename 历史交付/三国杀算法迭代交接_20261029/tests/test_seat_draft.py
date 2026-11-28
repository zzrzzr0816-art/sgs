import json
import unittest
from pathlib import Path
from decision_engine.seat_draft import SeatDraftPolicy,FourSeatDraft,SEATS
from decision_engine.model_policy import ChatProvider,AIConfig,AIError
from decision_engine.rules import RuleLibrary
ROOT=Path(__file__).resolve().parents[1]

class SeatDraftTests(unittest.TestCase):
    def policies(self,bad_seat=None):
        library=RuleLibrary(ROOT/'generals');self.packets={}
        def policy(seat):
            def complete(payload):
                self.assertEqual(len(payload['messages']),2)
                packet=json.loads(payload['messages'][1]['content']);self.packets[seat]=packet
                entries=packet['available_generals'][:4]
                result={'ranked_choices':[{'general_id':e['general_id'],'skill_evidence':[e['skills'][0]['name']],
                         'reason_short':'PRIVATE-'+seat,'team_plan':'依据队内可见队友与座次安排配合',
                         'synergy':'技能互补','timing':'核对实际行动顺序','risk':'技能条件与响应未知'} for e in entries]}
                if seat==bad_seat:result['ranked_choices'][0]['general_id']='invented'
                return {'choices':[{'finish_reason':'stop','message':{'content':json.dumps(result)}}]}
            return SeatDraftPolicy(seat,ChatProvider(AIConfig('https://example.com/v1','fake',max_calls=1),complete),library)
        return {s:policy(s) for s in SEATS}

    def pool(self):
        return [e['general_id'] for e in json.loads((ROOT/'docs/general-catalog.json').read_text(encoding='utf-8'))['entries']]

    def test_full_catalog_four_isolated_calls_only_teammate_visible_no_enemy_pool_gaps(self):
        policies=self.policies();pool=self.pool();draft=FourSeatDraft(policies,pool)
        for seat in SEATS:draft.step()
        self.assertEqual(len(set(draft.accepted_picks.values())),4)
        for i,seat in enumerate(SEATS):
            packet=self.packets[seat]
            expected={'P1':set(),'P2':set(),'P3':{'P2'},'P4':{'P1'}}[seat]
            self.assertEqual(len(packet['available_generals']),len(pool)-len(expected))
            self.assertEqual(set(packet['teammate_picks']),expected)
            self.assertEqual(policies[seat].provider.calls,1)
            self.assertNotIn('PRIVATE-',str(packet))
            visible_ids={draft.accepted_picks[s] for s in expected}
            self.assertEqual({e['general_id'] for e in packet['available_generals']},set(pool)-visible_ids)
        # Mock seats deliberately collide. Server follows their own rankings, with no retry.
        self.assertEqual([r['accepted_preference_rank'] for r in draft.results],[1,2,2,3])
        self.assertEqual(self.packets['P3']['teammate'],'P2')
        self.assertEqual(self.packets['P4']['teammate'],'P1')
        with self.assertRaises(AIError):draft.step()

    def test_invalid_model_selection_leaves_public_state_unchanged(self):
        policies=self.policies('P2');draft=FourSeatDraft(policies,self.pool());draft.step()
        before=dict(draft.accepted_picks)
        with self.assertRaises(AIError):draft.step()
        self.assertEqual(draft.accepted_picks,before);self.assertEqual(len(draft.results),1)
        self.assertEqual(policies['P2'].audit,[])

    def test_shared_provider_is_rejected(self):
        policies=self.policies();policies['P2'].provider=policies['P1'].provider
        with self.assertRaises(AIError):FourSeatDraft(policies,self.pool())

    def test_invented_skill_evidence_is_rejected(self):
        policies=self.policies();draft=FourSeatDraft(policies,self.pool());result=draft.step()
        result['submitted_preferences'][0]['skill_evidence']=['invented-skill']
        with self.assertRaises(AIError):SeatDraftPolicy.validate({'ranked_choices':result['submitted_preferences']},self.packets['P1']['available_generals'])
    def test_enemy_pick_cannot_be_injected_into_seat_packet(self):
        policies=self.policies()
        with self.assertRaises(AIError):policies['P2'].packet(self.pool()[1:],{'P1':self.pool()[0]})

if __name__=='__main__':unittest.main()
