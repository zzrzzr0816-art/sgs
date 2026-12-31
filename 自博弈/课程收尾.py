# -*- coding: utf-8 -*-
"""课程收尾：等阶段 5 达标并训练完成后，自动跑 A/B 和总结报告。

后台常驻（默认最多等 5 小时）：
    python -X utf8 自博弈/课程收尾.py
"""
from __future__ import annotations

import json
import subprocess
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
COURSE = ROOT / '输出报告' / '课程'
MODEL = ROOT / '模型' / '课程_阶段5'
PY = sys.executable


def load(path):
    try:
        return json.loads(Path(path).read_text(encoding='utf-8'))
    except Exception:
        return None


def log(message):
    line = f'[{time.strftime("%H:%M:%S")}] {message}'
    print(line, flush=True)
    COURSE.mkdir(parents=True, exist_ok=True)
    with (COURSE / '收尾.log').open('a', encoding='utf-8') as handle:
        handle.write(line + '\n')


def main():
    limit_hours = float(sys.argv[1]) if len(sys.argv) > 1 else 5.0
    deadline = time.time() + limit_hours * 3600
    log('收尾进程启动，等待阶段5达标与训练完成')
    while time.time() < deadline:
        gate = load(COURSE / '门禁_阶段5.json') or {}
        ready = gate.get('passed') and (MODEL / 'value.pt').exists() and (MODEL / 'manifest.json').exists()
        if ready:
            log(f'阶段5已达标（{gate.get("games")} 局），模型已生成')
            break
        if gate and gate.get('games', 0) > 0 and not gate.get('passed'):
            log(f'阶段5进度 {gate.get("games")} 局，门禁未通过；继续等')
        time.sleep(60)
    else:
        log('等待超时，退出（阶段5尚未完成）')
        return 1

    cmd = [PY, '-X', 'utf8', str(ROOT / '自博弈' / '课程AB.py'),
           '--model-dir', str(MODEL), '--games', '80', '--shards', '4', '--label', '阶段5']
    log('开始 A/B：' + ' '.join(cmd))
    code = subprocess.run(cmd, cwd=ROOT).returncode
    log(f'A/B 结束（exit {code}）')
    code2 = subprocess.run([PY, '-X', 'utf8', str(ROOT / '自博弈' / '课程总结.py')], cwd=ROOT).returncode
    log(f'总结结束（exit {code2}）')
    return 0 if code == 0 and code2 == 0 else 1


if __name__ == '__main__':
    sys.exit(main())
