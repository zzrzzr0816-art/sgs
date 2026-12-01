"""从 FreeKill 影子对局的“逐条日志”（我方识别确认过的真实事件）中抽取规则样本，
用它们校验我方规则引擎的伤害/回复语义（真实数据差分，不驱动 node）。

规则样本：
- 伤害：`X号位·A 受到N点伤害（来自 Y号位·B 的【杀♠10】）`
- 回复：`X号位·A 回复N点体力`（伴随 桃/桃园结义）
我们校验：卡牌 → 基础伤害/回复量 是否与引擎规则一致。
"""
from __future__ import annotations

import json
import re
from dataclasses import dataclass, field
from pathlib import Path

SUIT_SYMBOLS = {'♠': 'spade', '♥': 'heart', '♣': 'club', '♦': 'diamond'}
RANK_MAP = {'A': 1, 'J': 11, 'Q': 12, 'K': 13}

# 引擎规则：卡牌 → 基础伤害（不含链式/铁索等复杂修正）
BASE_DAMAGE = {
    '杀': 1, '火杀': 1, '雷杀': 1, '冰杀': 1, '酒杀': 2,
    '南蛮入侵': 1, '万箭齐发': 1, '决斗': 1, '火攻': 1,
    '借刀杀人': 1, '铁索连环': 0,
}
BASE_HEAL = {'桃': 1, '桃园结义': 1, '华佗': 1}

DAMAGE_RE = re.compile(
    r'(?P<victim>\d)号位·(?P<vname>[^\s]+) 受到(?P<amount>\d+)点伤害'
    r'（来自 (?P<attacker>\d)号位·(?P<aname>[^\s]+) 的【(?P<card>[^】]+)】')
HEAL_RE = re.compile(r'(?P<seat>\d)号位·(?P<name>[^\s]+) 回复(?P<amount>\d+)点体力')
USE_RE = re.compile(r'(?P<seat>\d)号位·(?P<name>[^\s]+) 使用【(?P<card>[^】]+)】')
DISCARD_RE = re.compile(r'(?P<seat>\d)号位·(?P<name>[^\s]+) 弃置【(?P<card>[^】]+)】')


def split_card(label: str) -> tuple[str, str | None, int | None]:
    """把 '杀♠10' / '火杀' 拆成 (基础名, 花色, 点数)。"""
    if not label:
        return '', None, None
    for index, ch in enumerate(label):
        if ch in SUIT_SYMBOLS:
            name = label[:index]
            rest = label[index + 1:]
            rank_text = rest.strip()
            if rank_text in RANK_MAP:
                return name, SUIT_SYMBOLS[ch], RANK_MAP[rank_text]
            if rank_text.isdigit():
                return name, SUIT_SYMBOLS[ch], int(rank_text)
            return name, SUIT_SYMBOLS[ch], None
    return label.strip(), None, None


@dataclass
class RuleSample:
    kind: str                    # damage | heal
    card: str
    amount: int
    seat: int | None = None
    target: int | None = None


@dataclass
class ReplayReport:
    samples: int = 0
    matched: int = 0
    mismatched: int = 0
    errors: list = field(default_factory=list)
    by_kind: dict = field(default_factory=dict)

    def as_dict(self) -> dict:
        return {'samples': self.samples, 'matched': self.matched,
                'mismatched': self.mismatched,
                'match_rate': round(100 * self.matched / max(1, self.samples), 1),
                'by_kind': self.by_kind, 'errors': self.errors[:20]}


def parse_rule_samples(log_text: str) -> list[RuleSample]:
    samples: list[RuleSample] = []
    lines = log_text.splitlines()
    # 记录最近一次“使用【X】”，用于伤害归因（有些伤害行不带卡名）
    for line in lines:
        damage = DAMAGE_RE.search(line)
        if damage:
            name, _suit, _rank = split_card(damage.group('card'))
            samples.append(RuleSample(kind='damage', card=name,
                                      amount=int(damage.group('amount')),
                                      seat=int(damage.group('attacker')),
                                      target=int(damage.group('victim'))))
            continue
        heal = HEAL_RE.search(line)
        if heal:
            samples.append(RuleSample(kind='heal', card='桃',
                                      amount=int(heal.group('amount')),
                                      seat=int(heal.group('seat'))))
    return samples


def check_samples(samples: list[RuleSample]) -> ReplayReport:
    report = ReplayReport()
    by_kind: dict = {}
    for sample in samples:
        report.samples += 1
        stats = by_kind.setdefault(sample.kind, {'total': 0, 'ok': 0})
        stats['total'] += 1
        expected = BASE_DAMAGE.get(sample.card) if sample.kind == 'damage' \
            else BASE_HEAL.get(sample.card)
        if expected is None:
            # 引擎暂未建模板的牌：不计入正确率，单独统计
            stats.setdefault('unsupported', 0)
            stats['unsupported'] += 1
            continue
        # 伤害允许“高于基础值”（酒/铁索/藤甲等尚未建模的加成）；
        # 低于基础值才视为规则不一致；回复必须精确相等。
        if sample.kind == 'damage':
            ok = sample.amount >= expected
        else:
            ok = sample.amount == expected
        if ok:
            report.matched += 1
            stats['ok'] += 1
        else:
            report.mismatched += 1
            report.errors.append(f'{sample.kind} {sample.card}: 日志 {sample.amount} '
                                 f'vs 引擎 {expected}')
    report.by_kind = by_kind
    return report


def check_session_dir(path: Path) -> ReplayReport:
    log = Path(path) / '逐条日志.txt'
    if not log.exists():
        return ReplayReport()
    return check_samples(parse_rule_samples(log.read_text(encoding='utf-8',
                                                         errors='ignore')))


ROLE_OFFSET = {'SELF': 0, 'RIGHT': 1, 'TOP': 2, 'LEFT': 3}
DAMAGE_CAPABLE = set(BASE_DAMAGE) - {'铁索连环'}
TIME_RE = re.compile(r'(?P<h>\d{2}):(?P<m>\d{2}):(?P<s>\d{2})')


def _parse_clock(text: str):
    match = TIME_RE.search(str(text or ''))
    if not match:
        return None
    return int(match.group('h')) * 3600 + int(match.group('m')) * 60 + int(match.group('s'))


def _seats_from_board(board: dict, own_seat) -> dict:
    """把 role->hp 映射为 seat->hp（依赖 own_seat 与 2v2 环顺序）。"""
    seats = {}
    if not isinstance(own_seat, int):
        return seats
    for role, row in (board or {}).items():
        if not isinstance(row, dict):
            continue
        offset = ROLE_OFFSET.get(str(role).upper())
        if offset is None:
            continue
        seat = (own_seat - 1 + offset) % 4 + 1
        hp = row.get('hp')
        if isinstance(hp, int):
            seats[seat] = hp
    return seats


def parse_observation_samples(observations_path: Path, log_text: str = '') -> list[RuleSample]:
    """通过观测帧里的血量下降推导伤害样本（用日志中的最近使用牌归因）。"""
    samples: list[RuleSample] = []
    # 最近使用事件（时间秒, 座位, 牌名）
    uses: list[tuple[int, int, str]] = []
    for line in (log_text or '').splitlines():
        use = USE_RE.search(line)
        if not use:
            continue
        clock = _parse_clock(line)
        if clock is None:
            continue
        name, _suit, _rank = split_card(use.group('card'))
        if name in DAMAGE_CAPABLE:
            uses.append((clock, int(use.group('seat')), name))
    uses.sort()
    if not observations_path.exists():
        return samples
    prev: dict[int, int] = {}
    for line in observations_path.read_text(encoding='utf-8', errors='ignore').splitlines():
        line = line.strip()
        if not line:
            continue
        try:
            row = json.loads(line)
        except json.JSONDecodeError:
            continue
        stage = row.get('stage')
        if stage not in ('PLAY', 'DISCARD_SELECTION', 'PROMPT_PANEL', 'SELECT_TARGET'):
            prev = {}
            continue
        seats = _seats_from_board(row.get('board') or {}, row.get('own_seat'))
        clock = _parse_clock(row.get('observed_at') or '')
        for seat, hp in seats.items():
            before = prev.get(seat)
            if before is not None and hp < before and clock is not None:
                amount = before - hp
                card = ''
                for use_clock, _use_seat, use_name in reversed(uses):
                    if use_clock <= clock and clock - use_clock <= 10:
                        card = use_name
                        break
                if card:
                    samples.append(RuleSample(kind='damage', card=card,
                                              amount=amount, target=seat))
        prev = seats
    return samples


def check_session_dir_full(path: Path) -> ReplayReport:
    """文本伤害/回复事件 + 观测血量下降 两类样本一起校验。"""
    log = Path(path) / '逐条日志.txt'
    text = log.read_text(encoding='utf-8', errors='ignore') if log.exists() else ''
    samples = parse_rule_samples(text)
    samples.extend(parse_observation_samples(Path(path) / 'observations.jsonl', text))
    return check_samples(samples)
