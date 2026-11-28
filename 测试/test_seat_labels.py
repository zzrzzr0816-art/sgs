"""座位号 / own_seat / 界将前缀离线回放验收。

真实帧：对局记录/实机识屏_20261128_175922（画面标签 SELF=一号位、TOP=三号位、
LEFT=四号位、RIGHT=二号位；SELF 武将名 界魏延）。

用法：
    python -X utf8 测试/test_seat_labels.py [会话目录 ...]
"""
from __future__ import annotations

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

from 屏幕桥接.seat_labels import (ROLES, SeatLabelReader, read_own_seat,
                                  read_seat_labels, read_self_general,
                                  split_display_name)

FRAME_NAME = re.compile(r'frame-(\d+)\.png$')
DEFAULT_SESSION = os.path.join(ROOT, '对局记录', '实机识屏_20261128_175922')
EXPECTED_SEATS = {'SELF': 1, 'TOP': 3, 'LEFT': 4, 'RIGHT': 2}
EXPECTED_SELF_DISPLAY = '界魏延'
FRAME_3480 = os.path.join(DEFAULT_SESSION, 'frames', 'frame-003480.png')


def read_png(path):
    return cv2.imdecode(np.frombuffer(open(path, 'rb').read(), np.uint8),
                        cv2.IMREAD_COLOR)


def frame_numbers(frames_dir):
    numbers = []
    for name in os.listdir(frames_dir):
        match = FRAME_NAME.search(name)
        if match:
            numbers.append(int(match.group(1)))
    return sorted(numbers)


def evaluate(session_dir=DEFAULT_SESSION, limit=None):
    frames_dir = os.path.join(session_dir, 'frames')
    numbers = frame_numbers(frames_dir)
    if limit:
        numbers = numbers[:limit]
    reader = SeatLabelReader()
    stats = collections.Counter()
    seat_reads = collections.Counter()
    seat_wrong = collections.Counter()
    display = collections.Counter()
    own_seat = collections.Counter()
    cached = collections.Counter()
    for number in numbers:
        image = read_png(os.path.join(frames_dir, 'frame-%06d.png' % number))
        labels = reader.read(image)
        own = (labels.get('SELF') or {}).get('seat')
        own_seat['known' if own is not None else 'unknown'] += 1
        if own is not None and own != EXPECTED_SEATS['SELF']:
            own_seat['wrong'] += 1
        for role in ROLES:
            row = labels.get(role) or {}
            stats[f'{role}.frames'] += 1
            if row.get('source') == 'SEAT_LABEL' and row.get('seat') is not None:
                stats[f'{role}.direct'] += 1
                if row['seat'] == EXPECTED_SEATS[role]:
                    seat_reads[role] += 1
                else:
                    seat_wrong[role] += 1
            if row.get('seat') is not None:
                cached[f'{role}.known'] += 1
                if row['seat'] == EXPECTED_SEATS[role]:
                    cached[f'{role}.correct'] += 1
        name = reader.self_general(image)
        stats['frames'] += 1
        text = (name or {}).get('display_name')
        if text:
            display['read'] += 1
            display[text] += 1
            if text == EXPECTED_SELF_DISPLAY:
                display['correct'] += 1
        else:
            display['empty'] += 1
    total = max(1, stats['frames'])
    report = {
        'session': os.path.basename(session_dir),
        'frames': stats['frames'],
        'direct_read_rate': {role: round(stats[f'{role}.direct'] / total, 4)
                             for role in ROLES},
        'direct_accuracy': {role: round(seat_reads[role] /
                                        max(1, stats[f'{role}.direct']), 4)
                            for role in ROLES},
        'direct_wrong': {role: seat_wrong[role] for role in ROLES},
        'session_seat_known_rate': {role: round(cached[f'{role}.known'] / total, 4)
                                    for role in ROLES},
        'session_seat_accuracy': {role: round(cached[f'{role}.correct'] /
                                              max(1, cached[f'{role}.known']), 4)
                                  for role in ROLES},
        'own_seat_known_rate': round(own_seat['known'] / total, 4),
        'own_seat_wrong': own_seat['wrong'],
        'self_display_rate': round(display['read'] / total, 4),
        'self_display_accuracy': round(display['correct'] / max(1, display['read']), 4),
        'self_display_counts': {key: count for key, count in display.items()
                                if not key in ('read', 'correct', 'empty')},
    }
    return report


# --------------------------------------------------------------------------
def test_frame_3480_seat_labels_and_self_display():
    image = read_png(FRAME_3480)
    labels = read_seat_labels(image)
    assert {role: (labels.get(role) or {}).get('seat') for role in ROLES} == EXPECTED_SEATS
    assert read_own_seat(image) == 1
    # 距离数字是可选字段：可读时给出 1..4，读不到必须是 None（不猜）。
    for role in ('TOP', 'LEFT', 'RIGHT'):
        distance = labels[role].get('distance')
        assert distance is None or distance in (1, 2, 3, 4)
    assert labels['SELF'].get('reason') == 'SEAT_LABEL'
    name = read_self_general(image)
    assert (name['display_name'], name['general_name'],
            name['variant_prefix']) == ('界魏延', '魏延', '界')
    assert name['general_id'] and name['general_id'].endswith('界魏延')


def test_split_display_name_variants():
    assert split_display_name('界魏延') == {'display_name': '界魏延',
                                         'general_name': '魏延',
                                         'variant_prefix': '界'}
    assert split_display_name('魏延') == {'display_name': '魏延',
                                        'general_name': '魏延',
                                        'variant_prefix': None}
    assert split_display_name('SP赵云') == {'display_name': 'SP赵云',
                                          'general_name': '赵云',
                                          'variant_prefix': 'SP'}


def test_reader_keeps_own_seat_when_the_footer_is_hidden():
    reader = SeatLabelReader()
    first = reader.read(read_png(FRAME_3480))
    assert (first['SELF'] or {}).get('seat') == 1
    # A frame where no seat footer is visible must not invent a new seat.
    blank = np.zeros((788, 431, 3), np.uint8)
    second = reader.read(blank)
    assert (second['SELF'] or {}).get('seat') == 1
    assert (second['SELF'] or {}).get('source') == 'SEAT_LABEL_CACHED'


def test_blank_frame_does_not_claim_seat_numbers():
    blank = np.zeros((788, 431, 3), np.uint8)
    labels = read_seat_labels(blank)
    assert all((labels.get(role) or {}).get('seat') is None for role in ROLES)
    assert read_own_seat(blank) is None


def main(argv=None):
    args = list(argv if argv is not None else sys.argv[1:])
    sessions = args or [DEFAULT_SESSION]
    print(json.dumps([evaluate(path) for path in sessions],
                     ensure_ascii=False, indent=1))


if __name__ == '__main__':
    main()
