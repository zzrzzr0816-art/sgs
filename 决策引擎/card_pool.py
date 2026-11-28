"""Versioned printed-card inventory, separate from executable effect rules."""
from collections import Counter
import json
from pathlib import Path

class CardPool:
    def __init__(self, catalog):
        if catalog.get('schema_version') != 'card-pool/0.1':
            raise ValueError('不支持的牌库版本')
        self.catalog = catalog
        self.by_name = {c['display_name']: c for c in catalog['cards']}
        if len(self.by_name) != len(catalog['cards']):
            raise ValueError('重复牌种名称')
        ids=[c['catalog_copy_id'] for c in catalog['copies']]
        if len(set(ids))!=len(ids) or len(ids)!=catalog['total_cards']:
            raise ValueError('副本ID或总数量冲突')
        kinds={c['card_id']:c for c in catalog['cards']}
        counts=Counter()
        for c in catalog['copies']:
            if c['card_id'] not in kinds or c['printed_name']!=kinds[c['card_id']]['display_name']:
                raise ValueError('未知或冲突的副本牌种')
            if c['printed_suit'] not in {'spade','heart','club','diamond'} or type(c['printed_rank']) is not int or not 1<=c['printed_rank']<=13:
                raise ValueError('花色或点数无效')
            counts[c['card_id']]+=1
        if any(counts[c['card_id']]!=c['quantity'] for c in catalog['cards']):
            raise ValueError('牌种数量冲突')
        if dict(Counter(c['printed_suit'] for c in catalog['copies'])) != catalog['suit_counts']:
            raise ValueError('总花色数量冲突')

    @classmethod
    def load(cls, path):
        return cls(json.loads(Path(path).read_text(encoding='utf-8-sig')))

    def matching_copies(self, name=None, suit=None, rank=None):
        return [c for c in self.catalog['copies'] if
                (name is None or c['printed_name']==name) and
                (suit is None or c['printed_suit']==suit) and
                (rank is None or c['printed_rank']==rank)]
