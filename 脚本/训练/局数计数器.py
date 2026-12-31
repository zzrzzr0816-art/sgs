# -*- coding: utf-8 -*-
"""自博弈局数实时计数器（置顶小窗口，像计时器一样）。

双击 脚本/训练/局数计数器.cmd 启动；每 2 秒增量读取 auto_*.jsonl。
"""
from __future__ import annotations

import json
import threading
import time
import tkinter as tk
from pathlib import Path

ROOT = Path(r"D:\sgs")
DATA_DIR = ROOT / '输出报告' / '自博弈'


class Counter:
    def __init__(self):
        self.games = 0
        self.decided = 0
        self.stalled = 0
        self.errors = 0
        self.team0 = 0
        self.team1 = 0
        self.recent = []
        self.offsets = {}
        self.started = time.time()
        self.lock = threading.Lock()

    def scan_once(self):
        now = time.time()
        for path in DATA_DIR.rglob('auto_*.jsonl'):
            try:
                size = path.stat().st_size
            except OSError:
                continue
            key = str(path.relative_to(DATA_DIR))
            offset = self.offsets.get(key, 0)
            if size <= offset:
                continue
            with path.open('rb') as handle:
                handle.seek(offset)
                chunk = handle.read()
            self.offsets[key] = offset + len(chunk)
            for line in chunk.decode('utf-8', errors='ignore').split('\n'):
                line = line.strip()
                if not line:
                    continue
                try:
                    row = json.loads(line)
                except Exception:
                    continue
                self.games += 1
                self.recent.append(now)
                winner = row.get('winner_team')
                if winner is None:
                    self.stalled += 1
                else:
                    self.decided += 1
                    if winner == 0:
                        self.team0 += 1
                    else:
                        self.team1 += 1
                if row.get('error'):
                    self.errors += 1
        self.recent = [t for t in self.recent if now - t <= 60]

    def run(self):
        while True:
            try:
                self.scan_once()
            except Exception:
                pass
            time.sleep(2)


class App:
    def __init__(self, root):
        self.root = root
        self.counter = Counter()
        root.title('自博弈局数')
        root.geometry('320x190+40+40')
        root.attributes('-topmost', True)
        root.configure(bg='#111827')
        self.big = tk.Label(root, text='--', font=('Consolas', 46, 'bold'),
                            fg='#fbbf24', bg='#111827')
        self.big.pack(pady=(8, 0))
        self.sub = tk.Label(root, text='正在扫描历史数据…', font=('Microsoft YaHei', 10),
                            fg='#d1d5db', bg='#111827')
        self.sub.pack()
        self.detail = tk.Label(root, text='', font=('Microsoft YaHei', 9),
                               fg='#9ca3af', bg='#111827', justify='left')
        self.detail.pack(pady=(4, 0))
        self.footer = tk.Label(root, text='', font=('Microsoft YaHei', 9),
                               fg='#6b7280', bg='#111827')
        self.footer.pack(side='bottom', pady=4)
        thread = threading.Thread(target=self.counter.run, daemon=True)
        thread.start()
        self.refresh()

    def refresh(self):
        c = self.counter
        self.big.config(text=str(c.games))
        recent = len(c.recent)
        elapsed = max(1, int(time.time() - c.started))
        hours, rem = divmod(elapsed, 3600)
        minutes, seconds = divmod(rem, 60)
        self.sub.config(text=f'累计对局 · 最近60秒 {recent} 局（约 {recent*60} 局/小时）')
        self.detail.config(
            text=f'已决出 {c.decided}  |  1/4 队 {c.team0} : {c.team1} 2/3 队\n'
                 f'僵局 {c.stalled}  |  错误 {c.errors}')
        self.footer.config(text=f'本次打开已运行 {hours:02d}:{minutes:02d}:{seconds:02d}')
        self.root.after(1000, self.refresh)


def main():
    root = tk.Tk()
    App(root)
    root.mainloop()


if __name__ == '__main__':
    main()
