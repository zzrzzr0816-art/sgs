"""算法输入完整率闸门：读取 <会话目录>/算法输入.jsonl，按字段统计并判定。

用法：
    python -X utf8 脚本/verify_algorithm_feed.py <会话目录> [--basis match|official]
        [--json] [--problems N] [--min-targets 0.90]

分母口径：
  * ``match``（默认）：对局有效帧 = 首个日志事件前 1s 到末个日志事件后 3s 之间、
    且 stage 不在 {MATCH_RESULT, SELECT_GENERAL, HUMAN_ROOM, MULLIGAN} 的帧；
  * ``official``：只按 stage 排除 4 阶段（与 脚本/audit_algorithm_feed.py 粗口径一致）。

任一指标低于阈值时退出码为 1；全部通过退出码 0。
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from 屏幕桥接.algorithm_feed import (  # noqa: E402
    DEFAULT_FEED_NAME, EXCLUDED_STAGES, MATCH_WINDOW_PAD_AFTER_SEC,
    MATCH_WINDOW_PAD_BEFORE_SEC, TARGET_CARDS, format_card, load_feed, load_session,
)

THRESHOLDS = {
    'general_each_seat': 1.00,
    'hp_each_seat': 0.95,
    'hand_count_each_seat': 0.95,
    'equipment_each_seat': 0.85,
    'judge_each_seat': 0.85,
    'alive_each_seat': 0.95,
    'own_hand_complete': 0.90,
    'round': 0.90,
    'phase': 0.90,
    'targets': 0.90,
}
SEATS = ('1', '2', '3', '4')
# 只有这些“自己的决策窗口”里才要求自己手牌完整；对手回合/动画期间手牌不是算法输入。
OWN_DECISION_STAGES = frozenset({
    'PLAY', 'CARD_PICK', 'SELECT_TARGET', 'DISCARD_SELECTION',
    'PROMPT_PANEL', 'SKILL_PROMPT',
})


def _rate(hits, total):
    return (hits / total) if total else None


def _match_window(session_dir):
    """返回 (lo, hi) 本地秒或 None；来自逐条日志首末事件。"""
    try:
        builder = load_session(session_dir)
    except (ValueError, OSError):
        return None
    if not builder.log_events:
        return None
    secs = [event.sec for event in builder.log_events]
    return min(secs) - MATCH_WINDOW_PAD_BEFORE_SEC, max(secs) + MATCH_WINDOW_PAD_AFTER_SEC


def _frame_local_sec(record, day):
    from datetime import datetime, timezone, timedelta
    tz = timezone(timedelta(hours=8))
    local = datetime.fromisoformat(record['observed_at']).astimezone(tz)
    return (local - day).total_seconds()


def _is_target_action(event):
    """event 是否为一次“需要单体目标的主动使用”（合并口径，排除响应打出）。"""
    event = event or {}
    card = event.get('card') or {}
    if card.get('name') not in TARGET_CARDS:
        return False
    text = event.get('text') or ''
    if '使用【' not in text or '响应' in text:
        return False
    return True


def _action_key(event):
    card = (event or {}).get('card') or {}
    face = format_card(card)
    text = (event or {}).get('text') or ''
    if face is None:
        face = (event or {}).get('kind', '') + ':' + text[:20]
    return (face, (event or {}).get('round'), (event or {}).get('seat'))


def _target_expected(record):
    """当前/最近一次主动使用是否需要单体目标（看 events 里最新的主动出牌事件）。"""
    for event in list(record.get('events') or [])[-4:][::-1]:
        if _is_target_action(event):
            return True
    return False


def evaluate(session_dir, basis='match', feed_name=DEFAULT_FEED_NAME):
    session_dir = Path(session_dir)
    day = None
    window = None
    if basis == 'match':
        try:
            from 屏幕桥接.algorithm_feed import detect_session_clock
            day, _seat, _first, _last = detect_session_clock(session_dir)
        except (ValueError, OSError):
            day = None
        window = _match_window(session_dir) if day else None
    feed_path = session_dir / feed_name
    if not feed_path.exists():
        return {'session': session_dir.name, 'error': f'缺少 {feed_name}',
                'passed': False, 'metrics': {}, 'frames': 0}
    relevant = []
    for record in load_feed(feed_path):
        if record.get('stage') in EXCLUDED_STAGES:
            continue
        if window is not None:
            sec = _frame_local_sec(record, day)
            if sec < window[0] or sec > window[1]:
                continue
        relevant.append(record)
    total = len(relevant)
    metrics = {}

    def add(name, hits, denominator, threshold):
        rate = _rate(hits, denominator)
        metrics[name] = {'hits': hits, 'total': denominator, 'rate': rate,
                         'target': threshold,
                         'pass': None if rate is None else rate >= threshold}

    general_hits = 0
    hp_hits = hand_hits = equip_hits = judge_hits = alive_hits = 0
    round_hits = phase_hits = own_hand_hits = 0
    per_seat = {seat: {'general': 0, 'hp': 0, 'hand_count': 0, 'equipment': 0,
                       'judge': 0, 'alive': 0} for seat in SEATS}
    own_turn_frames = 0
    target_actions = {}
    target_frame_expected = target_frame_hits = 0
    for record in relevant:
        seats = record.get('seats') or {}
        own = record.get('own') or {}
        seat_rows = [seats.get(seat) or {} for seat in SEATS]
        if all(row.get('general') for row in seat_rows):
            general_hits += 1
        if all(row.get('hp') is not None for row in seat_rows):
            hp_hits += 1
        if all(row.get('hand_count') is not None for row in seat_rows):
            hand_hits += 1
        if all(row.get('equipment') is not None for row in seat_rows):
            equip_hits += 1
        if all(row.get('judge') is not None for row in seat_rows):
            judge_hits += 1
        if all(row.get('alive') is not None for row in seat_rows):
            alive_hits += 1
        for seat in SEATS:
            row = seats.get(seat) or {}
            for field in per_seat[seat]:
                if row.get(field) is not None:
                    per_seat[seat][field] += 1
        if record.get('round') is not None:
            round_hits += 1
        if record.get('phase'):
            phase_hits += 1
        own_seat = own.get('seat')
        turn_seat = record.get('turn_seat')
        if own_seat is not None and turn_seat == own_seat \
                and record.get('stage') in OWN_DECISION_STAGES:
            own_turn_frames += 1
            if own.get('hand_complete'):
                own_hand_hits += 1
        for event in record.get('events') or []:
            if not _is_target_action(event):
                continue
            entry = target_actions.setdefault(_action_key(event), {'known': False})
            if event.get('target') is not None:
                entry['known'] = True
        if _target_expected(record):
            target_frame_expected += 1
            if record.get('targets'):
                target_frame_hits += 1
    # 四将名：每个座位都必须 100%
    add('general_all_seats', general_hits, total, THRESHOLDS['general_each_seat'])
    for seat in SEATS:
        add(f'general_seat{seat}', per_seat[seat]['general'], total,
            THRESHOLDS['general_each_seat'])
    add('hp_all_seats', hp_hits, total, THRESHOLDS['hp_each_seat'])
    for seat in SEATS:
        add(f'hp_seat{seat}', per_seat[seat]['hp'], total, THRESHOLDS['hp_each_seat'])
    add('hand_count_all_seats', hand_hits, total, THRESHOLDS['hand_count_each_seat'])
    add('equipment_all_seats', equip_hits, total, THRESHOLDS['equipment_each_seat'])
    for seat in SEATS:
        add(f'equipment_seat{seat}', per_seat[seat]['equipment'], total,
            THRESHOLDS['equipment_each_seat'])
    add('judge_all_seats', judge_hits, total, THRESHOLDS['judge_each_seat'])
    for seat in SEATS:
        add(f'judge_seat{seat}', per_seat[seat]['judge'], total,
            THRESHOLDS['judge_each_seat'])
    add('alive_all_seats', alive_hits, total, THRESHOLDS['alive_each_seat'])
    for seat in SEATS:
        add(f'alive_seat{seat}', per_seat[seat]['alive'], total,
            THRESHOLDS['alive_each_seat'])
    add('own_hand_complete_own_turn', own_hand_hits, own_turn_frames,
        THRESHOLDS['own_hand_complete'])
    add('round', round_hits, total, THRESHOLDS['round'])
    add('phase', phase_hits, total, THRESHOLDS['phase'])
    action_total = len(target_actions)
    action_known = sum(1 for item in target_actions.values() if item['known'])
    # 闸门使用帧级口径（与历史“目标待确认行”口径对齐）；事件级做参考输出。
    add('targets', target_frame_hits, target_frame_expected, THRESHOLDS['targets'])
    # N/A（分母为 0，例如整局没有自己的决策窗口）不视为失败，但会在输出中显示。
    passed = all(item['pass'] is not False for item in metrics.values())
    return {'session': session_dir.name, 'basis': basis, 'frames': total,
            'ownTurnFrames': own_turn_frames,
            'targetActions': action_total, 'targetActionsKnown': action_known,
            'targetFrameRate': _rate(target_frame_hits, target_frame_expected),
            'passed': passed, 'metrics': metrics}


def main(argv=None):
    parser = argparse.ArgumentParser(description='算法输入完整率闸门')
    parser.add_argument('sessions', nargs='*',
                        default=['对局记录/实机识屏_20261128_145022',
                                 '对局记录/实机识屏_20261128_142223',
                                 '对局记录/实机识屏_20261128_005549'])
    parser.add_argument('--basis', choices=('match', 'official'), default='match')
    parser.add_argument('--feed-name', default=DEFAULT_FEED_NAME)
    parser.add_argument('--json', action='store_true')
    args = parser.parse_args(argv)
    reports = []
    for session in args.sessions:
        path = Path(session)
        if not path.is_absolute():
            path = ROOT / path
        reports.append(evaluate(path, basis=args.basis, feed_name=args.feed_name))
    if args.json:
        print(json.dumps(reports, ensure_ascii=False, indent=1))
    else:
        for report in reports:
            print('=' * 78)
            print(f"{report.get('session')}  basis={report.get('basis')}  "
                  f"frames={report.get('frames')}  passed={report.get('passed')}")
            if 'error' in report:
                print('  ERROR', report['error'])
                continue
            for name, item in report['metrics'].items():
                rate = item['rate']
                shown = 'N/A' if rate is None else f'{rate * 100:6.2f}%'
                flag = 'PASS' if item['pass'] else 'FAIL'
                if item['pass'] is None:
                    flag = 'N/A '
                print(f"  {flag} {name:26s} {shown}  "
                      f"({item['hits']}/{item['total']}, 目标 {item['target'] * 100:.0f}%)")
    failed = [report for report in reports if not report.get('passed')]
    return 0 if not failed else 1


if __name__ == '__main__':
    raise SystemExit(main())
