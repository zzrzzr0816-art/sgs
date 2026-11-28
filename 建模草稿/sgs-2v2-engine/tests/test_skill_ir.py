# -*- coding: utf-8 -*-
"""skill_ir 模块自检：§8 / §24 Skill IR 管线、§24.1 自动测试骨架、§24.2 Unsupported。

覆盖开发文档 §8 / §9.9 / §12 / §24 / §24.1 / §24.2 / §25 / §29-8 / §30：
    三重管线（Parser → Schema Validation → Consistency Check）、
    手牌转化 IR（六项保留 / ir_relative / inherit_from_physical / original_* 为 null）、
    龙胆双式不得被单式吞并、来源牌不可安全归一 / 卡名未命中 Registry 一律 Unsupported
    （禁止静默猜测，§25/§30）、Unsupported 报告字段完整性、批量覆盖率与 §25 零错误。

直接运行：python 测试/test_skill_ir.py
"""
from __future__ import annotations

import pathlib
import sys

ROOT = pathlib.Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from sgs2v2 import skill_ir as S  # noqa: E402
from sgs2v2.registry import Registry  # noqa: E402

CHECKS = 0


def check(cond: bool, msg: str) -> None:
    global CHECKS
    CHECKS += 1
    if not cond:
        raise AssertionError(msg)


def first_effect(ir: dict) -> dict:
    return ir["triggers"][0]["effects"][0]


def effect_values(ir: dict) -> list[dict]:
    return [e["value"] for e in ir["triggers"][0]["effects"]]


def find_skill(reg: Registry, name: str) -> dict:
    """按技能名取一条真实语料（用于端到端核对）。"""
    for s in reg.skills:
        if s.get("name") == name:
            return s
    raise AssertionError(f"语料中不存在技能 {name!r}")


def main() -> int:
    reg = Registry()

    # ---------------------------------------------------------------- §24.1 骨架
    check(len(S.TEST_CATEGORIES) == 8, f"§24.1 自动测试应为 8 类，实际 {len(S.TEST_CATEGORIES)}")
    check(set(S.TEST_CATEGORIES) == {
        "CAN_ACTIVATE", "CANNOT_ACTIVATE", "WRONG_PHASE", "USAGE_EXHAUSTED",
        "ILLEGAL_TARGET", "LIFECYCLE_ENDED", "MULTI_TARGET", "NESTED_EVENT",
    }, "§24.1 八类测试类别名称不符")

    # ------------------------------------------------- 手牌转化：单式（§9.9/§12/§29-8）
    res = S.parse_skill("g900:武圣", "你可以将一张红色牌当【杀】使用或打出。",
                        skill_name="武圣", registry=reg)
    check(res.status == "PARSED", f"武圣 应 PARSED，实际 {res.status}: {res.render()}")
    check(res.note.split("｜", 1)[0] == "as_card_use", f"武圣 应命中 as_card_use，实际 {res.note!r}")
    ir = res.ir
    check(ir is not None, "武圣 IR 不为空")
    v = first_effect(ir)["value"]
    check(first_effect(ir)["kind"] == "Transformation", "武圣 应产出 Transformation 原语")
    # §9.9 六项保留，一项不缺
    for key in ("physical_card", "virtual", "original_suit", "original_rank",
                "original_type", "transformation_source"):
        check(key in v, f"武圣 Transformation 缺 §9.9 保留项 {key!r}")
    check(v["ir_relative"] is True, "武圣 应显式 ir_relative=True（IR 期未绑定实体牌）")
    # 花色来源与虚拟牌
    check(v["physical_filter"].get("colors") == ["RED"], f"武圣 来源应为红色，实际 {v['physical_filter']}")
    check(v["virtual"]["virtual_name"] == "杀", "武圣 虚拟牌应为 杀")
    check(v["virtual"]["card_def_id"] == "slash", "武圣 虚拟牌 card_def_id 应经 Registry 解析为 slash")
    check(v["virtual"]["inherit_from_physical"] is True, "武圣 虚拟牌须 inherit_from_physical=True")
    check(v["usage"] == "EITHER_USE_OR_PLAY", f"武圣 usage 应为 EITHER_USE_OR_PLAY，实际 {v.get('usage')}")
    # §25：未知一律显式 null，不得填默认花色/点数/类型
    check(v["original_suit"] is None and v["original_rank"] is None and v["original_type"] is None,
          "武圣 original_suit/rank/type 必须为 null（§25 禁止猜测）")
    check(v["transformation_source"] == "g900:武圣", "武圣 transformation_source 应为技能 ID")

    # ------------------------------------------------- 手牌转化：双式不得被单式吞并
    res = S.parse_skill("g901:龙胆", "你可以将一张【杀】当【闪】、【闪】当【杀】使用或打出。",
                        skill_name="龙胆", registry=reg)
    check(res.status == "PARSED", f"龙胆 应 PARSED: {res.render()}")
    check(res.note.split("｜", 1)[0] == "as_card_dual", f"龙胆 应命中 as_card_dual，实际 {res.note!r}")
    vals = effect_values(res.ir)
    check(len(vals) == 2, f"龙胆 应为 2 个转化原语，实际 {len(vals)}")
    check(vals[0]["virtual"]["card_def_id"] == "dodge", "龙胆 第一式 杀→闪")
    check(vals[1]["virtual"]["card_def_id"] == "slash", "龙胆 第二式 闪→杀")
    check(vals[0]["physical_filter"].get("card_def_ids") == ["slash"], "龙胆 第一式来源应为 slash")
    check(vals[1]["physical_filter"].get("card_def_ids") == ["dodge"], "龙胆 第二式来源应为 dodge")

    # ------------------------------------------------- 区域限定与多张同花色来源
    res = S.parse_skill("g902:倾国", "你可以将一张黑色手牌当【闪】使用或打出。",
                        skill_name="倾国", registry=reg)
    check(res.status == "PARSED", f"倾国 应 PARSED: {res.render()}")
    check(first_effect(res.ir)["value"]["physical_filter"].get("zone") == "HAND",
          "倾国 来源应限定 HAND")

    res = S.parse_skill("g903:乱击", "你可以将两张花色相同的手牌当【万箭齐发】使用。",
                        skill_name="乱击", registry=reg)
    check(res.status == "PARSED", f"乱击 应 PARSED: {res.render()}")
    f = first_effect(res.ir)["value"]["physical_filter"]
    check(f.get("min_count") == 2 and f.get("max_count") == 2, f"乱击 来源应为 2 张，实际 {f}")
    check(f.get("same_suit") is True, "乱击 来源应为花色相同")

    # ------------------------------------------- §24.2 / §25：禁止静默猜测
    # 卡名未命中 Registry → 必须停止（SkillIRError 报告），不得按字面猜 card_def_id
    bad = S.parse_skill("g904:未命中牌", "你可以将一张红色牌当【史前巨兽】使用。", registry=reg)
    check(bad.status == "UNSUPPORTED", "未命中的卡名不得解析成功（§25/§30）")
    check(bad.error is not None, "未命中卡名应输出 §25 错误报告")
    check(bad.error and "Registry" in str(bad.error.expected), "错误应指明须命中 Registry.card_by_name")

    # 来源含多个卡名引用 → UnsupportedFragment，不得任选其一
    multi = S.parse_skill("g905:多来源", "你可以将一张【杀】和一张【闪】当【无懈可击】使用。",
                          registry=reg)
    check(multi.status == "UNSUPPORTED", "多卡名来源不得解析成功")
    check(multi.unsupported is not None and multi.unsupported.fragments,
          "多卡名来源应给出 Unsupported 片段")
    check(any("CardFilter" in f.missing_primitive for f in multi.unsupported.fragments),
          "多卡名来源的缺失原语应说明 CardFilter 归一失败")

    # 未知来源描述（无法安全归一）→ UnsupportedFragment
    weird = S.parse_skill("g906:怪来源", "你可以将一张装备区里的牌当【无中生有】使用。", registry=reg)
    check(weird.status == "UNSUPPORTED", "无法安全归一的来源不得解析成功")

    # ------------------------------------------- §24.2 报告字段完整性
    for r in (multi, weird):
        u = r.unsupported
        check(u is not None, "Unsupported 报告非空")
        check(u.raw_text and u.reason, "Unsupported 报告须含原始技能文本与停止原因")
        rendered = u.render()
        check("Unsupported Rule" in rendered and "影响范围" in rendered,
              "Unsupported 报告须含标题与影响范围")
        check(u.impact, "Unsupported 报告须含影响范围")

    # ------------------------------------------- §24.2 未命中技能的诊断输出
    # 未命中任何解析模式的真实技能：必须给出非空「无法映射部分 / 缺失原语 / 建议扩展」，
    # 且不得产出 IR（禁止静默猜测）。
    xiaoji = find_skill(reg, "枭姬")
    rx = S.parse_skill(xiaoji["skill_id"], xiaoji["text"],
                       skill_name=xiaoji.get("name"), registry=reg)
    check(rx.status == "UNSUPPORTED", "枭姬 当前未命中模式，应 UNSUPPORTED")
    check(rx.ir is None, "未命中技能不得产出 IR（§24.2 禁止静默猜测）")
    ux = rx.unsupported
    check(ux is not None and bool(ux.fragments), "未命中技能必须给出无法映射片段")
    check(all(f.missing_primitive and f.suggested_extension for f in ux.fragments),
          "每个无法映射片段须含缺失原语与建议扩展")
    check(bool(ux.missing_primitives) and bool(ux.suggested_extensions),
          "未命中技能须给出缺失原语清单与建议扩展清单")
    check(any("ZoneMutation" in f.missing_primitive for f in ux.fragments),
          f"枭姬 的摸牌子句应诊断为 ZoneMutation，实际 {[f.missing_primitive for f in ux.fragments]}")
    rxs = ux.render()
    check("无法映射部分" in rxs and "当前缺失原语" in rxs and "建议扩展" in rxs,
          "未命中技能报告须含 §24.2 六项要素")
    check("摸两张牌" in rxs, "未命中技能报告须逐句列出无法映射的原文片段")

    # ================================== 文本层归一：全角/半角宽度（不改语义）
    # 语料为全角标点，模式正则用半角逗号；归一化只统一「同字符的宽度形式」，
    # 必须保留顿号「、」（as_card_dual / cannot_be_target 依赖）与句末「。」。
    check(S.normalize_text("摸牌阶段，你可以多摸一张牌。") == "摸牌阶段,你可以多摸一张牌。",
          "全角逗号应归一为半角，句末句号保留")
    check(S.normalize_text("你可以将一张【杀】当【闪】、【闪】当【杀】使用") 
          == "你可以将一张【杀】当【闪】、【闪】当【杀】使用",
          "顿号「、」不得被归一（as_card_dual 依赖）")
    check(S.normalize_text("若你胜；则：摸牌") == "若你胜;则:摸牌",
          "全角分号/冒号应归一为半角")

    # 仅因标点宽度而失败的真实语料：归一后应命中既有模式（回归保护）
    zhiheng = find_skill(reg, "制衡")
    rz = S.parse_skill(zhiheng["skill_id"], zhiheng["text"],
                       skill_name=zhiheng.get("name"), registry=reg)
    check(rz.status == "PARSED", f"制衡（全角逗号）应 PARSED，实际 {rz.status}: {rz.render()}")
    check(rz.note.split("｜", 1)[0] == "zhiheng", f"制衡 应命中 zhiheng，实际 {rz.note!r}")
    yingzi = find_skill(reg, "英姿")
    ry = S.parse_skill(yingzi["skill_id"], yingzi["text"],
                       skill_name=yingzi.get("name"), registry=reg)
    check(ry.status == "PARSED", f"英姿（全角逗号）应 PARSED，实际 {ry.status}: {ry.render()}")
    check(ry.note.split("｜", 1)[0] == "draw_phase_more", f"英姿 应命中 draw_phase_more，实际 {ry.note!r}")

    # ================================================= 端到端批量解析
    rep = S.parse_all_skills(reg)
    check(rep.total == len(reg.skills), f"批量覆盖技能总数应为 {len(reg.skills)}，实际 {rep.total}")
    check(len(rep.errors) == 0, f"真实语料不应出现 §25 错误，实际 {len(rep.errors)} 条")
    check(len(rep.parsed) + len(rep.unsupported) == rep.total, "PARSED + UNSUPPORTED 应等于总数")

    # §24.2：每条「未命中模式」的 UNSUPPORTED 都必须带非空诊断（不得退化为占位串）
    for u in rep.unsupported:
        if u.reason.startswith("未命中任何已注册解析模式"):
            check(bool(u.fragments), f"{u.skill_id} 未命中须给出无法映射片段（§24.2）")
            check(all(f.missing_primitive and f.suggested_extension for f in u.fragments),
                  f"{u.skill_id} 诊断片段须含缺失原语与建议扩展")

    # 手牌转化模式已在真实语料中命中（回归保护：防止模式被误删/误吞）
    by_pat: dict[str, int] = {}
    for sid in rep.parsed:
        s = reg.skill_by_id[sid]
        r = S.parse_skill(sid, s["text"], skill_name=s.get("name"), registry=reg)
        pat = r.note.split("｜", 1)[0]
        by_pat[pat] = by_pat.get(pat, 0) + 1
    check(by_pat.get("as_card_use", 0) >= 9, f"as_card_use 应≥9，实际 {by_pat.get('as_card_use')}")
    check(by_pat.get("as_card_dual", 0) >= 2, f"as_card_dual 应≥2，实际 {by_pat.get('as_card_dual')}")
    check(by_pat.get("zhiheng", 0) >= 1, f"zhiheng 应≥1，实际 {by_pat.get('zhiheng')}")
    check(by_pat.get("draw_phase_more", 0) >= 2, f"draw_phase_more 应≥2，实际 {by_pat.get('draw_phase_more')}")
    # 覆盖率下界按「绝对条数」断言，避免浮点四舍五入歧义（27/701≈3.85%）
    check(len(rep.parsed) >= 27, f"PARSED 应≥27，实际 {len(rep.parsed)}")
    check(rep.coverage >= 0.038, f"覆盖率应≥3.8%，实际 {rep.coverage:.1%}")

    # 每条 PARSED：三道校验全过 + §24.1 自动测试骨架齐备
    for sid in rep.parsed:
        r = S.parse_skill(sid, reg.skill_by_id[sid]["text"],
                          skill_name=reg.skill_by_id[sid].get("name"), registry=reg)
        check(r.ir is not None, f"{sid} PARSED 必须带 IR")
        S.validate_ir(r.ir)  # 第一道：Schema
        check(S.consistency_check(r.ir) == [], f"{sid} 一致性校验必须通过")
        cases = S.generate_skill_tests(r.ir)
        n_tr = len(r.ir.get("triggers", []))
        check(len(cases) == n_tr * len(S.TEST_CATEGORIES),
              f"{sid} 应生成 {n_tr * 8} 个测试用例，实际 {len(cases)}")
        for c in cases:
            for k in ("test_id", "category", "skill_id", "on_event", "expected", "given"):
                check(k in c, f"{sid} 测试用例缺字段 {k!r}")

    # 每条 UNSUPPORTED：报告可渲染且不静默
    for u in rep.unsupported:
        check(u.reason, f"{u.skill_id} Unsupported 缺停止原因")
        check(u.skill_id and u.raw_text, f"{u.skill_id} Unsupported 缺标识或原文")

    print(f"skill_ir checks passed: {CHECKS}")
    print(f"  覆盖：{rep.summary()}")
    print(f"  模式分布：{by_pat}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
