"""A 组：素将对局运行器（V2 对 V2 / V2 对旧算法）。

隔离边界：
- 角色来自 `vanilla_roster.build_model_root()` 的独立目录，不读写 `武将建模/`；
- 决策引擎显式注入空技能目录 `empty_catalog()`，不回退默认目录；
- 不改 V2 评分权重、不改旧算法、不改 World Model 规则。
"""
from __future__ import annotations

import argparse
import json
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path
from time import perf_counter

from .vanilla_roster import (DEFAULT_ROOT, VANILLA_TEMPLATES, build_model_root,
                             empty_catalog, verify_isolation)

STAGE1_SEEDS = 10
STAGE2_SEEDS = 50


def _tasks(seeds: int, max_steps: int, both_v2: bool) -> list[dict]:
    root = str(build_model_root())
    tasks = []
    for seed in range(seeds):
        for seats in (('P1', 'P4'), ('P2', 'P3')):
            tasks.append({'lineup': list(VANILLA_TEMPLATES),
                          'v2Seats': list(seats), 'seed': 20261200 + seed,
                          'maxSteps': max_steps, 'modelRoot': root,
                          'bothV2': both_v2})
    return tasks


def _run_one(task: dict) -> dict:
    from ..adapter.simulator_adapter import SimulatorAdapter
    from ..core.config import default_config
    from ..verification.matchups import play_evaluation_game

    started = perf_counter()
    row = play_evaluation_game(
        SimulatorAdapter(), default_config(), task['lineup'],
        task['v2Seats'], task['seed'], max_steps=task['maxSteps'],
        collect_behavior=True, model_root=task['modelRoot'],
        skill_catalog=empty_catalog(), both_v2=task['bothV2'])
    row['elapsedS'] = round(perf_counter() - started, 1)
    row['stage'] = 'V2v2' if task['bothV2'] else 'V2vOLD'
    return row


def run(seeds: int, workers: int, max_steps: int, both_v2: bool) -> dict:
    tasks = _tasks(seeds, max_steps, both_v2)
    with ProcessPoolExecutor(max_workers=workers) as pool:
        rows = list(pool.map(_run_one, tasks))
    return {'mode': 'V2v2' if both_v2 else 'V2vOLD',
            'seeds': seeds, 'games': rows,
            'modelRoot': str(DEFAULT_ROOT)}


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument('--stage', type=int, default=1, choices=(1, 2))
    parser.add_argument('--seeds', type=int, default=None)
    parser.add_argument('--workers', type=int, default=6)
    parser.add_argument('--max-steps', type=int, default=1500)
    parser.add_argument('--output', type=Path, default=None)
    args = parser.parse_args()
    both_v2 = args.stage == 1
    seeds = args.seeds or (STAGE1_SEEDS if both_v2 else STAGE2_SEEDS)
    report = run(seeds, args.workers, args.max_steps, both_v2)
    report['isolation'] = {'modelRoot': str(build_model_root()),
                           'catalog': 'empty',
                           'templates': list(VANILLA_TEMPLATES)}
    output = args.output or Path('临时文件') / f'vanilla_stage{args.stage}.json'
    output.write_text(json.dumps(report, ensure_ascii=False), encoding='utf-8')
    print(json.dumps({'mode': report['mode'], 'games': len(report['games']),
                      'output': str(output)}, ensure_ascii=False))


if __name__ == '__main__':
    main()
