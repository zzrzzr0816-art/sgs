"""离线动作回放（无实机）：录屏帧 → 识别/决策 → dry-run 执行，统计动作覆盖率与失败原因。

用法: python -X utf8 脚本\\replay_actions.py [--frames 300]
"""
from __future__ import annotations

import argparse
import collections
import sys
import time
from pathlib import Path

ROOT = Path(r"D:\sgs")
sys.path.insert(0, str(ROOT))

from sgs_core.app.worker import ScreenWorker
from sgs_core.decision.action_clicker import ActionClickRefused, execute_action_click

COMBAT_STAGES = {'PLAY', 'DISCARD_SELECTION', 'PROMPT_PANEL', 'SKILL_PROMPT',
                 'SELECT_TARGET', 'SELECT_CARD', 'CARD_PICK'}


def fake_clicker(x, y, dry_run=True, **kwargs):
    return {'client_x': int(x), 'client_y': int(y), 'dry_run': True}


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--frames', type=int, default=300)
    parser.add_argument('--fixture-dir', default=None,
                        help='固定回放帧目录（优先级高于最新会话抽样）')
    args = parser.parse_args()
    if args.fixture_dir:
        fixture = Path(args.fixture_dir)
        if not fixture.is_absolute():
            fixture = ROOT / fixture
        frames = sorted(fixture.glob('frame-*.png'))[:args.frames]
    else:
        base = ROOT / '对局记录'
        dirs = sorted([p for p in base.iterdir() if p.is_dir()],
                      key=lambda p: p.stat().st_mtime, reverse=True)[:5]
        frames = []
        for d in dirs:
            fdir = d / 'frames'
            if not fdir.exists():
                continue
            listed = sorted(fdir.glob('frame-*.png'))
            step = max(1, len(listed) // max(1, args.frames // 5))
            frames.extend(listed[::step][:max(1, args.frames // 5)])
        frames = frames[:args.frames]
    if not frames:
        print('没有可回放的帧（对局记录里没有 frames）')
        return 1
    worker = ScreenWorker(ROOT / '临时文件' / '_replay_out',
                          input_driven=True, ui_fallback=True)
    stage_counter = collections.Counter()
    plan_counter = collections.Counter()
    executed = 0
    ok = 0
    refusals = collections.Counter()
    errors = []
    slow = []
    started = time.perf_counter()
    for frame_path in frames:
        t = time.perf_counter()
        try:
            worker.analyze(frame_path, window_id=None)
        except Exception as error:  # noqa: BLE001
            errors.append(f'{type(error).__name__}: {error}')
            continue
        elapsed = (time.perf_counter() - t) * 1000
        if elapsed > 2500:
            slow.append((frame_path.name, round(elapsed)))
        frame = worker.last_frame or {}
        stage = frame.get('stage')
        stage_counter[stage] += 1
        plan = frame.get('plan') or {}
        plan_counter[plan.get('kind')] += 1
        action = plan.get('structured_action')
        if plan.get('kind') != 'CLICK' or not isinstance(action, dict):
            continue
        executed += 1
        try:
            result = execute_action_click(
                None, action, frame_provider=lambda f=frame: f,
                clicker=fake_clicker, dry_run=True, poll_interval=0.01,
                step_timeout=0.05)
            if result.get('ok'):
                ok += 1
        except ActionClickRefused as refused:
            refusals[refused.code] += 1
        except Exception as error:  # noqa: BLE001
            errors.append(f'dry: {type(error).__name__}: {error}')
    total_elapsed = time.perf_counter() - started
    print('帧数:', len(frames), '| 总耗时 %.1fs' % total_elapsed)
    print('阶段分布:', dict(stage_counter.most_common(10)))
    print('计划类型:', dict(plan_counter))
    print('可执行动作:', executed, '| dry-run 成功:', ok,
          '| 成功率 %.0f%%' % (100 * ok / max(1, executed)))
    print('拒绝原因:', dict(refusals.most_common(10)))
    combat = {stage: count for stage, count in stage_counter.items()
              if stage in COMBAT_STAGES}
    if combat:
        print('战斗帧:', combat, '| 其中有可执行动作:',
              sum(1 for stage in combat if stage in ('PLAY', 'DISCARD_SELECTION',
                                                    'PROMPT_PANEL', 'SKILL_PROMPT',
                                                    'SELECT_TARGET', 'SELECT_CARD',
                                                    'CARD_PICK')))
    print('异常:', len(errors), errors[:3])
    print('慢帧(>2.5s):', len(slow), slow[:5])
    return 0


if __name__ == '__main__':
    sys.exit(main())
