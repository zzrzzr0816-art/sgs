"""我方规则资产 IR 的加载与校验（Phase 2 基础）。"""
from __future__ import annotations

import json
from dataclasses import dataclass, field
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
ASSETS = ROOT / '规则资产'
ASSET_VERSION = 'freekill-assets/1'

CARD_TYPES = {'basic', 'trick', 'equip'}


class AssetError(ValueError):
    pass


def _load_items(name: str) -> dict:
    path = ASSETS / name
    if not path.exists():
        raise AssetError(f'缺少规则资产: {path}')
    payload = json.loads(path.read_text(encoding='utf-8'))
    if payload.get(ASSET_VERSION) is not True:
        raise AssetError(f'{name}: 版本标记错误')
    return payload.get('items') or {}


@dataclass(frozen=True)
class CardDef:
    id: str
    type: str
    skill: str | None = None
    is_damage_card: bool | None = None
    is_passive: bool | None = None
    sub_type: int | None = None
    derived: bool = False
    name_zh: str | None = None

    @classmethod
    def from_row(cls, row: dict) -> 'CardDef':
        if row.get('type') not in CARD_TYPES:
            raise AssetError(f"card {row.get('id')}: 非法类型 {row.get('type')!r}")
        return cls(id=row['id'], type=row['type'], skill=row.get('skill'),
                   is_damage_card=row.get('is_damage_card'),
                   is_passive=row.get('is_passive'),
                   sub_type=row.get('sub_type'),
                   derived=bool(row.get('derived')),
                   name_zh=row.get('name_zh'))


@dataclass(frozen=True)
class SkillDef:
    id: str
    events: tuple = ()
    frequency: str | None = None
    name_zh: str | None = None

    @classmethod
    def from_row(cls, row: dict) -> 'SkillDef':
        return cls(id=row['id'], events=tuple(row.get('events') or ()),
                   frequency=row.get('frequency'), name_zh=row.get('name_zh'))


@dataclass(frozen=True)
class GeneralDef:
    id: str
    kingdom: str
    max_hp: int
    skills: tuple = ()
    name_zh: str | None = None

    @classmethod
    def from_row(cls, row: dict) -> 'GeneralDef':
        hp = row.get('max_hp')
        if not isinstance(hp, int) or not 1 <= hp <= 10:
            raise AssetError(f"general {row.get('id')}: 非法体力 {hp!r}")
        if not row.get('kingdom'):
            raise AssetError(f"general {row.get('id')}: 缺势力")
        return cls(id=row['id'], kingdom=row['kingdom'], max_hp=hp,
                   skills=tuple(row.get('skills') or ()), name_zh=row.get('name_zh'))


@dataclass
class RuleAssets:
    cards: dict = field(default_factory=dict)
    generals: dict = field(default_factory=dict)
    skills: dict = field(default_factory=dict)
    translations: dict = field(default_factory=dict)

    @classmethod
    def load(cls) -> 'RuleAssets':
        cards = {cid: CardDef.from_row(row) for cid, row in _load_items('cards.json').items()}
        generals = {gid: GeneralDef.from_row(row)
                    for gid, row in _load_items('generals.json').items()}
        skills = {sid: SkillDef.from_row(row)
                  for sid, row in _load_items('skills.json').items()}
        return cls(cards=cards, generals=generals, skills=skills,
                   translations=_load_items('translations.json'))

    def problems(self) -> list[str]:
        issues: list[str] = []
        for cid, card in self.cards.items():
            if card.skill and card.skill not in self.skills:
                issues.append(f'card {cid}: 技能 {card.skill} 未定义')
        for gid, general in self.generals.items():
            for skill in general.skills:
                base = str(skill).rstrip('&')
                if base and base not in self.skills:
                    issues.append(f'general {gid}: 技能 {base} 未定义')
        return issues

    def coverage(self) -> dict:
        return {
            'cards': len(self.cards),
            'generals': len(self.generals),
            'skills': len(self.skills),
            'translations': len(self.translations),
        }


_CACHE: RuleAssets | None = None


def load_assets(force: bool = False) -> RuleAssets:
    global _CACHE
    if _CACHE is None or force:
        _CACHE = RuleAssets.load()
    return _CACHE
