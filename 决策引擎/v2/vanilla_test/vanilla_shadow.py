"""C1/C5 Shadow Mode 20 局对照实验。

同一批种子与座次各跑两遍：baseline（不接 Shadow）与 shadow（接 C1/C5），
逐步比对动作、使用牌、目标、事件指纹与最终状态，并汇总分支统计与耗时。
"""
from __future__ import annotations

import argparse
import json
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path
from time import perf_counter

from .shadow import ShadowTactics
from .vanilla_roster import VANILLA_TEMPLATES, build_model_root, empty_catalog

SEEDS = 10
TRACE_DIR = Path('临时文件/shadow_trace')


def _tasks(seeds: int, max_steps: int) -> list[dict]:
    root = str(build_model_root())
    tasks = []
    for seed in range(seeds):
        for seats in (('P1', 'P4'), ('P2', 'P3')):
            tasks.append({'lineup': list(VANILLA_TEMPLATES),
                          'v2Seats': list(seats), 'seed': 20261200 + seed,
                          'maxSteps': max_steps, 'modelRoot': root})
    return tasks


def _run(task: dict, shadow: bool) -> dict:
    from ..adapter.simulator_adapter import SimulatorAdapter
    from ..core.config import default_config
    from ..verification.matchups import play_evaluation_game

    config = default_config()
    observer = None
    tag = 'shadow' if shadow else 'base'
    if shadow:
        game_id = f"{tag}-{task['seed']}-{task['v2Seats'][0]}"
        TRACE_DIR.mkdir(parents=True, exist_ok=True)
        observer = ShadowTactics(
            seed=task['seed'], config=config, particle_count=8,
            trace_path=TRACE_DIR / f'{game_id}.jsonl', game_id=game_id)
    started = perf_counter()
    row = play_evaluation_game(
        SimulatorAdapter(), config, task['lineup'], task['v2Seats'],
        task['seed'], max_steps=task['maxSteps'], collect_behavior=False,
        model_root=task['modelRoot'], skill_catalog=empty_catalog(),
        shadow=observer, trace_actions=True)
    row['elapsedS'] = round(perf_counter() - started, 1)
    row.update({'variant': tag, 'seed': task['seed'],
                'v2Seats': list(task['v2Seats'])})
    return row


def _pair(task: dict) -> dict:
    base = _run(task, False)
    shadow = _run(task, True)
    same_actions = base.get('actions') == shadow.get('actions')
    first_diff = None
    if not same_actions:
        left = base.get('actions') or []
        right = shadow.get('actions') or []
        for index, (a, b) in enumerate(zip(left, right)):
            if a != b:
                first_diff = {'index': index, 'base': a, 'shadow': b}
                break
        if first_diff is None:
            first_diff = {'index': min(len(left), len(right)),
                          'baseLen': len(left), 'shadowLen': len(right)}
    return {
        'seed': task['seed'], 'v2Seats': list(task['v2Seats']),
        'sameActions': same_actions, 'firstDiff': first_diff,
        'baseDigest': base.get('eventDigest'),
        'shadowDigest': shadow.get('eventDigest'),
        'sameEvents': base.get('eventDigest') == shadow.get('eventDigest'),
        'baseFinal': base.get('finalState'),
        'shadowFinal': shadow.get('finalState'),
        'baseErrors': base.get('errors'), 'shadowErrors': shadow.get('errors'),
        'baseIllegal': base.get('illegalActions'),
        'shadowIllegal': shadow.get('illegalActions'),
        'shadowStats': shadow.get('shadow'),
        'baseLatency': _pct(base.get('latencies')),
        'shadowLatency': _pct(shadow.get('latencies')),
        'steps': base.get('steps'),
    }


def _pct(values) -> dict:
    if not values:
        return {'p50': None, 'p95': None, 'p99': None}
    ordered = sorted(values)
    def pick(q):
        return round(ordered[min(len(ordered) - 1, int(q * len(ordered)))], 1)
    return {'p50': pick(0.5), 'p95': pick(0.95), 'p99': pick(0.99)}


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument('--seeds', type=int, default=SEEDS)
    parser.add_argument('--workers', type=int, default=6)
    parser.add_argument('--max-steps', type=int, default=1500)
    parser.add_argument('--output', type=Path,
                        default=Path('临时文件/vanilla_shadow.json'))
    args = parser.parse_args()
    if TRACE_DIR.exists():
        for path in TRACE_DIR.glob('*.jsonl'):
            path.unlink()
    tasks = _tasks(args.seeds, args.max_steps)
    with ProcessPoolExecutor(max_workers=args.workers) as pool:
        pairs = list(pool.map(_pair, tasks))
    report = {'pairs': len(pairs), 'games': len(pairs) * 2,
              'allSame': all(item['sameActions'] and item['sameEvents']
                             for item in pairs),
              'actionMismatch': [item for item in pairs
                                 if not item['sameActions']],
              'eventMismatch': [item for item in pairs
                                if not item['sameEvents']],
              'errors': [item for item in pairs if item['shadowErrors']],
              'stats': _aggregate(pairs),
              'items': pairs}
    args.output.write_text(json.dumps(report, ensure_ascii=False, indent=1),
                           encoding='utf-8')
    print(json.dumps({'allSame': report['allSame'],
                      'pairs': report['pairs'],
                      'stats': report['stats']}, ensure_ascii=False))


def _aggregate(pairs: list[dict]) -> dict:
    sums = {'c1Opportunities': 0, 'c1Generated': 0, 'c5Opportunities': 0,
            'c5Generated': 0, 'c1Predictions': 0, 'c1Matches': 0,
            'c5Predictions': 0, 'c5Matches': 0, 'unresolved': 0,
            'rngViolations': 0, 'particleTotal': 0,
            'particleRuns': 0, 'weightOk': 0, 'weightTotal': 0,
            'branchTotal': 0, 'branchRuns': 0}
    timings: list[float] = []
    calibrations = []
    for item in pairs:
        stats = item.get('shadowStats') or {}
        for key in sums:
            if key in stats:
                sums[key] += stats[key] or 0
        for count in stats.get('particleCounts') or []:
            sums['particleTotal'] += count
            sums['particleRuns'] += 1
        for total in stats.get('weightSums') or []:
            sums['weightTotal'] += 1
            sums['weightOk'] += int(abs(total - 1.0) < 1e-3)
        for count in stats.get('branchCounts') or []:
            sums['branchTotal'] += count
            sums['branchRuns'] += 1
        timings.extend([stats.get('p50Ms') or 0] * 1)
        if stats.get('c1Calibration') is not None:
            calibrations.append(stats['c1Calibration'])
    base = [item['baseLatency'] for item in pairs]
    shadow = [item['shadowLatency'] for item in pairs]
    return {
        **sums,
        'c1Rate': round(sums['c1Generated'] / sums['c1Opportunities'], 4)
        if sums['c1Opportunities'] else None,
        'c5Rate': round(sums['c5Generated'] / sums['c5Opportunities'], 4)
        if sums['c5Opportunities'] else None,
        'c1Accuracy': round(sums['c1Matches'] / sums['c1Predictions'], 4)
        if sums['c1Predictions'] else None,
        'c5Accuracy': round(sums['c5Matches'] / sums['c5Predictions'], 4)
        if sums['c5Predictions'] else None,
        'avgParticles': round(sums['particleTotal'] / sums['particleRuns'], 2)
        if sums['particleRuns'] else None,
        'avgBranches': round(sums['branchTotal'] / sums['branchRuns'], 2)
        if sums['branchRuns'] else None,
        'weightSumOkRate': round(sums['weightOk'] / sums['weightTotal'], 4)
        if sums['weightTotal'] else None,
        'c1Calibration': round(sum(calibrations) / len(calibrations), 4)
        if calibrations else None,
        'baseLatency': base[0] if base else None,
        'shadowLatency': shadow[0] if shadow else None,
    }


if __name__ == '__main__':
    main()
