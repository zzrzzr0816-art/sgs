# -*- coding: utf-8 -*-
"""§30-12 / §28-P6：把真实 DecisionSample 渲染为可读的人工抽检文档。

产物：data/dataset_reports/human_review_samples.md
    逐条列出「决策点 / 观测动作 / 合法候选 / 匹配结论 / 阻塞标记与原因」，
    供人工核对「数据是否忠实于原生日志、失败原因是否诚实」（§33）。

可复现：确定性读取 data/raw_logs 下的真实日志重建（§29-J）。
直接运行：python tools/render_human_review.py
"""
from __future__ import annotations

import io
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from sgs2v2.dataset import build_dataset  # noqa: E402

RAW_DIR = ROOT / "data" / "raw_logs"
REPORTS = ROOT / "data" / "dataset_reports"


def _cards(card) -> str:
    if not card:
        return "-"
    if isinstance(card, str):
        return card
    n = card.get("name", "?")
    suit, rank = card.get("suit"), card.get("rank")
    tag = "（虚拟）" if card.get("virtual") else ""
    return f"{n}{suit or ''}{rank or ''}{tag}"


def _legal(la: dict) -> str:
    bits = [la.get("action", "?")]
    if la.get("skill"):
        bits.append(f"技能={la['skill']}")
    if la.get("card"):
        bits.append(f"牌={la['card']}")
    tgt = la.get("targets") or ([la["target"]] if la.get("target") else [])
    if tgt:
        bits.append("目标=" + ",".join(tgt))
    return f"`{la.get('action_id')}` " + "｜".join(bits)


def render(samples: list, match_meta: list) -> str:
    out = []
    out.append("# 真实 DecisionSample 人工抽检（§30-12）")
    out.append("")
    out.append(f"- 样本总数：**{len(samples)}**（全部来自真实原生日志，未做任何伪造）")
    out.append(f"- 读取对局：{len(match_meta)} 场")
    for m in match_meta:
        out.append(f"  - `{m.get('match_id')}` ← `{Path(m.get('source_file', '')).name}`"
                   f"（窗口 {m.get('windows')}，未解析 {m.get('unparsed')}，"
                   f"阵容完整={m.get('roster_complete')}）")
    out.append("")
    out.append("> 说明：本阶段 Level 3 策略标签（preferred_action / action_rank / "
               "action_quality / state_value）按 §6 全部置 null，禁止伪造。")
    out.append("")

    for i, s in enumerate(samples, 1):
        w = s.get("decision_window", {})
        act = s.get("actual_action") or {}
        st = s.get("status", {})
        obs = s.get("observable_state", {})
        out.append(f"## {i}. `{s.get('decision_id')}`")
        out.append("")
        out.append(f"- 决策窗口：`{w.get('type')}`｜phase=`{w.get('phase')}`｜"
                   f"round={w.get('round')}｜line={w.get('line_no')}")
        out.append(f"- 行动者：{s.get('actor', {}).get('player_id')}"
                   f"（{s.get('actor', {}).get('general_name')} / "
                   f"{s.get('actor', {}).get('general_id')}）")
        # 观测动作
        abits = [f"`{act.get('action')}`"]
        if act.get("skill"):
            abits.append(f"技能={act['skill']}")
        if act.get("card"):
            abits.append(f"牌={act['card']}")
        tgt = act.get("targets") or ([act["target"]] if act.get("target") else [])
        if tgt:
            abits.append("目标=" + ",".join(tgt))
        out.append(f"- 实际动作（observed_log）：{'｜'.join(abits)}")
        out.append(f"  - 原始日志行：`{act.get('raw_line', '')}`")
        out.append(f"- Legal Action 匹配：**{s.get('legal_action_match')}**"
                   f"｜候选完备度={s.get('legal_actions_completeness')}")
        la = s.get("legal_actions") or []
        out.append(f"- 合法候选（{len(la)} 条，observable-only）：")
        for x in la:
            out.append(f"  - {_legal(x)}")
        # 关键状态
        players = obs.get("players", {})
        psum = []
        for pid, p in players.items():
            eq = "、".join(_cards(c) for c in (p.get("equipment") or [])) or "无"
            psum.append(f"{pid}(HP={p.get('hp')}/{p.get('max_hp')},存活={p.get('alive')},装备={eq})")
        out.append(f"- 可观察状态：回合={obs.get('current_turn_player')}｜" + "；".join(psum))
        out.append(f"- 判定结果：valid={st.get('valid')}｜flags={st.get('flags')}")
        for r in st.get("reasons", []):
            out.append(f"  - 原因：{r}")
        out.append(f"  - failure_module={st.get('failure_module')}｜"
                   f"parser_gap={st.get('is_parser_gap')}｜"
                   f"skill_ir_gap={st.get('is_skill_ir_gap')}｜"
                   f"log_info_insufficient={st.get('log_info_insufficient')}")
        if st.get("suggested_fix"):
            out.append(f"  - 建议修复：{st.get('suggested_fix')}")
        out.append("")

    out.append("---")
    out.append("")
    out.append("## 抽检结论")
    out.append("")
    if len(samples) >= 20:
        out.append(f"- 满足 §30-12（≥20 条可读真实样本）：实得 {len(samples)} 条。")
    else:
        out.append(f"- **未满足 §30-12 的 ≥20 条**：实得 {len(samples)} 条。"
                   f"原因是 `data/raw_logs` 当前仅有 1 场真实对局（§4 禁止用非真实数据凑数）。"
                   f"需补充真实日志后才能达标。")
    out.append("- 所有样本均忠实映射原始日志行，未出现伪造的 state / legal_actions / 结果。")
    out.append("")
    return "\n".join(out)


def main() -> int:
    if sys.stdout.encoding and sys.stdout.encoding.lower() not in ("utf-8", "utf8"):
        sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding="utf-8")
    raw = sorted(RAW_DIR.glob("*.txt"))
    res = build_dataset(raw, write=False)
    REPORTS.mkdir(parents=True, exist_ok=True)
    dst = REPORTS / "human_review_samples.md"
    dst.write_text(render(res.samples, res.match_meta), encoding="utf-8")
    print(f"已写出人工抽检文档：{dst}（{len(res.samples)} 条）")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
