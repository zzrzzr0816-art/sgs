"""Public-information card posterior. PASS is soft evidence, never proof."""
from collections import Counter
import random


class HandBelief:
    def __init__(self, observation, catalog, pass_likelihood=0.65):
        self.observation=observation
        self.catalog=catalog
        self.pass_likelihood=pass_likelihood
        self.known_hands={pid:set() for pid in observation['players']}
        self.soft_passes={pid:Counter() for pid in observation['players']}
        declared={pid:set() for pid in observation['players']}
        for event in observation.get('public_history',[]):
            if event.get('cancelled'):continue
            data=event.get('data',{});kind=event['event_type']
            cards=[c['uid'] for c in data.get('cards',[]) if c['uid'] in catalog]
            if kind in ('CARD_USE','CARD_RESPONSE','CARD_PLAY'):
                pid=event.get('source')
                material=[c['uid'] for c in data.get('subcards',[]) if c['uid'] in catalog]
                if not material and data.get('card'):material=[data['card']['uid']]
                if pid in declared:
                    declared[pid].update(material)
                    self.known_hands[pid].difference_update(material)
            if kind=='CARD_REVEAL':
                owner=data.get('hand_owner',event.get('source'))
                if owner in self.known_hands:self.known_hands[owner].update(cards)
            elif kind=='CARD_MOVE':
                if event.get('stage')=='BEFORE_CARD_MOVE':continue
                for origin in data.get('from_counts',[]):
                    pid=origin['owner']
                    if origin['zone']=='HAND' and pid in self.known_hands:
                        if cards:
                            self.known_hands[pid].difference_update(cards)
                            declared[pid].difference_update(cards)
                        elif len(declared[pid])>=origin['count']:
                            declared[pid].clear()
                        else:self.known_hands[pid].clear() # Opaque loss invalidates exact ownership.
                for known in self.known_hands.values():known.difference_update(cards)
                dest=data.get('to',[])
                if dest and dest[0]=='HAND' and dest[1] in self.known_hands:
                    self.known_hands[dest[1]].update(cards)
                    self.soft_passes[dest[1]].clear() # New cards weaken old absence evidence.
            elif kind=='CARD_RESPONSE' and not data.get('responded',True):
                pid=event.get('source');requested=data.get('requested_response')
                if pid in self.soft_passes and requested:
                    self.soft_passes[pid][requested]+=1
        self.public_cards=set()
        for pid,p in observation['players'].items():
            for key in ('equipment','judge'):
                self.public_cards.update(c['uid'] for c in p.get(key,[]))
            if 'hand' in p:
                self.known_hands[pid]={c['uid'] for c in p['hand']}
                self.public_cards.update(self.known_hands[pid])
            elif len(self.known_hands[pid])>p['hand_count']:
                self.known_hands[pid].clear()
        self.public_cards.update(c['uid'] for c in observation.get('discard_pile',[]))
        for pid,known in self.known_hands.items():
            if 'hand' not in observation['players'][pid]:known.difference_update(self.public_cards)

    def has_physical(self, hand, name):
        names=('杀','火杀','雷杀') if name=='杀' else (name,)
        return any(self.catalog[u]['name'] in names for u in hand)

    def particles(self, count=64, seed=1700, available=None):
        rng=random.Random(seed)
        available=set(available) if available is not None else set(self.catalog)-self.public_cards
        hidden=[pid for pid,p in self.observation['players'].items() if 'hand' not in p and p['hand_count']]
        known={pid:self.known_hands[pid]&available for pid in hidden}
        used=set().union(*known.values()) if known else set()
        unknown=sorted(available-used)
        proposals=[];weights=[]
        for _ in range(max(1,count)):
            pool=unknown[:];rng.shuffle(pool);offset=0;hands={}
            weight=1.0
            for pid in hidden:
                n=self.observation['players'][pid]['hand_count']-len(known[pid])
                hands[pid]=sorted(known[pid])+pool[offset:offset+n];offset+=n
                for response,passes in self.soft_passes[pid].items():
                    if self.has_physical(hands[pid],response):
                        weight*=self.pass_likelihood**min(3,passes)
            proposals.append({'hands':hands,'draw':pool[offset:]});weights.append(weight)
        return proposals,weights

    def select(self, count, seed=1700, available=None):
        proposals,weights=self.particles(max(64,count*8),seed,available)
        rng=random.Random(seed+1)
        return rng.choices(proposals,weights=weights,k=count)

    def report(self, seed=1700):
        particles,weights=self.particles(256,seed)
        total=sum(weights)
        return {'schema_version':'hand-belief/1.0','evidence':'PUBLIC_INFORMATION_ONLY',
                'assumptions':{'pass_likelihood_with_physical_response':self.pass_likelihood,
                               'pass_is_not_absence_proof':True,'new_hand_gain_resets_soft_pass_evidence':True,
                               'probabilities_calibrated':False,'conversion_included_in_probabilities':False},
                'players':{pid:{'hand_count':p['hand_count'],'known_hand_cards':sorted(self.known_hands[pid]),
                    'physical_response_probability':{name:round(sum(weight for sample,weight in zip(particles,weights)
                          if self.has_physical(sample['hands'].get(pid,[]),name))/total,4)
                           for name in ('闪','杀','桃','无懈可击')},
                    'soft_pass_evidence':dict(self.soft_passes[pid])}
                    for pid,p in self.observation['players'].items() if 'hand' not in p}}
