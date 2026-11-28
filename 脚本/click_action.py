"""固定点击程序 CLI：算法动作 → 固定顺序点击（手牌 → 目标 → 确定）。

用法（离线，只打印点击步骤）：
    python -X utf8 脚本/click_action.py --session 对局记录/实机识屏_20261128_191126 \
        --action '{"kind":"USE_CARD","card":{"name":"杀","suit":"club","rank":10},"targets":[2]}'

用法（实机执行，需要先锁定三国杀窗口）：
    python -X utf8 脚本/click_action.py --execute --window-title 三国杀 \
        --action '{...}'

--frame <json> 可直接指定一帧识别结果（latest.json/observations 行）。
"""
from __future__ import annotations

import argparse
import json
import sys
import tempfile
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from 屏幕桥接.action_clicker import (ActionClickRefused, execute_action_click,
                                    plan_action_click)


def load_frame(session: Path | None, frame_path: Path | None) -> dict:
    if frame_path is not None:
        text = Path(frame_path).read_text(encoding='utf-8')
        try:
            return json.loads(text)
        except json.JSONDecodeError:
            return json.loads(text.splitlines()[-1])
    if session is None:
        raise SystemExit('需要 --session 或 --frame')
    session = Path(session)
    latest = session / 'latest.json'
    if latest.exists():
        return json.loads(latest.read_text(encoding='utf-8'))
    obs = session / 'observations.jsonl'
    if not obs.exists():
        raise SystemExit(f'{session} 下没有 latest.json / observations.jsonl')
    last = None
    with obs.open(encoding='utf-8') as stream:
        for line in stream:
            if line.strip():
                last = line
    return json.loads(last) if last else {}


def open_window(title: str):
    from 屏幕桥接.live_capture import (LockedWindow, WindowCaptureSession,
                                       list_windows, resize_client)
    rows = list_windows()
    matches = [row for row in rows if title in row.get('title', '')]
    if not matches:
        raise SystemExit(f'没有找到标题包含 {title!r} 的窗口；当前窗口：'
                         + ', '.join(row.get('title', '') for row in rows))
    entry = matches[0]
    window = WindowCaptureSession.lock(entry['hwnd'])
    session = WindowCaptureSession(window)
    try:
        resize_client(window.hwnd, 431, 788)
    except Exception as error:  # 尺寸已正确时忽略
        print(f'[warn] resize: {error}', file=sys.stderr)
    return window, session


def main(argv=None):
    parser = argparse.ArgumentParser(description='固定点击程序：动作 → 手牌/目标/确定')
    parser.add_argument('--session', type=Path)
    parser.add_argument('--frame', type=Path)
    parser.add_argument('--action',
                        help='JSON 动作，如 {"kind":"USE_CARD","card":{"name":"杀","suit":"club","rank":10},"targets":[2]}')
    parser.add_argument('--action-file', type=Path, help='动作 JSON 文件（避免命令行引号问题）')
    parser.add_argument('--execute', action='store_true', help='真实点击（需锁定窗口）')
    parser.add_argument('--window-title', default='三国杀')
    parser.add_argument('--timeout', type=float, default=2.5, help='每步验证超时秒')
    args = parser.parse_args(argv)
    if args.action_file is not None:
        action = json.loads(Path(args.action_file).read_text(encoding='utf-8-sig'))
    elif args.action:
        action = json.loads(args.action)
    else:
        parser.error('需要 --action 或 --action-file')

    if not args.execute:
        frame = load_frame(args.session, args.frame)
        try:
            steps = plan_action_click(frame, action)
        except ActionClickRefused as refused:
            print(json.dumps(refused.to_dict(), ensure_ascii=False, indent=1))
            return 2
        print(json.dumps({'ok': True, 'dry_run': True, 'action': action,
                          'frame': frame.get('number') or frame.get('frame'),
                          'stage': frame.get('stage'),
                          'steps': [step.to_dict() for step in steps]},
                         ensure_ascii=False, indent=1))
        return 0

    window, capture = open_window(args.window_title)
    from 屏幕桥接.worker import ScreenWorker
    work = Path(tempfile.mkdtemp(prefix='click_action_'))
    worker = ScreenWorker(work, input_driven=False)
    frame_file = work / 'frame.png'

    def capture_frame() -> dict:
        image, _ = capture.capture()
        import cv2
        import numpy as np
        cv2.imencode('.png', image)[1].tofile(str(frame_file))
        worker.analyze(str(frame_file), window_id=str(window.hwnd))
        return worker.last_frame or {}

    try:
        step_plan = plan_action_click(capture_frame(), action)
    except ActionClickRefused as refused:
        print(json.dumps(refused.to_dict(), ensure_ascii=False, indent=1))
        return 2
    print('[plan] ' + json.dumps([step.to_dict() for step in step_plan],
                                 ensure_ascii=False))
    try:
        result = execute_action_click(window, action, frame_provider=capture_frame,
                                      step_timeout=args.timeout)
    except ActionClickRefused as refused:
        print(json.dumps(refused.to_dict(), ensure_ascii=False, indent=1))
        return 3
    print(json.dumps(result, ensure_ascii=False, indent=1))
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
