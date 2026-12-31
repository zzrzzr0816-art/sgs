# -*- coding: utf-8 -*-
"""自博弈训练实时计数：增量读取 auto_*.jsonl，每 5 秒刷新一次。

用法：python -X utf8 脚本/训练/实时计数.py
或双击 脚本/训练/实时计数.cmd
"""
from __future__ import annotations

import json
import time
from pathlib import Path

ROOT = Path(r"D:\sgs")
DATA_DIR = ROOT / '输出报告' / '自博弈'
STATE_FILE = ROOT / '输出报告' / '自博弈' / '实时计数.txt'


def main():
    offsets = {}
    totals = {'games': 0, 'decided': 0, 'stalled': 0, 'errors': 0,
              'recent': 0, 'recent_at': time.time(),
              'team0': 0, 'team1': 0}
    print('正在扫描历史数据……', flush=True)
    started = time.time()
    baseline_games = None
    recent_times = []
    while True:
        now = time.time()
        new_games = 0
        for path in DATA_DIR.rglob('auto_*.jsonl'):
            try:
                size = path.stat().st_size
            except OSError:
                continue
            key = str(path.relative_to(DATA_DIR))
            offset = offsets.get(key, 0)
            if size <= offset:
                continue
            with path.open('rb') as handle:
                handle.seek(offset)
                chunk = handle.read()
            offsets[key] = offset + len(chunk)
            for line in chunk.decode('utf-8', errors='ignore').split('\n'):
                line = line.strip()
                if not line:
                    continue
                try:
                    row = json.loads(line)
                except Exception:
                    continue
                totals['games'] += 1
                new_games += 1
                recent_times.append(now)
                winner = row.get('winner_team')
                if winner is None:
                    totals['stalled'] += 1
                else:
                    totals['decided'] += 1
                    if winner == 0:
                        totals['team0'] += 1
                    else:
                        totals['team1'] += 1
                if row.get('error'):
                    totals['errors'] += 1
        if baseline_games is None:
            baseline_games = totals['games']
        recent_times = [t for t in recent_times if now - t <= 60]
        elapsed = max(1.0, now - started)
        rate = len(recent_times) * 60
        lines = [
            '=' * 56,
            f' 自博弈实时计数  {time.strftime("%Y-%m-%d %H:%M:%S")}',
            '=' * 56,
            f' 累计对局      : {totals["games"]}',
            f' 已决出        : {totals["decided"]}  '
            f'（1/4 队 {totals["team0"]} : {totals["team1"]} 2/3 队）',
            f' 僵局 / 错误   : {totals["stalled"]} / {totals["errors"]}',
            f' 最近60秒      : {len(recent_times)} 局（约 {rate:.0f} 局/小时）',
            f' 本次运行已跑  : {elapsed / 60:.1f} 分钟',
            f' 数据目录      : {DATA_DIR}',
            '=' * 56,
        ]
        text = '\n'.join(lines)
        print(text, flush=True)
        try:
            STATE_FILE.write_text(text, encoding='utf-8')
        except Exception:
            pass
        time.sleep(5)


if __name__ == '__main__':
    main()
