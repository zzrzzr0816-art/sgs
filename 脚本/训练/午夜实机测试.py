# -*- coding: utf-8 -*-
"""午夜实机效果测试：从 2V2 好友房开始，自动打 ~13 分钟并记录。

用法（游戏需先手动切到 2V2 好友房、人已就位）：
    python -X utf8 脚本/训练/午夜实机测试.py --minutes 13

输出：输出报告/午夜实机测试_<时间戳>/ 下的 latest.json、summary.json、midnight.log
"""
from __future__ import annotations

import argparse
import json
import os
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
os.environ.setdefault('SGS_ALGORITHM', '1')

from sgs_core.app.live_capture import list_windows, WindowCaptureSession  # noqa: E402
from sgs_core.app.live_runner import LiveRunner  # noqa: E402


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--minutes', type=float, default=13.0)
    args = ap.parse_args()
    stamp = time.strftime('%Y%m%d_%H%M%S')
    out = ROOT / '输出报告' / f'午夜实机测试_{stamp}'
    out.mkdir(parents=True, exist_ok=True)
    log_path = out / 'midnight.log'
    log_file = log_path.open('w', encoding='utf-8')

    def log(message):
        text = f'[{time.strftime("%H:%M:%S")}] {message}'
        print(text, flush=True)
        log_file.write(text + '\n')
        log_file.flush()

    windows = [w for w in list_windows()
               if w.title == '三国杀' and tuple(w.client_size) == (431, 788)]
    if not windows:
        log('没有找到 431x788 的三国杀窗口，请先打开游戏窗口')
        log_file.close()
        return 1
    window = windows[0]
    log(f'绑定窗口 hwnd={window.hwnd}；请确认游戏已停在 2V2 好友房且人已就位')
    session = WindowCaptureSession.lock(window.hwnd)
    runner = LiveRunner(session.window, out, interval=0.001, max_clicks=2000,
                        ui_fallback=True, frame_policy='off')
    runner.fast_clicks = True
    runner.structured_step_timeout = 0.7
    runner.auto = True
    runner.start()
    started = time.monotonic()
    last = None
    summary = {'sessions': [], 'transitions': 0, 'clicks': 0,
               'stages': {}, 'plans': {}}
    try:
        while time.monotonic() - started < args.minutes * 60:
            time.sleep(4)
            try:
                latest = json.loads((out / 'latest.json').read_text(encoding='utf-8'))
            except Exception:
                continue
            stage = str(latest.get('stage'))
            plan = latest.get('plan') or {}
            kind = str(plan.get('kind'))
            reason = str(plan.get('reason_zh') or '')[:40]
            world = (latest.get('world_session') or {}).get('status')
            source = latest.get('plan_source')
            summary['stages'][stage] = summary['stages'].get(stage, 0) + 1
            summary['plans'][kind] = summary['plans'].get(kind, 0) + 1
            key = (stage, kind, reason, world, source)
            if key != last:
                last = key
                summary['transitions'] += 1
                log(f'阶段={stage} | 计划={kind} {reason} | 世界={world} | 源={source} | clicks={runner.clicks}')
    finally:
        runner.stop()
        summary['clicks'] = runner.clicks
        try:
            runner_state = json.loads((out / 'latest-runner.json').read_text(encoding='utf-8'))
        except Exception:
            runner_state = {}
        summary['runner'] = runner_state
        (out / 'summary.json').write_text(
            json.dumps(summary, ensure_ascii=False, indent=2), encoding='utf-8')
        log(f'结束：clicks={runner.clicks} fps={runner_state.get("fps")} 目录={out}')
        log_file.close()
    return 0


if __name__ == '__main__':
    sys.exit(main())
