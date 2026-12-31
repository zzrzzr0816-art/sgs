# -*- coding: utf-8 -*-
"""批量采集 LLM 对局（用于蒸馏）：四家 LLM，低推理，可并行。

用法：
    python -X utf8 自博弈/蒸馏采集.py --games 40 --parallel 4 --seed0 20270001
"""
from __future__ import annotations

import argparse
import json
import os
import subprocess
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / '输出报告' / '蒸馏' / '对局'
PY = sys.executable


def env_for(effort, lean):
    env = dict(os.environ)
    env.update({
        'SGS_AI_BASE_URL': 'https://api.deepseek.com',
        'SGS_AI_MODEL': 'deepseek-flash',
        'SGS_AI_REASONING_EFFORT': effort,
        'SGS_AI_REASONING_MAX_TOKENS': '1024',
        'SGS_AI_REASONING_TIMEOUT': '60',
        'SGS_AI_LEAN': '1' if lean else '0',
    })
    return env


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--games', type=int, default=40)
    ap.add_argument('--parallel', type=int, default=4)
    ap.add_argument('--seed0', type=int, default=20270001)
    ap.add_argument('--effort', default='low')
    ap.add_argument('--no-lean', action='store_true')
    args = ap.parse_args()
    OUT.mkdir(parents=True, exist_ok=True)
    env = env_for(args.effort, not args.no_lean)
    queue = list(range(args.games))
    running = []
    done = 0
    started = time.time()
    while queue or running:
        while queue and len(running) < args.parallel:
            index = queue.pop(0)
            seed = args.seed0 + index
            out = OUT / f'seed{seed}'
            if out.with_suffix('.json').exists():
                done += 1
                continue
            cmd = [PY, '-X', 'utf8', '-m', '决策引擎.match_demo',
                   '--seed', str(seed), '--max-calls', '1200',
                   '--ai-player', 'P1', '--ai-player', 'P2',
                   '--ai-player', 'P3', '--ai-player', 'P4',
                   '--output', str(out)]
            running.append((seed, subprocess.Popen(cmd, cwd=ROOT, env=env,
                                                   stdout=subprocess.DEVNULL,
                                                   stderr=subprocess.DEVNULL)))
        time.sleep(2)
        for item in list(running):
            seed, process = item
            if process.poll() is not None:
                running.remove(item)
                done += 1
                print(f'[{done}/{args.games}] seed={seed} exit={process.returncode} '
                      f'{time.time() - started:.0f}s', flush=True)
    print(json.dumps({'games': args.games, 'out': str(OUT),
                      'seconds': round(time.time() - started, 1)}, ensure_ascii=False))


if __name__ == '__main__':
    main()
