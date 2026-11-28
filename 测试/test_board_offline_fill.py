"""P3 视觉字段（装备/判定区/alive）离线回放统计与回归。

before：会话 observations.jsonl 中同一批帧（frames/ 下有 PNG 的帧）的 board 字段；
after ：用当前 board.read_board + PortraitStatusReader 重放这些 PNG 得到的字段。
口径与 脚本/audit_algorithm_feed.py 一致：只统计“对局帧”，即排除
MATCH_RESULT / SELECT_GENERAL / HUMAN_ROOM / MULLIGAN 的帧；
填充率 = 该 (座位,字段) 在帧上非 None 的比例。

用法：
    python -X utf8 测试/test_board_offline_fill.py 对局记录/实机识屏_20261128_145022
"""
from __future__ import annotations

import argparse
import collections
import json
import os
import re
import sys

import cv2
import numpy as np

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

from 屏幕桥接.board import read_board
from 屏幕桥接.portrait_status import PortraitStatusReader

SKIP_STAGES = {'MATCH_RESULT', 'SELECT_GENERAL', 'HUMAN_ROOM', 'MULLIGAN'}
ROLES = ('TOP', 'LEFT', 'RIGHT', 'SELF')
FIELDS = ('equipment', 'judge_zone', 'alive')
FRAME_NAME = re.compile(r'frame-(\d+)\.png$')


def frame_numbers(frames_dir):
    numbers = []
    for name in os.listdir(frames_dir):
        match = FRAME_NAME.search(name)
        if match:
            numbers.append(int(match.group(1)))
    return sorted(numbers)


def load_observations(path, numbers):
    wanted = set(numbers)
    found = {}
    with open(path, encoding='utf-8') as stream:
        for line in stream:
            try:
                row = json.loads(line)
            except ValueError:
                continue
            number = row.get('number')
            if number in wanted:
                found[number] = row
                if len(found) == len(wanted):
                    break
    return found


def read_png(path):
    return cv2.imdecode(np.frombuffer(open(path, 'rb').read(), np.uint8),
                        cv2.IMREAD_COLOR)


def _field_rates(rows, frames):
    hits = collections.Counter()
    for number in frames:
        board = rows.get(number) or {}
        for role in ROLES:
            player = board.get(role) or {}
            for name in FIELDS:
                if player.get(name) is not None:
                    hits[role, name] += 1
    return {f'{role}.{name}': round(hits[role, name] / max(1, len(frames)), 4)
            for role in ROLES for name in FIELDS}


def _seat_visible(board):
    """True when this frame is an in-match seat board, not a draft/dialog.

    A draft/general-pick screen can be misclassified as UNKNOWN by the old
    stage reader; seat HP dots or the ally/enemy badges are the evidence that
    the four seat cards are actually on screen.
    """
    hits = 0
    for role in ROLES:
        row = board.get(role) or {}
        if row.get('hp') is not None or row.get('relationship') in ('ALLY', 'ENEMY'):
            hits += 1
    return hits >= 2


def evaluate(session_dir, limit=None):
    """Return before/after fill rates over the PNG frames of one session."""
    frames_dir = os.path.join(session_dir, 'frames')
    numbers = frame_numbers(frames_dir)
    observations = load_observations(
        os.path.join(session_dir, 'observations.jsonl'), numbers)
    frames = [number for number in numbers
              if (observations.get(number) or {}).get('stage') not in SKIP_STAGES
              and number in observations]
    if limit:
        frames = frames[:limit]
    reader = PortraitStatusReader()
    after_rows = {}
    seat_frames = []
    reasons = collections.Counter()
    conflicts = collections.Counter()
    for number in frames:
        image = read_png(os.path.join(frames_dir, 'frame-%06d.png' % number))
        board = read_board(image)
        status = reader.read(image, list(board))
        for role in ROLES:
            board[role].update(status.get(role) or {})
        after_rows[number] = board
        if _seat_visible(board):
            seat_frames.append(number)
        for role in ROLES:
            row = board.get(role) or {}
            reasons['equipment', str(row.get('equipment_reason'))] += 1
            reasons['judge_zone', str(row.get('judge_reason'))] += 1
            reasons['alive', str(row.get('alive_reason'))] += 1
            if row.get('alive') is None:
                reasons['alive_none_stage', str(
                    (observations.get(number) or {}).get('stage'))] += 1
            observed = ((observations[number].get('board') or {})
                        .get(role) or {}).get('equipment')
            if observed and not row.get('equipment'):
                conflicts['equipment_lost'] += 1
            if not observed and row.get('equipment'):
                conflicts['equipment_gained'] += 1
    before_rows = {number: (observations[number].get('board') or {})
                   for number in frames}
    result = {
        'session': os.path.basename(session_dir),
        'frames': len(frames),
        'seat_frames': len(seat_frames),
        'before': _field_rates(before_rows, frames),
        'after': _field_rates(after_rows, frames),
        'before_seat': _field_rates(before_rows, seat_frames),
        'after_seat': _field_rates(after_rows, seat_frames),
        'reasons': {f'{kind}|{why}': count
                    for (kind, why), count in sorted(reasons.items())},
        'conflicts_vs_observations': dict(conflicts),
    }
    return result


def main(argv=None):
    parser = argparse.ArgumentParser()
    parser.add_argument('sessions', nargs='+')
    parser.add_argument('--limit', type=int, default=None)
    args = parser.parse_args(argv)
    result = [evaluate(path, args.limit) for path in args.sessions]
    print(json.dumps(result, ensure_ascii=False, indent=1))
    return result


# --------------------------------------------------------------------------
# 回归用例：字段语义（不跑整场回放）
# --------------------------------------------------------------------------
FIXTURE = os.path.join(
    os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
    '对局记录', '识屏回归样本', '武将与装备')


def _fixture_image(name='frame-010680.png'):
    return read_png(os.path.join(FIXTURE, name))


def test_alive_always_carries_a_reason():
    image = _fixture_image()
    board = read_board(image)
    assert set(board) == set(ROLES)
    for role, row in board.items():
        assert row.get('alive') in (True, False, None)
        assert isinstance(row.get('alive_reason'), str) and row['alive_reason']
        if row['alive'] is None:
            assert row['alive_reason'] == 'NO_VISIBLE_EVIDENCE'
        if row['alive'] is True:
            assert row['alive_reason'] in ('HP_DOTS', 'PORTRAIT_BADGE')


def test_equipment_slots_are_explicit_per_seat():
    from 屏幕桥接.portrait_status import EQUIPMENT_SLOTS, PortraitStatusReader

    image = _fixture_image()
    status = PortraitStatusReader().read(image, ['TOP', 'LEFT', 'RIGHT', 'SELF'])
    assert status
    for row in status.values():
        if 'equipment' in row:
            assert set(row.get('equipment_slots') or {}) == set(EQUIPMENT_SLOTS)
            assert row.get('equipment_reason') in (
                'DETECTED', 'NO_EQUIPMENT_ROW', 'READABLE_NO_EQUIPMENT_ROW',
                'LAST_CONFIRMED_OCR_RATE_LIMIT')
            for slot, name in (row.get('equipment_slots') or {}).items():
                assert name is None or isinstance(name, str)
        if 'judge_zone' in row:
            assert row.get('judge_count') == len(row['judge_zone'])
            assert row.get('judge_reason') in ('BADGE_OR_LABEL', 'NO_DELAYED_TRICK')


def test_blank_frame_never_claims_alive_or_equipment():
    blank = np.zeros((788, 431, 3), np.uint8)
    board = read_board(blank)
    for row in board.values():
        assert row.get('alive') is None
        assert row.get('alive_reason') == 'NO_VISIBLE_EVIDENCE'
    from 屏幕桥接.portrait_status import PortraitStatusReader

    status = PortraitStatusReader().read(blank, ['TOP', 'LEFT', 'RIGHT', 'SELF'])
    for row in (status or {}).values():
        assert 'equipment' not in row
        assert 'judge_zone' not in row
        assert row.get('equipment_reason') == 'DIM_OR_OCCLUDED'


if __name__ == '__main__':
    main()
