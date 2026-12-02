"""采集“指向线”样本：高帧率连续截取三国杀窗口，跑颜色无关指向线检测。

用途：
* 为指向线识别标定/回归提供真实帧样本（含绿色叠加图）；
* 实时观察指向线出现频率与端点座位，验证“谁指向谁”。
用法：
    python -X utf8 脚本/采集指向线样本.py --seconds 8 --fps 15
窗口需保持打开（431x788 客户区）；未找到窗口时直接退出。
"""
from __future__ import annotations

import argparse
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import cv2

from sgs_core.app.live_capture import WindowCaptureSession, list_windows
from 屏幕桥接.target_line import read_target_signals
from sgs_core.vision.target_line_temporal import TemporalTargetLineDetector

PORTRAIT_CENTERS = {
    'TOP': (218, 180), 'LEFT': (70, 380), 'RIGHT': (360, 380),
    'SELF': (360, 670),
}


def _seat_of(point):
    best, distance = None, 1e9
    for seat, (x, y) in PORTRAIT_CENTERS.items():
        d = ((point[0] - x) ** 2 + (point[1] - y) ** 2) ** 0.5
        if d < distance:
            best, distance = seat, d
    return best, round(distance, 1)


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--seconds', type=float, default=8.0)
    parser.add_argument('--fps', type=float, default=15.0)
    parser.add_argument('--title', default='三国杀')
    parser.add_argument('--out', default='输出报告/指向线样本')
    parser.add_argument('--detector', choices=('temporal', 'static'),
                        default='temporal',
                        help='temporal=背景差分（默认，抗 UI 直边）；static=单帧')
    args = parser.parse_args()

    windows = [w for w in list_windows() if w.title == args.title]
    if not windows:
        print(f'未找到窗口「{args.title}」，请先打开游戏')
        return 1
    session = WindowCaptureSession.lock(windows[0].hwnd)
    out = ROOT / args.out
    out.mkdir(parents=True, exist_ok=True)
    detector = (TemporalTargetLineDetector(warmup=4)
                if args.detector == 'temporal' else None)
    interval = 1.0 / max(1.0, args.fps)
    deadline = time.perf_counter() + args.seconds
    frames = hits = 0
    while time.perf_counter() < deadline:
        started = time.perf_counter()
        frame = session.capture()
        image = frame.image
        if detector is not None:
            lines = detector.detect(image)
            signals = {'lines': lines, 'rings': []}
        else:
            signals = read_target_signals(image)
        frames += 1
        if signals['lines']:
            hits += 1
            overlay = image.copy()
            for line in signals['lines']:
                if line.get('kind') != 'LINE':
                    continue
                cv2.line(overlay, tuple(line['from']), tuple(line['to']),
                         (0, 255, 0), 2)
                start_seat = _seat_of(line['from'])
                end_seat = _seat_of(line['to'])
                label = f"{start_seat[0]}->{end_seat[0]} {line.get('confidence')}"
                cv2.putText(overlay, label, tuple(line['from']),
                            cv2.FONT_HERSHEY_SIMPLEX, 0.35, (0, 255, 0), 1)
            target = out / f'frame_{frames:04d}.png'
            ok, encoded = cv2.imencode('.png', overlay)
            if ok:
                encoded.tofile(str(target))
            print(f"[{frames}] 指向线 {len(signals['lines'])} 条 "
                  f"{(signals['lines'][0]['from'], signals['lines'][0]['to'])}")
        sleep = interval - (time.perf_counter() - started)
        if sleep > 0:
            time.sleep(sleep)
    print(f'完成：帧 {frames}，含指向线帧 {hits}，样本目录 {out}')
    return 0


if __name__ == '__main__':
    sys.exit(main())
