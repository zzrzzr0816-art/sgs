from copy import deepcopy
import json
from pathlib import Path
import unittest
from decision_engine.mulligan import MulliganRules,MulliganSession,MulliganPolicy
from decision_engine.model_policy import AIConfig,ChatProvider,AIError
from decision_engine.match_demo import initial_state
from decision_engine.rules import RuleLibrary
from decision_engine.seat_draft import SEATS
ROOT=Path(__file__).resolve().parents[1]

class MulliganTests(unittest.TestCase):
    def setup_session(self,old_policy='return_after_draw',mode='whole',quota='seat',invalid=None):
        self.packets=[]
        def make(seat):
            def completion(payload):
                p=json.loads(payload['messages'][1]['content']);self.packets.append(p)
                uids=[c['uid'] for c in p['visible_hands'][seat]]
                if mode=='partial' or invalid=='partial_in_whole':uids=uids[:1]
                if invalid=='enemy':uids=['enemy-secret']
                result={'action':'refresh','card_uids':uids,'reason_short':'根据敌将技能比较反制与自身启动材料','team_intent':'保留合法救援并寻找拆顺资源'}
                return {'choices':[{'finish_reason':'stop','message':{'content':json.dumps(result)}}]}
            return MulliganPolicy(seat,ChatProvider(AIConfig('https://example.com/v1','fake',max_calls=3),completion),RuleLibrary(ROOT/'generals'))
        state=initial_state(123)
        return MulliganSession(state,{s:make(s) for s in SEATS},MulliganRules(quota,mode,old_policy),456)

    def test_each_player_three_whole_refreshes_conserve_cards_and_hand_counts(self):
        s=self.setup_session();counts={p:len(h) for p,h in s.state['hands'].items()}
        while not s.complete:s.step()
        self.assertEqual(len(s.events),12)
        self.assertEqual(set(s.used.values()),{3})
        self.assertEqual(counts,{p:len(h) for p,h in s.state['hands'].items()})
        self.assertEqual(len(s.inventory()),160)
        for e in s.events:
            self.assertTrue({c['uid'] for c in e['old_hand_cards']}.isdisjoint(c['uid'] for c in e['new_hand_cards']))

    def test_partial_refresh_keeps_unselected_cards(self):
        s=self.setup_session(mode='partial');before=deepcopy(s.state['hands']['P1']);s.step()
        self.assertEqual(s.state['hands']['P1'][:-1],before[1:])
        self.assertEqual(len(s.state['hands']['P1']),4)

    def test_discard_and_return_before_policies_preserve_inventory(self):
        for old_policy in ['discard_before_draw','return_before_draw']:
            s=self.setup_session(old_policy);s.step()
            self.assertEqual(len(s.inventory()),160)
            self.assertEqual(len(s.state['discard']),4 if old_policy=='discard_before_draw' else 0)

    def test_team_quota_shared_and_cannot_exceed_three(self):
        s=self.setup_session(quota='team')
        while not s.complete:s.step()
        self.assertEqual(len(s.events),6);self.assertEqual(s.used,{'P1/P4':3,'P2/P3':3})

    def test_bad_cards_or_selective_whole_refresh_rejected_without_mutation(self):
        for invalid in ['enemy','partial_in_whole']:
            s=self.setup_session(invalid=invalid);before=deepcopy(s.state)
            with self.assertRaises(AIError):s.step()
            self.assertEqual(s.state,before);self.assertEqual(s.events,[])

    def test_enemy_generals_visible_enemy_hands_deck_and_decisions_hidden(self):
        s=self.setup_session();packet=s.packet('P1')
        self.assertEqual(set(packet['public_generals']),set(SEATS))
        self.assertEqual(set(packet['visible_hands']),{'P1','P4'})
        self.assertNotIn('deck',packet)
        s.state['hands']['P2']=list(reversed(s.state['hands']['P2']))
        s.intents['P2']='private-enemy-decision'
        self.assertEqual(packet,s.packet('P1'))

    def test_missing_rules_and_midmatch_refresh_rejected(self):
        with self.assertRaises(AIError):MulliganRules('seat','whole','unknown')
        s=self.setup_session();state=deepcopy(s.state);state['phase_id']='turn-2'
        with self.assertRaises(AIError):MulliganSession(state,s.policies,s.rules,1)

    def test_recreating_session_cannot_reset_three_refresh_quota(self):
        s=self.setup_session()
        while not s.complete:s.step()
        restored=MulliganSession(s.state,s.policies,s.rules,999)
        self.assertTrue(restored.complete);self.assertEqual(restored.used,s.used)
        with self.assertRaises(AIError):restored.step()
        with self.assertRaises(AIError):MulliganSession(s.state,s.policies,MulliganRules('team','whole','return_after_draw'),999)

if __name__=='__main__':unittest.main()
