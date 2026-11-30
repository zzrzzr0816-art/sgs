"""ActionPlan：唯一动作契约（决策层 → 执行层）。

三个决策来源（贪心 UI 策略 / 新月杀 AI 建议 / 手动）都只产出本结构；
执行层只消费 `to_click_action()` 的结果（交给 action_clicker 固定点击）。

规范见 `文档资料/架构与维护规范.md` 第三节。
"""
from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Mapping

SCHEMA_VERSION = 'sgs-action-plan/1.0'
KINDS = ('USE_CARD', 'RESPOND', 'USE_SKILL', 'PROMPT_RESPONSE', 'DISCARD',
         'PASSIVE', 'SKILL_SELECT', 'CONVERT')
SOURCES = ('GREEDY_UI', 'AI_SUGGESTION', 'MANUAL')


class ActionPlanError(ValueError):
    """契约非法：字段缺失/类型错误/取值不在枚举内。"""

    def __init__(self, code: str, reason_zh: str, detail=None):
        super().__init__(f'{code}: {reason_zh}')
        self.code = code
        self.reason_zh = reason_zh
        self.detail = detail or {}

    def to_dict(self):
        return {'ok': False, 'code': self.code, 'reason_zh': self.reason_zh,
                'detail': self.detail}


def norm_card(card) -> dict | None:
    """规范化牌面 {name, suit, rank}；不完整返回 None（不猜）。"""
    if not isinstance(card, Mapping):
        return None
    name = card.get('name')
    if not name:
        return None
    suit = card.get('suit')
    rank = card.get('rank', card.get('number'))
    return {'name': str(name), 'suit': suit, 'rank': rank}


def parse_time(value) -> datetime | None:
    if value is None:
        return None
    text = str(value).strip()
    if not text:
        return None
    if text.endswith('Z'):
        text = text[:-1] + '+00:00'
    try:
        dt = datetime.fromisoformat(text)
    except ValueError:
        return None
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    return dt


@dataclass(frozen=True)
class ActionPlan:
    kind: str
    source: str
    card: dict | None = None
    card_center: tuple[int, int] | None = None
    as_card: str | None = None
    skill: str | None = None
    targets: tuple[int, ...] = ()
    cost_cards: tuple[dict, ...] = ()
    decision: str | None = None
    cards_needed: int | None = None
    evidence_time: datetime | None = None
    evidence_frame: int | None = None
    schema: str = SCHEMA_VERSION

    def __post_init__(self):
        if self.kind not in KINDS:
            raise ActionPlanError('INVALID_KIND', f'动作类型 {self.kind} 不在允许集合',
                                  {'kinds': list(KINDS)})
        if self.source not in SOURCES:
            raise ActionPlanError('INVALID_SOURCE', f'来源 {self.source} 不在允许集合',
                                  {'sources': list(SOURCES)})
        if self.kind in ('USE_CARD', 'RESPOND') and not self.card:
            raise ActionPlanError('CARD_REQUIRED', f'{self.kind} 必须给出牌面')
        if self.kind == 'USE_SKILL' and not self.skill:
            raise ActionPlanError('SKILL_REQUIRED', 'USE_SKILL 必须给出技能名')
        if self.kind == 'PROMPT_RESPONSE' and self.decision not in ('CONFIRM', 'CANCEL'):
            raise ActionPlanError('DECISION_REQUIRED', 'PROMPT_RESPONSE 必须给出 CONFIRM/CANCEL')
        if self.decision is not None and self.decision not in ('CONFIRM', 'CANCEL'):
            raise ActionPlanError('INVALID_DECISION', f'decision={self.decision} 非法')
        if not isinstance(self.targets, tuple) or any(
                not isinstance(seat, int) for seat in self.targets):
            raise ActionPlanError('INVALID_TARGETS', 'targets 必须是座位号整数元组',
                                  {'targets': list(self.targets)})

    # ---- 构造 ----------------------------------------------------------
    @classmethod
    def from_mapping(cls, action: Mapping, *, source: str = 'GREEDY_UI',
                     evidence_time=None, evidence_frame=None) -> 'ActionPlan':
        if not isinstance(action, Mapping):
            raise ActionPlanError('NOT_MAPPING', '动作必须是 mapping')
        kind = str(action.get('kind') or '').upper()
        card = norm_card(action.get('card'))
        cards = action.get('cost_cards') or ()
        cost_cards = tuple(c for c in (norm_card(item) for item in cards) if c)
        targets = action.get('targets') or action.get('target_seats') or ()
        try:
            targets = tuple(int(seat) for seat in targets)
        except (TypeError, ValueError):
            raise ActionPlanError('INVALID_TARGETS', 'targets 必须是座位号整数元组',
                                  {'targets': list(targets)})
        hint = action.get('card_center')
        if hint is None and isinstance(action.get('card'), Mapping):
            hint = action['card'].get('center')
        card_center = None
        if isinstance(hint, (list, tuple)) and len(hint) == 2:
            try:
                card_center = (int(hint[0]), int(hint[1]))
            except (TypeError, ValueError):
                card_center = None
        return cls(kind=kind, source=source, card=card, card_center=card_center,
                   as_card=action.get('as_card'),
                   skill=action.get('skill'),
                   targets=targets, cost_cards=cost_cards,
                   decision=(str(action['decision']).upper()
                             if action.get('decision') else None),
                   cards_needed=action.get('cards_needed'),
                   evidence_time=parse_time(evidence_time),
                   evidence_frame=(int(evidence_frame)
                                   if evidence_frame is not None else None))

    # ---- 输出 ----------------------------------------------------------
    def to_click_action(self) -> dict:
        """转成 action_clicker 需要的动作 dict（执行层唯一入口）。"""
        out: dict = {'kind': self.kind}
        if self.card:
            out['card'] = dict(self.card)
        if self.card_center:
            out['card_center'] = list(self.card_center)
        if self.as_card:
            out['as_card'] = self.as_card
        if self.skill:
            out['skill'] = self.skill
        if self.targets:
            out['targets'] = list(self.targets)
        if self.cost_cards:
            out['cost_cards'] = [dict(card) for card in self.cost_cards]
        if self.decision:
            out['decision'] = self.decision
        if self.cards_needed is not None:
            out['cards_needed'] = int(self.cards_needed)
        return out

    def to_dict(self) -> dict:
        data = self.to_click_action()
        data.update({'schema': self.schema, 'source': self.source,
                     'evidence_time': (self.evidence_time.isoformat()
                                       if self.evidence_time else None),
                     'evidence_frame': self.evidence_frame})
        return data
