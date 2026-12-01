"""本地完整对局运行器：只使用本地世界模型 + 本地算法，不依赖影子引擎/远端模型。

用法：
  python -X utf8 脚本\本地完整对局.py --seed 17 --decision-ms 20
  python -X utf8 脚本\本地完整对局.py --generals 标/主/刘备 标/虎/张飞 标/虎/赵云 标/主/孙权
  python -X utf8 脚本\本地完整对局.py --repeats 3 --seed 1

输出：对局记录/本地完整对局_<时间戳>/match-*.json（含胜负、步数、武将、耗时）。
"""
from __future__ import annotations

import argparse
import json
import sys
import time
from datetime import datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from 世界模型 import GameWorld
from 世界模型.agent_api import controller
from 决策引擎.realtime_search import RealtimeSearch

DEFAULT_GENERALS = ["标/主/刘备", "标/虎/张飞", "标/虎/赵云", "标/主/孙权"]


def choose_actor(world):
    """廉价选择候选行动者：强制选择 > 响应窗口 > 回合行动者。"""
    pending = getattr(world, "_agent_pending", None)
    if pending:
        return pending.get("owner")
    windows = [w for w in world.response_windows if w.result is None]
    if windows:
        return windows[-1].responder
    from 世界模型.agent_api import controller
    return controller(world)


def find_actor_with_actions(world):
    """候选行动者没有合法动作时，回退到真正可操作的玩家。"""
    from 世界模型.agent_api import controller
    first = controller(world)
    for pid in [first] + [p for p in world.seat_order if p != first]:
        if world.legal_actions(pid):
            return pid
    return None
def _pick_action(world, policy, actor, policy_kind="search"):
    actions = world.legal_actions(actor)
    if not actions:
        return None
    if getattr(world, "_agent_pending", None):
        return next((a for a in actions if a.get("type") in ("PASS", "CHOOSE")),
                    actions[0])
    if policy_kind == "first":
        return actions[0]
    try:
        selected, _ = policy.choose(world, actor)
    except Exception:
        selected = None
    return selected or actions[0]


def run_match(generals=None, seed=17, decision_ms=20, max_nodes=200,
              max_steps=8000, verbose=False, policy_kind="search"):
    generals = list(generals or DEFAULT_GENERALS)
    if len(generals) != 4:
        raise SystemExit("需要 4 个武将模板 ID")
    started = time.perf_counter()
    world = GameWorld(generals, seed=seed)
    policy = RealtimeSearch(decision_ms=decision_ms, max_nodes=max_nodes)
    steps = 0
    error = None
    while not world.match_state.get("ended") and steps < max_steps:
        actor = choose_actor(world)
        action = _pick_action(world, policy, actor, policy_kind) if actor else None
        if action is None:
            actor = find_actor_with_actions(world)
            action = (_pick_action(world, policy, actor, policy_kind)
                      if actor else None)
        if action is None:
            error = "没有玩家拥有合法动作（世界挂起）"
            break
        try:
            world.step(action)
        except Exception as exc:  # noqa: BLE001 - 记录而不是吞掉
            error = f"{type(exc).__name__}: {exc}"
            break
        steps += 1
        if verbose and steps % 100 == 0:
            print(f"  .. {steps} 步，阶段={world.phase_state.get('phase')}",
                  flush=True)
    elapsed = round(time.perf_counter() - started, 2)
    return {
        "ended": bool(world.match_state.get("ended")),
        "winner": world.match_state.get("winner"),
        "steps": steps,
        "error": error,
        "seconds": elapsed,
        "seed": seed,
        "generals": generals,
        "final_hp": {pid: world.players[pid].hp for pid in world.players},
        "final_alive": {pid: world.players[pid].alive for pid in world.players},
        "digest": world.digest() if hasattr(world, "digest") else None,
        "replay_digest": world.replay().digest()
        if hasattr(world, "replay") else None,
    }


def main(argv=None):
    parser = argparse.ArgumentParser(description="本地完整对局（无引擎、无远端模型）")
    parser.add_argument("--generals", nargs=4, default=None,
                        help="4 个武将模板 ID，默认标准四人")
    parser.add_argument("--seed", type=int, default=17)
    parser.add_argument("--repeats", type=int, default=1)
    parser.add_argument("--decision-ms", type=int, default=20)
    parser.add_argument("--max-nodes", type=int, default=200)
    parser.add_argument("--max-steps", type=int, default=8000)
    parser.add_argument("--policy", choices=("search", "first"), default="search",
                        help="search=本地 RealtimeSearch；first=取第一个合法动作（用于快速冒烟）")
    parser.add_argument("--verbose", action="store_true")
    parser.add_argument("--out-dir", default=None)
    args = parser.parse_args(argv)

    stamp = datetime.now().strftime("%Y%m%d_%H%M%S")
    out_dir = Path(args.out_dir) if args.out_dir else (
        ROOT / "对局记录" / f"本地完整对局_{stamp}")
    out_dir.mkdir(parents=True, exist_ok=True)

    results = []
    for index in range(args.repeats):
        seed = args.seed + index
        print(f"[{index + 1}/{args.repeats}] 本地对局 seed={seed} "
              f"武将={args.generals or DEFAULT_GENERALS}", flush=True)
        result = run_match(generals=args.generals, seed=seed,
                           decision_ms=args.decision_ms,
                           max_nodes=args.max_nodes,
                           max_steps=args.max_steps,
                           verbose=args.verbose,
                           policy_kind=args.policy)
        results.append(result)
        print(f"  结束={result['ended']} 胜方={result['winner']} "
              f"步数={result['steps']} 耗时={result['seconds']}s "
              f"错误={result['error']}", flush=True)
        (out_dir / f"match-{index + 1}.json").write_text(
            json.dumps(result, ensure_ascii=False, indent=1), encoding="utf-8")

    report = {
        "schema": "local-match-run/1.0",
        "generated_at": datetime.now().isoformat(timespec="seconds"),
        "engine": "local-world-model-only",
        "external_engine_used": False,
        "model_api_calls": 0,
        "runs": results,
    }
    (out_dir / "report.json").write_text(
        json.dumps(report, ensure_ascii=False, indent=1), encoding="utf-8")
    completed = sum(1 for r in results if r["ended"] and not r["error"])
    print(f"完成 {completed}/{len(results)} 局；输出目录: {out_dir}")
    failed = [r for r in results if not r["ended"] or r["error"]]
    if failed:
        for r in failed:
            print(f"失败: seed={r['seed']} error={r['error']} steps={r['steps']}")
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
