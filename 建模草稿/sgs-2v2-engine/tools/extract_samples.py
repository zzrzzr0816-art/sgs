# -*- coding: utf-8 -*-
"""§24.2 代表性样本抽取：从当前 UNSUPPORTED 技能中按「语义维度」抽取样本。

动机（本轮路线调整）：
    单纯堆叠正则模式已不是提升覆盖率的主要手段。要构建混合式语义编译器，
    必须先看清 674 条 UNSUPPORTED **究竟缺什么**。本工具按 14 个语义维度打标，
    每个维度抽出若干真实技能原文，作为 Semantic Compiler 与门禁的回归样本。

严格约束：本工具只做「只读统计 + 打标」，绝不构造任何 IR（§24.2 禁止静默猜测）。

产物：data/skill_ir/representative_samples.json
运行：python tools/extract_samples.py
"""
from __future__ import annotations

import json
import pathlib
import re
import sys
from collections import Counter, defaultdict

ROOT = pathlib.Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from sgs2v2 import skill_ir as S  # noqa: E402
from sgs2v2.registry import Registry  # noqa: E402

OUT = ROOT / "data" / "skill_ir" / "representative_samples.json"

# ------------------------------------------------------------------ 维度定义
# 每个维度：(维度名, 说明, 线索正则)。线索只用于**打标与抽样**，不参与 IR 生成。
DIMENSIONS: tuple[tuple[str, str, str], ...] = (
    ("Trigger", "事件触发时机（当…时/后/前、每当）",
     r"当|每当|(?:时|后|前)(?:,|$)|因"),
    ("Condition", "发动条件（若/如果/除非/只要）",
     r"若|如果|除非|只要|仅当|须"),
    ("Cost", "发动代价（弃置/失去/交给…作为代价）",
     r"你可以弃置|失去\d?[一二两三四五六七八九十X]*点体力|作为代价|弃置.{0,6}(?:张|枚)|交给"),
    ("Effect", "效果（摸/弃/获得/伤害/回复/置于）",
     r"摸|弃置|获得|造成|受到|回复|置于|移出|移入|放入"),
    ("UsageLimit", "次数限制（限一次/每回合/至多）",
     r"限一次|限[一二两三四五六七八九十\dX]+次|每回合|每阶段|每轮|至多|每名角色"),
    ("Duration", "持续时间（直到/本回合内/永久）",
     r"直到|本回合内|此回合内|持续|永久|本局|始终|一直"),
    ("Transformation", "手牌/牌转化（视为/当作/重铸）",
     r"视为|当作|当做|作为|转化|重铸"),
    ("RuleModifier", "规则修正（距离/范围/上限/合法性）",
     r"距离|攻击范围|手牌上限|不能成为|无法成为|无距离|无视|上限|合法|目标数|不能使用|不能被"),
    ("CharacterMutation", "角色变更（变身/替换/翻面/势力）",
     r"变身为|替换|变身|复活|翻面|改变性别|变更势力|变更武将|武将牌|将武将"),
    ("PersistentEffect", "持续效果（锁定技式常驻）",
     r"锁定技|执行|永久|始终|一直|本局"),
    ("MultiBranch", "多分支（；分隔的并列效果 或 或…或）",
     r";|或"),
    ("MultiCondition", "多段条件（且/并且/同时满足多条件）",
     r"且|并且|同时|另一|其他角色也"),
    ("NestedEvent", "嵌套事件（结算中再次触发/响应/连锁）",
     r"结算|响应|连锁|再次|额外结算|嵌套|依次"),
    ("DynamicX", "动态变量（X / 任意张 / 等量 / 等同于）",
     r"X|任意张|等量|等同于|一半|等于其|等于你"),
)

_DIM_RES = tuple((n, d, re.compile(p)) for n, d, p in DIMENSIONS)


def classify(text: str) -> list[str]:
    """返回该技能文本命中的维度名（可多个）。"""
    hits = [name for name, _desc, rx in _DIM_RES if rx.search(text)]
    return hits or ["Uncategorized"]


def short(text: str, n: int = 60) -> str:
    t = text.replace("\n", " ")
    return t if len(t) <= n else t[: n - 1] + "…"


def main() -> int:
    reg = Registry()
    rep = S.parse_all_skills(reg)
    unsupported = {u.skill_id: u for u in rep.unsupported}
    by_id = {s["skill_id"]: s for s in reg.skills}

    dim_hist: Counter[str] = Counter()
    dim_buckets: dict[str, list[dict]] = defaultdict(list)

    for u in rep.unsupported:
        sk = by_id.get(u.skill_id, {})
        text = sk.get("text", u.raw_text)
        dims = classify(S.normalize_text(text))
        frag_prims = [f.missing_primitive for f in u.fragments]
        rec = {
            "skill_id": u.skill_id,
            "name": sk.get("name"),
            "general": sk.get("source_general"),
            "text": text,
            "dimensions": dims,
            "diagnosed_missing_primitives": sorted(set(frag_prims)),
        }
        for d in dims:
            dim_hist[d] += 1
            dim_buckets[d].append(rec)

    # 每维度最多取 N 条，优先「文本长度适中且信息量高」的样本，保证维度内多样性。
    LIMIT = 12
    samples: dict[str, dict] = {}
    for name, desc, pat in _DIM_RES:
        pool = dim_buckets.get(name, [])
        pool_sorted = sorted(pool, key=lambda r: (abs(len(r["text"]) - 45), r["skill_id"]))
        chosen: list[dict] = []
        seen_general: set[str] = set()
        for r in pool_sorted:  # 先保证不同武将各取一条
            g = r.get("general")
            if g in seen_general:
                continue
            seen_general.add(g)
            chosen.append(r)
            if len(chosen) >= LIMIT:
                break
        for r in pool_sorted:  # 不足则放宽
            if len(chosen) >= LIMIT:
                break
            if r not in chosen:
                chosen.append(r)
        samples[name] = {
            "description": desc,
            "cue_regex": pat.pattern,
            "count": len(pool),
            "examples": chosen,
        }

    payload = {
        "spec": "§24.2 代表性样本（14 个语义维度）",
        "generated_by": "tools/extract_samples.py",
        "total_skills": rep.total,
        "parsed": len(rep.parsed),
        "unsupported": len(rep.unsupported),
        "coverage": round(rep.coverage, 6),
        "dimension_counts": dict(dim_hist.most_common()),
        "dimensions": samples,
        "multi_dimension_note": (
            "一条技能可命中多个维度（14 个维度并非互斥切分）；"
            "维度计数的总和大于 UNSUPPORTED 总数属预期。"),
    }
    OUT.parent.mkdir(parents=True, exist_ok=True)
    OUT.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")

    print(f"UNSUPPORTED {len(rep.unsupported)}｜维度覆盖统计：")
    for d, c in dim_hist.most_common():
        print(f"  {d:<18} {c}")
    print(f"\n样本已写入 {OUT}")
    print(f"维度数 {len(DIMENSIONS)}｜每维度 ≤12 条样例")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
