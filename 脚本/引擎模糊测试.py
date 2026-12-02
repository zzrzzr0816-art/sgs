"""本地引擎模糊测试：随机 4 将 + 随机合法动作，跑完整对局找跨技能/引擎 bug。

用法：
  python -X utf8 脚本\引擎模糊测试.py --matches 60 --workers 4 --seed0 1
输出：输出报告/引擎模糊测试_<时间戳>.json（失败局含 traceback 与最后事件）。

原则：只使用本地世界模型；异常不会被吞掉，全部记录后继续下一局。
"""
from __future__ import annotations

import argparse
import json
import random
import sys
import time
import traceback
from concurrent.futures import ProcessPoolExecutor, as_completed
from datetime import datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

POOL_FILE = ROOT / "规则资产" / "小程序武将池.json"


def known_skills():
    """从已建模武将 source 中收集全部技能 ID。"""
    ids = set()
    for gid in load_generals():
        path = ROOT / "武将建模" / (gid + ".source.json")
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
        except Exception:
            continue
        for skill in data.get("skills") or ():
            if skill.get("skill_id"):
                ids.add(skill["skill_id"])
    return ids


def _general_coverage(results):
    known = set(load_generals())
    covered = set()
    for result in results:
        covered.update(result.get("generals") or ())
    missing = sorted(known - covered)
    return {"known_generals": len(known), "covered_generals": len(covered & known),
            "coverage_pct": round(100.0 * len(covered & known) / len(known), 1) if known else 0.0,
            "missing_count": len(missing), "missing_sample": missing[:30]}


def _coverage_summary(results):
    known = known_skills()
    triggered = set()
    for result in results:
        triggered.update(result.get("triggered_skills") or ())
    covered = known & triggered
    missing = sorted(known - triggered)
    return {
        "known_skills": len(known),
        "triggered_skills": len(covered),
        "coverage_pct": round(100.0 * len(covered) / len(known), 1) if known else 0.0,
        "missing_count": len(missing),
        "missing_sample": missing[:40],
    }


def _summarize_skips(results):
    summary = {}
    for result in results:
        for skip in result.get("skips") or []:
            key = "%s|%s|%s" % (skip.get("skill"), skip.get("choice_kind"),
                                skip.get("stage"))
            entry = summary.setdefault(key, {"count": 0,
                                             "reason": skip.get("reason")})
            entry["count"] += 1
    return summary


def load_generals():
    data = json.loads(POOL_FILE.read_text(encoding="utf-8"))
    ids = [g["id"] for g in data["generals"]]
    # 模板存在性校验：只取已建模模板
    modeled = []
    for gid in ids:
        if (ROOT / "武将建模" / (gid + ".source.json")).exists():
            modeled.append(gid)
    return modeled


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
def run_one(args):
    seed, lineup, max_steps, rng_seed = args
    from 世界模型 import GameWorld

    rng = random.Random(rng_seed)
    started = time.perf_counter()
    result = {"seed": seed, "generals": lineup, "status": "OK", "steps": 0,
              "seconds": 0.0, "error": None, "traceback": None,
              "step_context": None, "skips": [], "defects": 0,
              "loop_signature": None}
    world = None
    try:
        world = GameWorld(lineup, seed=seed)
        steps = 0
        last_state = None
        repeat_count = 0

        def state_signature():
            players = tuple(sorted(
                (pid, p.hp, p.alive, len(world.cards_in(pid, "手牌")))
                for pid, p in world.players.items()))
            return (len(world.commands), world.turn_state.get("actor"),
                    (world.phase_state or {}).get("phase"), players,
                    tuple(sorted(world.pending_ids())),
                    sum(1 for w in world.response_windows if w.result is None))

        while not world.match_state.get("ended") and steps < max_steps:
            actor = choose_actor(world)
            if actor is None:
                result["status"] = "STUCK_NO_ACTOR"
                result["step_context"] = {
                    "phase": world.phase_state,
                    "turn": world.turn_state.get("actor"),
                    "pending": {k: (v.get("name"), v.get("stage"))
                                for k, v in list(world.pending_uses.items())[:5]},
                }
                break
            actions = world.legal_actions(actor) if actor else []
            if not actions:
                actor = find_actor_with_actions(world)
                actions = world.legal_actions(actor) if actor else []
            if not actions:
                result["status"] = "STUCK_NO_ACTIONS"
                result["step_context"] = {"actor": actor,
                                          "phase": world.phase_state}
                break
            if getattr(world, "_agent_pending", None):
                pool = [a for a in actions if a.get("type") in ("PASS", "CHOOSE")]
                action = rng.choice(pool or actions)
            else:
                action = rng.choice(actions)
            try:
                outcome = world.step(action)
            except Exception:
                raise
            if isinstance(outcome, dict) and outcome.get("status") == "SKIPPED":
                diagnostic = outcome.get("diagnostic") or {}
                entry = {
                    "kind": diagnostic.get("kind"),
                    "skill": diagnostic.get("skill"),
                    "choice_kind": diagnostic.get("choice_kind"),
                    "stage": diagnostic.get("stage"),
                    "reason": str(diagnostic.get("reason"))[:200],
                }
                if diagnostic.get("kind") == "ENGINE_DEFECT":
                    entry["error"] = diagnostic.get("error")
                    entry["message"] = str(diagnostic.get("message"))[:300]
                    entry["traceback_tail"] = str(
                        diagnostic.get("traceback"))[-1500:]
                result["skips"].append(entry)
                if diagnostic.get("kind") == "ENGINE_DEFECT":
                    result["defects"] += 1
            steps += 1
            current = state_signature()
            if current == last_state and current[0] == 0:
                repeat_count += 1
            else:
                repeat_count = 0
            last_state = current
            if repeat_count >= 40:
                result["status"] = "LOOP"
                result["loop_signature"] = list(current[:3])
                break
        result["steps"] = steps
        result["triggered_skills"] = sorted(
            set(getattr(world, "triggered_skills", set())))
        result["ended"] = bool(world.match_state.get("ended"))
        result["winner"] = world.match_state.get("winner")
        if not result["ended"] and result["status"] == "OK":
            result["status"] = "STEP_LIMIT"
    except Exception as exc:  # noqa: BLE001 - 收集所有引擎异常
        result["status"] = "CRASH"
        result["error"] = f"{type(exc).__name__}: {exc}"
        result["traceback"] = traceback.format_exc()
        if world is not None:
            try:
                result["step_context"] = {
                    "steps": result["steps"],
                    "phase": world.phase_state,
                    "turn": world.turn_state.get("actor"),
                    "pending": {k: (v.get("name"), v.get("stage"))
                                for k, v in list(world.pending_uses.items())[:5]},
                    "events_tail": [(e.event_type, e.stage)
                                    for e in world.events[-12:]],
                    "hp": {p: world.players[p].hp for p in world.players},
                    "alive": {p: world.players[p].alive for p in world.players},
                    "skill_state": {p: list(world.players[p].character.skill_state)
                                    for p in world.players},
                }
            except Exception:
                pass
    result["seconds"] = round(time.perf_counter() - started, 2)
    return result


def main(argv=None):
    parser = argparse.ArgumentParser(description="本地引擎随机对局模糊测试")
    parser.add_argument("--matches", type=int, default=40)
    parser.add_argument("--workers", type=int, default=4)
    parser.add_argument("--seed0", type=int, default=1)
    parser.add_argument("--max-steps", type=int, default=1200)
    parser.add_argument("--fixed-generals", nargs=4, default=None)
    parser.add_argument("--cover-generals", action="store_true",
                        help="全将覆盖模式：351 将切分阵容，保证每个武将至少上场一次")
    parser.add_argument("--focus-file", default=None,
                        help="定向武将 JSON 列表文件；每个阵容优先包含其中武将")
    parser.add_argument("--focus-per-lineup", type=int, default=2)
    parser.add_argument("--out", default=None)
    args = parser.parse_args(argv)

    generals = load_generals()
    if len(generals) < 4:
        raise SystemExit(f"可用模板不足: {len(generals)}")
    rng = random.Random(args.seed0 * 7919 + 13)
    tasks = []
    if args.cover_generals:
        shuffled = list(generals)
        rng.shuffle(shuffled)
        lineups = [shuffled[i:i + 4] for i in range(0, len(shuffled), 4)]
        if lineups and len(lineups[-1]) < 4:
            lineups[-1] = lineups[-1] + rng.sample(generals, 4 - len(lineups[-1]))
        for index, lineup in enumerate(lineups):
            seed = args.seed0 + index
            tasks.append((seed, lineup, args.max_steps, seed * 31 + 7))
    elif args.focus_file:
        focus = json.loads(Path(args.focus_file).read_text(encoding="utf-8"))
        if not isinstance(focus, list) or not focus:
            raise SystemExit("focus-file 必须是非空 JSON 数组")
        focus = [g for g in focus if g in generals]
        per = max(1, min(3, args.focus_per_lineup))
        tasks = []
        for index in range(args.matches):
            seed = args.seed0 + index
            picked = []
            for j in range(per):
                picked.append(focus[(index * per + j) % len(focus)])
            rest = [g for g in generals if g not in picked]
            lineup = picked + rng.sample(rest, 4 - len(picked))
            rng.shuffle(lineup)
            tasks.append((seed, lineup, args.max_steps, seed * 31 + 7))
    else:
        for index in range(args.matches):
            seed = args.seed0 + index
            lineup = list(args.fixed_generals) if args.fixed_generals else \
                rng.sample(generals, 4)
            tasks.append((seed, lineup, args.max_steps, seed * 31 + 7))

    print(f"开始 {len(tasks)} 局随机对局（workers={args.workers}）", flush=True)
    results = []
    started = time.perf_counter()
    with ProcessPoolExecutor(max_workers=args.workers) as pool:
        futures = [pool.submit(run_one, task) for task in tasks]
        for done, future in enumerate(as_completed(futures), 1):
            result = future.result()
            results.append(result)
            if result["status"] == "CRASH":
                print(f"[{done}/{len(tasks)}] CRASH seed={result['seed']} "
                      f"{result['generals']} :: {result['error']}", flush=True)
            elif result["status"] in ("STUCK_NO_ACTOR", "STUCK_NO_ACTIONS"):
                print(f"[{done}/{len(tasks)}] {result['status']} "
                      f"seed={result['seed']}", flush=True)
            else:
                print(f"[{done}/{len(tasks)}] {result['status']} "
                      f"seed={result['seed']} steps={result['steps']} "
                      f"{result['seconds']}s", flush=True)

    elapsed = round(time.perf_counter() - started, 1)
    crashes = [r for r in results if r["status"] == "CRASH"]
    loops = [r for r in results if r["status"] == "LOOP"]
    stuck = [r for r in results if r["status"].startswith("STUCK")]
    limits = [r for r in results if r["status"] == "STEP_LIMIT"]
    ok = [r for r in results if r["status"] == "OK"]
    summary = {
        "schema": "local-engine-fuzz/1.0",
        "generated_at": datetime.now().isoformat(timespec="seconds"),
        "engine": "local-world-model-only",
        "matches": len(results), "elapsed_seconds": elapsed,
        "counts": {"OK": len(ok), "CRASH": len(crashes),
                   "STUCK": len(stuck), "STEP_LIMIT": len(limits),
                   "LOOP": len(loops),
                   "SKIPS": sum(len(r.get("skips") or []) for r in results),
                   "ENGINE_DEFECTS": sum(r.get("defects", 0) for r in results)},
        "skip_summary": _summarize_skips(results),
        "skill_coverage": _coverage_summary(results),
        "general_coverage": _general_coverage(results),
        "crashes": [{"seed": r["seed"], "generals": r["generals"],
                     "error": r["error"], "traceback": r["traceback"],
                     "context": r["step_context"]} for r in crashes],
        "stuck": [{"seed": r["seed"], "generals": r["generals"],
                   "status": r["status"], "context": r["step_context"]}
                  for r in stuck],
        "results": results,
    }
    out = Path(args.out) if args.out else (
        ROOT / "输出报告" / f"引擎模糊测试_{datetime.now().strftime('%Y%m%d_%H%M%S')}.json")
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(summary, ensure_ascii=False, indent=1),
                   encoding="utf-8")
    coverage = _coverage_summary(results)
    if loops:
        print("检测到循环的种子：", [r["seed"] for r in loops][:10])
    print(f"\n完成：OK={len(ok)} CRASH={len(crashes)} STUCK={len(stuck)} "
          f"STEP_LIMIT={len(limits)} LOOP={len(loops)}  耗时={elapsed}s")
    print(f"技能触发覆盖：{coverage['triggered_skills']}/{coverage['known_skills']}"
          f"（{coverage['coverage_pct']}%），未触发 {coverage['missing_count']} 个")
    gc = _general_coverage(results)
    print(f"武将覆盖：{gc['covered_generals']}/{gc['known_generals']}"
          f"（{gc['coverage_pct']}%），未上场 {gc['missing_count']} 个")
    skips = sum(len(r.get("skips") or []) for r in results)
    defects = sum(r.get("defects", 0) for r in results)
    print(f"技能跳过诊断：{skips} 次；引擎缺陷：{defects} 次")
    print(f"报告: {out}")
    return 0 if not crashes else 1


if __name__ == "__main__":
    raise SystemExit(main())
