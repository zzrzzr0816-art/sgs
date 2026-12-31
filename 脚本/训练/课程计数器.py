# -*- coding: utf-8 -*-
"""自博弈课程计数器（置顶小窗口）：阶段、局数、胜率、门禁进度、模型状态。

双击 脚本/训练/课程计数器.cmd 启动；每 2 秒增量读取 输出报告/课程/阶段N。
"""
from __future__ import annotations

import json
import threading
import time
import tkinter as tk
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
COURSE = ROOT / '输出报告' / '课程'
STATE_FILE = COURSE / '课程状态.json'
MODEL_ROOT = ROOT / '模型'

STAGE_NAMES = {
    1: '白板·基础牌', 2: '白板·普通锦囊', 3: '白板·装备',
    4: '白板·全锦囊', 5: '标将·全牌堆',
}
STAGE_TARGETS = {1: 600, 2: 800, 3: 800, 4: 1000, 5: 1500}
GATE_MIN_GAMES = 300


def load_json(path):
    try:
        return json.loads(Path(path).read_text(encoding='utf-8'))
    except Exception:
        return None


class CourseCounter:
    def __init__(self):
        self.offsets = {}
        self.stats = {}
        self.lock = threading.Lock()
        self.gate = {}
        self.gate_mtime = {}
        self.model = {}
        self.model_mtime = {}
        self.stage = 1
        self.updated = time.time()

    def current_stage(self):
        state = load_json(STATE_FILE)
        if isinstance(state, dict) and state.get('stage'):
            return int(state['stage'])
        stages = [int(p.name[2:]) for p in COURSE.glob('阶段*') if p.is_dir() and p.name[2:].isdigit()]
        return max(stages) if stages else 1

    def stage_stats(self, stage):
        if stage not in self.stats:
            self.stats[stage] = {'games': 0, 'decided': 0, 'team0': 0, 'team1': 0,
                                 'errors': 0, 'stalled': 0, 'decisions': 0, 'recent': []}
        return self.stats[stage]

    def scan(self):
        stage = self.current_stage()
        with self.lock:
            self.stage = stage
            for stage_dir in sorted(COURSE.glob('阶段*')):
                suffix = stage_dir.name[2:]
                if not suffix.isdigit():
                    continue
                number = int(suffix)
                data = self.stage_stats(number)
                for path in stage_dir.glob('auto_*.jsonl'):
                    try:
                        size = path.stat().st_size
                    except OSError:
                        continue
                    key = str(path)
                    offset = self.offsets.get(key, 0)
                    if size <= offset:
                        continue
                    first_read = key not in self.offsets
                    with path.open('rb') as handle:
                        handle.seek(offset)
                        chunk = handle.read()
                    self.offsets[key] = offset + len(chunk)
                    now = time.time()
                    for line in chunk.decode('utf-8', errors='ignore').split('\n'):
                        line = line.strip()
                        if not line:
                            continue
                        try:
                            row = json.loads(line)
                        except Exception:
                            continue
                        data['games'] += 1
                        if not first_read:
                            data['recent'].append(now)
                        if row.get('error'):
                            data['errors'] += 1
                        if row.get('ended'):
                            winner = row.get('winner_team')
                            if winner in (0, 1):
                                data['decided'] += 1
                                data['team0' if winner == 0 else 'team1'] += 1
                            else:
                                data['stalled'] += 1
                        else:
                            data['stalled'] += 1
                        data['decisions'] += len(row.get('decisions') or [])
            for stage_data in self.stats.values():
                cutoff = time.time() - 60
                stage_data['recent'] = [t for t in stage_data['recent'] if t >= cutoff]
            self.load_gate(stage)
            self.load_model(stage)
            self.updated = time.time()

    def load_gate(self, stage):
        path = COURSE / f'门禁_阶段{stage}.json'
        try:
            mtime = path.stat().st_mtime
        except OSError:
            self.gate[stage] = None
            return
        if self.gate_mtime.get(stage) != mtime:
            self.gate[stage] = load_json(path)
            self.gate_mtime[stage] = mtime

    def load_model(self, stage):
        path = MODEL_ROOT / f'课程_阶段{stage}' / 'manifest.json'
        try:
            mtime = path.stat().st_mtime
        except OSError:
            self.model[stage] = None
            return
        if self.model_mtime.get(stage) != mtime:
            self.model[stage] = load_json(path)
            self.model_mtime[stage] = mtime

    def run(self):
        while True:
            try:
                self.scan()
            except Exception:
                pass
            time.sleep(2)


class App:
    def __init__(self, root):
        self.root = root
        self.counter = CourseCounter()
        root.title('自博弈课程')
        root.geometry('400x250+40+40')
        root.attributes('-topmost', True)
        root.configure(bg='#111827')

        self.stage = tk.Label(root, text='阶段 --', font=('Microsoft YaHei', 11, 'bold'),
                              fg='#93c5fd', bg='#111827')
        self.stage.pack(pady=(8, 0))
        self.big = tk.Label(root, text='--', font=('Consolas', 44, 'bold'),
                            fg='#fbbf24', bg='#111827')
        self.big.pack(pady=(0, 0))
        self.sub = tk.Label(root, text='正在扫描…', font=('Microsoft YaHei', 10),
                            fg='#d1d5db', bg='#111827')
        self.sub.pack()
        self.detail = tk.Label(root, text='', font=('Microsoft YaHei', 9),
                               fg='#9ca3af', bg='#111827', justify='left')
        self.detail.pack(pady=(4, 0))
        self.gate = tk.Label(root, text='', font=('Microsoft YaHei', 9),
                             fg='#cbd5e1', bg='#111827', justify='left')
        self.gate.pack()
        self.footer = tk.Label(root, text='', font=('Microsoft YaHei', 9),
                               fg='#6b7280', bg='#111827')
        self.footer.pack(side='bottom', pady=4)

        threading.Thread(target=self.counter.run, daemon=True).start()
        self.refresh()

    def refresh(self):
        counter = self.counter
        with counter.lock:
            stage = counter.stage
            data = counter.stats.get(stage, {})
            games = data.get('games', 0)
            decided = data.get('decided', 0)
            team0 = data.get('team0', 0)
            team1 = data.get('team1', 0)
            errors = data.get('errors', 0)
            stalled = data.get('stalled', 0)
            recent = len(data.get('recent', []))
            gate = counter.gate.get(stage)
            model = counter.model.get(stage)
            total = sum(item.get('games', 0) for item in counter.stats.values())
            updated = counter.updated

        self.stage.config(text='阶段 %d · %s' % (stage, STAGE_NAMES.get(stage, '')))
        self.big.config(text=str(games))
        self.sub.config(text='阶段对局 · 最近60秒 %d 局（约 %d/h）' % (recent, recent * 60))
        rate = (team0 / decided * 100) if decided else 0.0
        self.detail.config(
            text='已决出 %d（1/4 队 %d : %d 2/3 队，%0.1f%%）\n'
                 '僵局/未完成 %d | 错误 %d | 全部阶段累计 %d 局'
                 % (decided, team0, team1, rate, stalled, errors, total))

        target = STAGE_TARGETS.get(stage, 600)
        if gate and gate.get('passed'):
            gate_text = '门禁：✅ 已达标（%d 局）' % gate.get('games', games)
        elif gate:
            gate_text = '门禁：采集中 %d / %d 局' % (gate.get('games', games), GATE_MIN_GAMES)
            missing = list((gate.get('required_missing') or {}).keys())
            if missing:
                gate_text += '\n未达标牌：' + '、'.join(missing[:4])
        else:
            gate_text = '门禁：采集中 %d / %d 局' % (games, GATE_MIN_GAMES)
        if model:
            final = model.get('final_val') or {}
            gate_text += '\n模型：AUC %.4f（%d 样本，%s）' % (
                final.get('auc', 0), final.get('samples', 0),
                '继承上一阶段' if model.get('init') else '从零训练')
        else:
            gate_text += '\n模型：未训练'
        self.gate.config(text=gate_text)

        blocks = min(20, int(games / max(1, target) * 20))
        bar = '█' * blocks + '░' * (20 - blocks)
        self.footer.config(text='%s  %d/%d 局  更新 %s'
                           % (bar, games, target, time.strftime('%H:%M:%S', time.localtime(updated))))
        self.root.after(1000, self.refresh)


def main():
    root = tk.Tk()
    App(root)
    root.mainloop()


if __name__ == '__main__':
    main()
