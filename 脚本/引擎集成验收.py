"""武将接入验收闸门：新武将并入池前必须通过的随机对局矩阵。

用法：
  python -X utf8 脚本\\引擎集成验收.py --generals 一将/将5/钟繇 极/智/极荀彧
  python -X utf8 脚本\\引擎集成验收.py --generals 万象/乾/张星彩 --matches 8

判定：
- 每个武将必须已建模为 EXECUTABLE；
- 每局随机对局必须正常结束（status=OK、ended=True）；
- 不允许出现 ENGINE_DEFECT（引擎级异常）；
- SKILL_ABORT（技能选择无解降级）会列出警告，作为后续修复输入，但不阻塞接入。
任何一项不满足 → 退出码 1，表示该武将不能接入。
"""
from __future__ import annotations

import argparse
import json
import random
import sys
import time
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from 脚本.引擎模糊测试 import load_generals, run_one


def main(argv=None):
    parser = argparse.ArgumentParser(description="武将接入随机对局验收")
    parser.add_argument("--generals", nargs="+", required=True,
                        help="待接入武将模板 ID（1-4 个）")
    parser.add_argument("--matches", type=int, default=6)
    parser.add_argument("--seed0", type=int, default=900)
    parser.add_argument("--workers", type=int, default=2)
    parser.add_argument("--max-steps", type=int, default=1200)
    args = parser.parse_args(argv)

    requested = list(args.generals)
    if not 1 <= len(requested) <= 4:
        print("需要 1-4 个武将")
        return 2
    for gid in requested:
        source = ROOT / "武将建模" / (gid + ".source.json")
        if not source.exists():
            print(f"FAIL 未建模: {gid}")
            return 1
        data = json.loads(source.read_text(encoding="utf-8"))
        if data.get("execution_status") != "EXECUTABLE":
            print(f"FAIL 非 EXECUTABLE: {gid} ({data.get('execution_status')})")
            return 1

    pool = load_generals()
    rng = random.Random(args.seed0 * 7919 + 31)
    tasks = []
    for index in range(args.matches):
        seed = args.seed0 + index
        rest = [g for g in pool if g not in requested]
        lineup = requested + rng.sample(rest, 4 - len(requested))
        rng.shuffle(lineup)
        tasks.append((seed, lineup, args.max_steps, seed * 31 + 7))

    print(f"验收 {len(tasks)} 局：{requested}")
    started = time.perf_counter()
    results = []
    with ProcessPoolExecutor(max_workers=args.workers) as executor:
        for result in executor.map(run_one, tasks):
            results.append(result)

    failures = []
    defects = []
    aborts = []
    for result in results:
        if result["status"] != "OK" or not result.get("ended"):
            failures.append(result)
        for diagnostic in result.get("skips") or []:
            if diagnostic.get("kind") == "ENGINE_DEFECT":
                defects.append((result["seed"], diagnostic))
            else:
                aborts.append((result["seed"], diagnostic))

    elapsed = round(time.perf_counter() - started, 1)
    print(f"耗时 {elapsed}s")
    print(f"  正常结束: {sum(1 for r in results if r['status'] == 'OK' and r.get('ended'))}"
          f"/{len(results)}")
    print(f"  引擎缺陷: {len(defects)}")
    if aborts:
        print(f"  技能跳过警告: {len(aborts)}（不阻塞接入，需后续修复）")
        seen = {}
        for seed, diagnostic in aborts:
            key = (diagnostic.get("skill"), diagnostic.get("reason"))
            seen.setdefault(key, []).append(seed)
        for (skill, reason), seeds in list(seen.items())[:10]:
            print(f"    - {skill}: {reason} (seeds={seeds[:5]})")

    if failures or defects:
        for result in failures:
            print(f"FAIL seed={result['seed']} status={result['status']} "
                  f"error={result.get('error')}")
        for seed, diagnostic in defects[:5]:
            print(f"FAIL 引擎缺陷 seed={seed}: {diagnostic}")
        return 1
    print("PASS：武将接入验收通过")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
