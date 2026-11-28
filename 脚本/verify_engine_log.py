"""引擎日志验收闸门：池外牌 / AI 补位 / phantom / 证据帧=0 一律 FAIL。

用法：python -X utf8 脚本/verify_engine_log.py <输出目录>
"""
import json, re, sys
from pathlib import Path

ROOT = Path(r"D:\sgs")

def golden_pool():
    data = json.loads((ROOT / "卡牌数据" / "golden_2v2.json").read_text(encoding="utf-8"))
    return {c["display_name"] for c in data["cards"]}

def main():
    outdir = Path(sys.argv[1])
    log = outdir / "模拟引擎日志_叙事版.txt"
    if not log.exists():
        log = outdir / "模拟引擎日志.txt"
    summary = {}
    sp = outdir / "模拟引擎运行摘要.json"
    if sp.exists():
        summary = json.loads(sp.read_text(encoding="utf-8"))
    stats = summary.get("stats") or {}
    problems = []
    ai = stats.get("ai_steps", 0); respond_ai = stats.get("respond_via_ai", 0)
    if ai: problems.append(f"ai_steps={ai}（live 模式禁止 AI 补位）")
    if respond_ai: problems.append(f"respond_via_ai={respond_ai}（响应不得由 AI 代替）")
    phantom = stats.get("phantom_events", 0)
    if phantom: problems.append(f"phantom_events={phantom}")
    pool = golden_pool()
    text = log.read_text(encoding="utf-8", errors="replace").splitlines()
    out_of_pool = []
    zero_frame = 0
    for line in text:
        for verb, name in re.findall(r"(使用|打出|装备)【([^】]+)】", line):
            if name not in pool:
                out_of_pool.append((verb, name, line.strip()[:100]))
        for m in re.finditer(r"证据帧=(\d+)", line):
            if int(m.group(1)) == 0:
                zero_frame += 1
    if out_of_pool:
        problems.append(f"池外牌 {len(out_of_pool)} 处（前5：{[x[1] for x in out_of_pool[:5]]}）")
    if zero_frame:
        problems.append(f"证据帧=0 共 {zero_frame} 行")
    # ---- 结构性检查：开头不能有乱记录/调试行/回合倒挂 ----
    debug_lines = [ln for ln in text if ("{" in ln or "}" in ln or "====" in ln
                                         or "new_match_ok" in ln or "ltk=" in ln)]
    if debug_lines:
        problems.append(f"叙事日志含调试/内部结构行 {len(debug_lines)} 行")
    headers = [ln for ln in text if ln.startswith("#")]
    if len(headers) > 1:
        problems.append(f"头部行重复 {len(headers)} 行")
    body = [ln for ln in text if ln.strip() and not ln.startswith("#")]
    if body:
        first = body[0]
        if "游戏开始" not in first:
            problems.append(f"首条事件不是游戏开始：{first.strip()[:80]}")
        open_turn = 0
        for ln in body:
            if "回合开始" in ln:
                open_turn += 1
            elif "回合结束" in ln:
                if open_turn <= 0:
                    problems.append(f"回合结束先于回合开始：{ln.strip()[:80]}")
                    break
                open_turn -= 1
        starts = len(re.findall(r"回合开始", "\n".join(body)))
        ends = len(re.findall(r"回合结束", "\n".join(body)))
        if starts == 0:
            problems.append("叙事日志没有任何回合开始")
        elif ends > starts:
            problems.append(f"回合结束({ends})多于回合开始({starts})")
    # ---- task-16 可读性检查：重复动作 / 非法自标目标 / RESYNC 原因 / 覆盖率 ----
    action_re = re.compile(r"^(\S+)\s+\[(?:SIM|CONFIRMED)\]\s+(\d)号位·\S+\s+(使用|打出|装备)【([^】]+)】")
    actions = []
    for ln in body:
        m = action_re.match(ln)
        if m:
            actions.append((m.group(2), m.group(3), m.group(4), ln))
    for i in range(1, len(actions)):
        a, b = actions[i - 1], actions[i]
        if a[0] == b[0] and a[2] == b[2]:
            problems.append(f"同一动作重复行：{a[3].strip()[:60]} / {b[3].strip()[:60]}")
            break
    self_only = {"无中生有", "酒", "闪电"}
    for ln in body:
        m = re.search(r"(\d)号位·\S+\s+使用【([^】]+)】目标=\[([\d,\s]+)\]", ln)
        if m and m.group(2) in self_only:
            seats = [int(x) for x in re.findall(r"\d+", m.group(3))]
            if any(s != int(m.group(1)) for s in seats):
                problems.append(f"非法目标（{m.group(2)} 只能对自己）：{ln.strip()[:70]}")
                break
    resync = [ln for ln in body if "[RESYNC]" in ln]
    if any("原因" not in ln for ln in resync):
        problems.append("RESYNC 行缺少原因")
    pend_lines = sum(1 for ln in body if "[PENDING]" in ln)
    ratio = pend_lines / max(1, len(body))
    if len(body) <= 40:
        problems.append(f"叙事行数 {len(body)} <= 40（整局覆盖不足）")
    if ratio >= 0.6:
        problems.append(f"PENDING 占比 {ratio:.2f} >= 0.6")
    # ---- 内容完整性检查：不能停在第一回合/大量重锚/低覆盖 ----
    starts = len(re.findall(r"回合开始", "\n".join(body))) if body else 0
    if starts < 3:
        problems.append(f"整局只出现 {starts} 次回合开始（应有多个回合，疑似一直停在首回合）")
    question_phase = [ln for ln in text if "RESYNC" in ln and "?" in ln]
    if question_phase:
        problems.append(f"RESYNC 行出现未知阶段 '?' {len(question_phase)} 行（重锚未真正定位）")
    if len(re.findall(r"\[RESYNC\]", "\n".join(body))) > 6:
        problems.append(f"[RESYNC] 行过多（{len(re.findall(r'\[RESYNC\]', chr(10).join(body)))} 行），模拟器基本没跟上对局")
    coverage = (summary.get("coverage") or {})
    cov = coverage.get("engine_action_coverage")
    if isinstance(cov, (int, float)) and cov < 0.4:
        problems.append(f"引擎动作覆盖率 {cov:.3f} < 0.4（识别出牌大部分没进模拟器）")
    # ---- 引擎事件完整性：牌类事件必须有 from；需目标的牌必须有目标 ----
    event_bad = []
    event_file = outdir / "模拟引擎事件.jsonl"
    if event_file.exists():
        import json as _json
        with event_file.open(encoding="utf-8") as _f:
            for _line in _f:
                try:
                    _row = _json.loads(_line)
                except Exception:
                    continue
                _e = _row.get("event") or {}
                _k = _e.get("kind") or _row.get("kind")
                if _k not in ("game_log", "force_play", "confirmed_play",
                              "force_respond", "confirmed_respond"):
                    continue
                _lt = _e.get("log_type") or ""
                if _e.get("card") and _e.get("from") is None and _e.get("seat") is None:
                    event_bad.append({"kind": _k, "log_type": _lt, "reason": "NO_ACTOR"})
                if _lt == "#UseCardToTargets" and not (_e.get("to") or _e.get("targets")):
                    event_bad.append({"kind": _k, "log_type": _lt, "reason": "NO_TARGET"})
    if event_bad:
        problems.append(f"引擎事件不完整 {len(event_bad)} 条（前3：{event_bad[:3]}）")
    pending = summary.get("pending_reasons") or {}
    print(json.dumps({
        "outdir": str(outdir),
        "narrative_lines": len(text),
        "body_lines": len(body),
        "pending_lines": pend_lines,
        "pending_ratio": round(ratio, 3),
        "resync": len(resync),
        "duplicate_action_rows": len(actions) - len({(a[0], a[1], a[2]) for a in actions}),
        "ai_steps": ai, "respond_via_ai": respond_ai, "phantom_events": phantom,
        "out_of_pool": len(out_of_pool),
        "zero_evidence_frame_lines": zero_frame,
        "fed_ok": stats.get("fed_ok") or summary.get("fed_ok"),
        "coverage": summary.get("coverage"),
        "pending_reasons": pending,
        "problems": problems,
        "verdict": "PASS" if not problems else "FAIL",
    }, ensure_ascii=False, indent=1))
    if out_of_pool:
        print("池外牌明细（前10）：")
        for verb, name, line in out_of_pool[:10]:
            print("   ", name, "|", line)
    return 0 if not problems else 1

if __name__ == "__main__":
    sys.exit(main())
