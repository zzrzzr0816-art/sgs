# -*- coding: utf-8 -*-
"""分阶段课程运行器：按阶段采集 → 门禁 → 训练 → 进入下一阶段。

用法：
    python -X utf8 自博弈/课程运行.py --stage 1 --workers 2 --auto-next
    python -X utf8 自博弈/课程运行.py --stage 1 --max-batches 2      # 只跑两批看看

停止：在 输出报告/课程 下新建 停止课程.flag，或 Ctrl+C。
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
sys.path.insert(0, str(ROOT))

from 自博弈.课程 import STAGES  # noqa: E402
from 自博弈.课程门禁 import evaluate, write_report  # noqa: E402

PY = sys.executable
COURSE = ROOT / '输出报告' / '课程'
STOP_FLAG = COURSE / '停止课程.flag'
STATUS = COURSE / '课程状态.json'
BELOW_NORMAL = getattr(subprocess, 'BELOW_NORMAL_PRIORITY_CLASS', 0)
NO_WINDOW = getattr(subprocess, 'CREATE_NO_WINDOW', 0)


def log(message):
    line = f'[{time.strftime("%H:%M:%S")}] {message}'
    print(line, flush=True)
    COURSE.mkdir(parents=True, exist_ok=True)
    with (COURSE / '课程运行.log').open('a', encoding='utf-8') as handle:
        handle.write(line + '\n')


def spawn_workers(stage, workers, games, seed0, data_dir, max_steps, explore, low_priority):
    processes = []
    for index in range(workers):
        seed = seed0 + index * 100000
        out = data_dir / f'auto_{time.strftime("%Y%m%d_%H%M%S")}_阶段{stage}_{index}_{seed}.jsonl'
        cmd = [PY, '-X', 'utf8', str(ROOT / '自博弈' / 'GameWorld训练.py'),
               '--stage', str(stage), '--games', str(games), '--seed0', str(seed),
               '--max-steps', str(max_steps), '--explore', str(explore),
               '--decisions', '--out', str(out)]
        flags = 0
        if low_priority:
            flags |= BELOW_NORMAL
        if os.name == 'nt':
            flags |= NO_WINDOW
        processes.append(subprocess.Popen(cmd, cwd=ROOT, creationflags=flags))
    return processes


def train_stage(stage):
    data_dir = COURSE / f'阶段{stage}'
    out_dir = ROOT / '模型' / f'课程_阶段{stage}'
    report = COURSE / f'价值网络_阶段{stage}.md'
    previous = ROOT / '模型' / f'课程_阶段{stage - 1}'
    cmd = [PY, '-X', 'utf8', str(ROOT / '自博弈' / '训练价值网络.py'),
           '--data-dir', str(data_dir), '--out-dir', str(out_dir),
           '--report', str(report), '--epochs', '10', '--min-samples', '2000']
    if previous.exists():
        cmd += ['--init', str(previous)]
        log(f'阶段{stage} 训练：热启动自 {previous}')
    else:
        log(f'阶段{stage} 训练：从零开始')
    result = subprocess.run(cmd, cwd=ROOT)
    return result.returncode == 0


def write_status(payload):
    COURSE.mkdir(parents=True, exist_ok=True)
    STATUS.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding='utf-8')


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--stage', type=int, default=1)
    ap.add_argument('--workers', type=int, default=2)
    ap.add_argument('--games', type=int, default=30)
    ap.add_argument('--max-steps', type=int, default=2000)
    ap.add_argument('--explore', type=float, default=0.15)
    ap.add_argument('--max-batches', type=int, default=60)
    ap.add_argument('--min-games', type=int, default=300)
    ap.add_argument('--no-train', action='store_true')
    ap.add_argument('--auto-next', action='store_true')
    ap.add_argument('--no-low-priority', action='store_true')
    args = ap.parse_args()

    COURSE.mkdir(parents=True, exist_ok=True)
    STOP_FLAG.unlink(missing_ok=True)
    low_priority = not args.no_low_priority
    log(f'课程启动：阶段 {args.stage}，workers={args.workers}，低优先级={low_priority}')

    for stage in range(args.stage, 6):
        config = STAGES[stage]
        data_dir = COURSE / f'阶段{stage}'
        data_dir.mkdir(parents=True, exist_ok=True)
        stage_explore = float(config.get('explore', args.explore))
        stage_steps = int(config.get('max_steps', args.max_steps))
        log(f'阶段{stage}「{config["name"]}」：牌堆 {config["deck"] and (len(config["deck"]) if isinstance(config["deck"], dict) else len(config["deck"])) or 160} 种，'
            f'explore={stage_explore}，max_steps={stage_steps}')

        passed = False
        for batch in range(1, args.max_batches + 1):
            if STOP_FLAG.exists():
                log('检测到 停止课程.flag，退出。')
                return 0
            seed0 = int(time.time()) + stage * 10 ** 7
            started = time.time()
            processes = spawn_workers(stage, args.workers, args.games, seed0, data_dir,
                                      stage_steps, stage_explore, low_priority)
            log(f'阶段{stage} 批次{batch}：启动 {len(processes)} 个 worker')
            for process in processes:
                process.wait()
            result = evaluate(stage, data_dir, args.min_games)
            write_report(result)
            write_status({'stage': stage, 'batch': batch, 'games': result['games'],
                          'passed': result['passed'], 'updated': time.strftime('%Y-%m-%d %H:%M:%S')})
            log(f'阶段{stage} 批次{batch} 完成：{result["games"]} 局，'
                f'完成率 {result["ended"] / max(1, result["games"]):.2%}，'
                f'门禁 {"通过" if result["passed"] else "未通过"}，'
                f'耗时 {time.time() - started:.0f}s')
            if result['passed']:
                passed = True
                break
            if result['required_missing']:
                log(f'  未达标的牌：{result["required_missing"]}')

        if not passed:
            log(f'阶段{stage} 未达标，停在当前阶段（先修老师/估值或继续采集）。')
            return 1

        if not args.no_train:
            ok = train_stage(stage)
            log(f'阶段{stage} 价值网络训练 {"完成" if ok else "失败"}')
            if not ok:
                return 1
        if not args.auto_next:
            log(f'阶段{stage} 已通过，未开启 --auto-next，停止。')
            return 0
        log(f'阶段{stage} 通过，进入阶段{stage + 1}。')
    return 0


if __name__ == '__main__':
    sys.exit(main())
