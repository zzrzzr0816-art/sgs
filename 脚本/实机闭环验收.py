"""实机 2v2 闭环验收指标 CLI。

用法：
    python -X utf8 脚本/实机闭环验收.py                # 最新会话
    python -X utf8 脚本/实机闭环验收.py --session 对局记录/实机识屏_xxx
    python -X utf8 脚本/实机闭环验收.py --min-bound-ratio 0.8
退出码 0 = 全部门槛通过。
"""
from __future__ import annotations

import argparse
import json
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from sgs_core.state.live_acceptance import (COMBAT_STAGES, DEFAULT_THRESHOLDS,
                                            evaluate_session,
                                            evaluate_window)

SESSIONS = ROOT / '对局记录'


def _latest_session():
    dirs = [path for path in SESSIONS.iterdir()
            if path.is_dir() and (path / 'latest.json').exists()]
    if not dirs:
        raise SystemExit('没有可用的实机会话（缺少 latest.json）')
    return max(dirs, key=lambda path: path.stat().st_mtime)


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--session', default=None)
    parser.add_argument('--min-bound-ratio', type=float,
                        default=DEFAULT_THRESHOLDS['min_bound_ratio'])
    parser.add_argument('--min-turn-ratio', type=float,
                        default=DEFAULT_THRESHOLDS['min_turn_ratio'])
    parser.add_argument('--max-skipped', type=int,
                        default=DEFAULT_THRESHOLDS['max_skipped'])
    parser.add_argument('--max-reconcile', type=int,
                        default=DEFAULT_THRESHOLDS['max_reconcile'])
    parser.add_argument('--window', type=int, default=0,
                        help='0=整会话战斗帧（多局连续）；>0=最近 N 帧')
    parser.add_argument('--wait-ready', type=float, default=0.0,
                        help='最多等待多少秒让世界进入 READY/PARTIAL 再采样')
    parser.add_argument('--wait-turns', type=int, default=4,
                        help='采样前至少等到多少个已开始回合（稳定对局窗口）')
    parser.add_argument('--json', action='store_true')
    args = parser.parse_args()
    session = Path(args.session) if args.session else _latest_session()
    thresholds = {'min_bound_ratio': args.min_bound_ratio,
                  'min_turn_ratio': args.min_turn_ratio,
                  'max_skipped': args.max_skipped,
                  'max_reconcile': args.max_reconcile}
    if args.wait_ready > 0:
        deadline = time.time() + args.wait_ready
        while time.time() < deadline:
            latest_now = json.loads(
                (Path(session) / 'latest.json').read_text(encoding='utf-8'))
            status = str((latest_now.get('world_session') or {}).get('status')
                         or '')
            binding_now = latest_now.get('binding_audit') or {}
            turns_now = binding_now.get('turns') or {}
            effective_turns = sum(
                1 for row in turns_now.values()
                if row.get('complete') or row.get('engine_phases')
                or row.get('engine_previous'))
            stage = str(latest_now.get('stage') or '')
            if (status in ('READY', 'PARTIAL')
                    and stage in COMBAT_STAGES
                    and effective_turns >= int(args.wait_turns or 1)):
                break
            time.sleep(2.0)
    observations_path = Path(session) / 'observations.jsonl'
    rows = []
    if observations_path.exists():
        for line in observations_path.read_text(encoding='utf-8').splitlines()[-4000:]:
            line = line.strip()
            if not line:
                continue
            try:
                rows.append(json.loads(line))
            except json.JSONDecodeError:
                continue
    if rows:
        report = evaluate_window(rows, window=args.window,
                                 thresholds=thresholds)
    else:
        report = evaluate_session(session, thresholds=thresholds)
    report['session'] = str(session)
    if args.json:
        print(json.dumps(report, ensure_ascii=False, indent=1))
    else:
        print(f'会话: {session.name}')
        metrics = report['metrics']
        print(f"  世界绑定率: 累计 {metrics['bound_ratio']:.1%}"
              f"（稳态窗口 {metrics.get('window_ready_ratio', 0):.1%} READY，"
              f"{metrics.get('window_frames', 0)} 帧），"
              f"状态 {metrics['world_status']}")
        print(f"  回合完整性: {metrics['turns_complete']}/"
              f"{metrics['turns_total']} "
              f"({metrics['turn_complete_ratio']:.1%})，"
              f"阶段覆盖 {metrics['phase_coverage']:.1%}")
        print(f"  跳阶段证据: {metrics['skipped_phases']}，"
              f"对账待办: {metrics['reconcile_pending']}")
        print(f"  指向线目标提示: {metrics['target_hints']}，"
              f"影子进程: {'有' if metrics['shadow_seen'] else '无'}")
        print('  观测事实:', metrics['observations'])
        failed = [name for name, ok in report['gates'].items() if not ok]
        print('  门槛:', {name: ('PASS' if ok else 'FAIL')
                          for name, ok in report['gates'].items()})
        print('结果:', 'PASS' if report['passed'] else
              'FAIL（' + '、'.join(failed) + '）')
    return 0 if report['passed'] else 1


if __name__ == '__main__':
    sys.exit(main())
