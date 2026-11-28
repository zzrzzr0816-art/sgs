import json
from pathlib import Path
import unittest
from decision_engine.slot_draft import SlotDraft,SlotDraftPolicy
from decision_engine.seat_draft import SEATS,TEAMS
from decision_engine.model_policy import AIConfig,ChatProvider,AIError
from decision_engine.rules import RuleLibrary
ROOT=Path(__file__).resolve().parents[1]

class SlotDraftTests(unittest.TestCase):
    def setup_draft(self,mode='one'):
        pool=[r['general_id'] for r in json.loads((ROOT/'docs/general-catalog.json').read_text(encoding='utf-8'))['entries']]
        library=RuleLibrary(ROOT/'generals');self.packets=[]
        def policy(s):
            def completion(payload):
                p=json.loads(payload['messages'][1]['content']);self.packets.append(p)
                if p['stage']=='review':
                    own=[r for r in p['team_slots'] if r['owner']==s]
                    first=not any(r['replaced'] for r in own)
                    ids=p['own_replaceable_slots'] if mode=='all' else p['own_replaceable_slots'][:1]
                    if mode=='foreign':ids=[next(r['slot_id'] for r in p['team_slots'] if r['owner']!=s)]
                    if mode=='repeat':ids=[s+'.1']
                    result={'action':'reroll' if first else 'ready','slot_ids':ids if first else [],'reason_short':'比较现有合法候选和换将机会成本','team_intent':'队友根据新候选重新评估配合'}
                    if mode=='repeat':result.update(action='reroll',slot_ids=ids)
                else:
                    # Prefer teammate-owned slots to exercise shared selection.
                    entries=sorted(p['available_generals'],key=lambda e:next(r['owner']==s for r in p['team_slots'] if r['general_id']==e['general_id']))[:4]
                    result={'ranked_choices':[{'general_id':e['general_id'],'skill_evidence':[e['skills'][0]['name']],
                        'reason_short':'选择队内合法组合','team_plan':'技能互补','synergy':'核对具体触发','timing':'核对实际阶段','risk':'未知敌方与手牌'} for e in entries]}
                return {'choices':[{'finish_reason':'stop','message':{'content':json.dumps(result)}}]}
            return SlotDraftPolicy(s,ChatProvider(AIConfig('https://example.com/v1','fake',max_calls=7),completion),library)
        policies={s:policy(s) for s in SEATS}
        return SlotDraft(policies,pool,20261006)

    def test_shared_pool_reroll_discard_visibility_and_four_unique_choices(self):
        d=self.setup_draft()
        initial={r['general_id'] for rows in d.slots.values() for r in rows}
        while not d.complete:d.step()
        self.assertEqual(len(set(d.picks.values())),4)
        self.assertEqual(sum(len(x) for x in d.removed.values()),4)
        self.assertTrue(all(r['slot_owner']!=r['seat'] for r in d.results))
        for p in self.packets:
            team=next(t for t in TEAMS if p['seat'] in t)
            self.assertEqual({r['owner'] for r in p['team_slots']},set(team))
            self.assertEqual(len(p['team_slots']),10)
            self.assertTrue(set(p['removed_generals']).isdisjoint(e['general_id'] for e in p['available_generals']))
            self.assertTrue(set(p['teammate_picks'])<=set(team)-{p['seat']})
            self.assertNotIn('reserves',p)
            self.assertTrue(all('source_stats' in e for e in p['available_generals']))
        self.assertTrue(set(d.picks.values()).isdisjoint(g for gs in d.removed.values() for g in gs))
        self.assertEqual(len(initial),20)

    def test_all_replacements_spent_twenty_seen_per_team_and_no_duplicates(self):
        d=self.setup_draft('all');initial={s:{r['general_id'] for r in rs} for s,rs in d.slots.items()}
        for _ in range(4):d.step()
        self.assertTrue(all(d.ready.values()))
        for team in TEAMS:
            seen={g for s in team for g in initial[s]}|{r['general_id'] for s in team for r in d.slots[s]}
            self.assertEqual(len(seen),20)
        self.assertEqual(len({r['general_id'] for rs in d.slots.values() for r in rs}),20)

    def test_foreign_slot_rejection_has_no_mutation(self):
        d=self.setup_draft('foreign');before=json.dumps(d.slots)
        with self.assertRaises(AIError):d.step()
        self.assertEqual(json.dumps(d.slots),before);self.assertEqual(d.events,[])

    def test_same_seed_deal_is_reproducible(self):
        a=self.setup_draft();b=self.setup_draft()
        self.assertEqual(a.slots,b.slots);self.assertEqual(a.reserves,b.reserves)
        pool=[r['general_id'] for r in json.loads((ROOT/'docs/general-catalog.json').read_text(encoding='utf-8'))['entries']]
        different=SlotDraft(a.policies,pool,20261007)
        self.assertNotEqual(a.slots,different.slots)

    def test_second_replacement_of_same_slot_rejected(self):
        d=self.setup_draft('repeat')
        for _ in range(4):d.step()
        before=json.dumps(d.slots)
        with self.assertRaises(AIError):d.step()
        self.assertEqual(json.dumps(d.slots),before)

    def test_enemy_changes_cannot_change_own_packet(self):
        d=self.setup_draft();before=d.packet('P1','review')
        d.slots['P2'][0]['general_id']=d.reserves['P2'][0]
        d.removed['P2']=['enemy-private'];d.intents['P3']='enemy-private'
        d.picks['P2']=d.reserves['P2'][1];d.ready['P2']=True
        self.assertEqual(before,d.packet('P1','review'))

    def test_nonfull_initial_hp_is_not_max_hp(self):
        d=self.setup_draft()
        manifest=json.loads((ROOT/'docs/general-catalog.json').read_text(encoding='utf-8'))
        gid=next(r['general_id'] for r in manifest['entries'] if r['display_name']=='神孙策')
        stats=d.policies['P1'].entry(gid)['source_stats']
        self.assertTrue(stats['initial_hp_and_max'].startswith('1/6'))
        self.assertEqual(stats['initial_armor'],0)

if __name__=='__main__':unittest.main()
