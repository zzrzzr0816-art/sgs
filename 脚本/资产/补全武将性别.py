"""补全武将性别数据（引擎男性/女性目标校验需要 base_state.gender）。

数据来源优先级：
1. 现有模型/历史交付中已带 gender 的模板（evidence: existing_model/history）；
2. 三国杀角色身份（女性角色名单）推断（evidence: curated_roster）；
3. 其余按男性（evidence: default_male）。

写回 .source.json 与 .json 的 base_state.gender，输出报告 规则资产/性别补全报告.json。
"""
from __future__ import annotations

import json
from datetime import datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
MODELS = ROOT / "武将建模"


def load_pool():
    data = json.loads((ROOT / "规则资产" / "小程序武将池.json").read_text(encoding="utf-8"))
    return [g["id"] for g in data["generals"]]


# 三国杀女性角色（按角色名，不含前缀）；用于推断
FEMALE_NAMES = {
    "貂蝉", "大乔", "小乔", "孙尚香", "甄姬", "黄月英", "蔡文姬", "祝融",
    "张春华", "吴国太", "孙鲁班", "步练师", "夏侯氏", "曹节", "伏皇后",
    "何太后", "卞夫人", "糜夫人", "甘夫人", "邹氏", "蔡夫人", "王异",
    "王元姬", "张星彩", "关银屏", "鲍三娘", "马云騄", "花鬘", "郭皇后",
    "潘淑", "诸葛果", "周妃", "徐氏", "董白", "吕玲绮", "曹婴", "曹华",
    "孙鲁育", "孙寒华", "辛宪英", "王荣", "唐姬", "董贵人", "张昌蒲",
    "杨婉", "杨艳", "杨芷", "羊徽瑜", "左棻", "星彩", "银屏", "黄月英",
    "伏寿", "何莲", "曹节", "孙寒华", "王元姬", "张宁", "张琪瑛",
    "赵襄", "关索妻", "花鬘", "鲍三娘", "孙尚香", "甄宓", "蔡琰",
}

PREFIXES = ("界限", "极", "志", "谋", "SP", "星", "神", "标", "限定",
            "神话", "万象", "一将", "传说", "界", "新")


def base_name(display_name: str) -> str:
    name = display_name or ""
    for prefix in sorted(PREFIXES, key=len, reverse=True):
        if name.startswith(prefix) and len(name) > len(prefix):
            name = name[len(prefix):]
    return name


def main():
    pool = load_pool()
    evidence = {}
    # 1) 现有模型（source/runtime）与历史交付中已有的 gender
    for path in list(MODELS.rglob("*.source.json")) + list(
            Path(r"D:\sgs\历史交付").rglob("*.source.json")):
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
        except Exception:
            continue
        tid = data.get("template_id")
        gender = (data.get("base_state") or {}).get("gender")
        if tid and gender in ("male", "female"):
            evidence.setdefault(tid, (gender, "existing_model_or_history"))
    assigned = {}
    for tid in pool:
        if tid in evidence:
            assigned[tid] = evidence[tid]
            continue
        source_path = MODELS / (tid + ".source.json")
        runtime_path = MODELS / (tid + ".json")
        display = tid.split("/")[-1]
        try:
            if source_path.exists():
                display = json.loads(source_path.read_text(encoding="utf-8")).get(
                    "display_name") or display
        except Exception:
            pass
        name = base_name(display)
        if name in FEMALE_NAMES:
            assigned[tid] = ("female", "curated_roster")
        else:
            assigned[tid] = ("male", "default_male")

    changed = []
    for tid, (gender, why) in assigned.items():
        source_path = MODELS / (tid + ".source.json")
        runtime_path = MODELS / (tid + ".json")
        if not source_path.exists():
            continue
        for path in (source_path, runtime_path):
            if not path.exists():
                continue
            data = json.loads(path.read_text(encoding="utf-8"))
            state = data.setdefault("base_state", {})
            if state.get("gender") == gender:
                continue
            state["gender"] = gender
            state.setdefault("gender_evidence", why)
            path.write_text(json.dumps(data, ensure_ascii=False, indent=1) + "\n",
                            encoding="utf-8")
            if path == source_path:
                changed.append({"template_id": tid, "gender": gender,
                                "evidence": why})

    report = {
        "schema": "gender-backfill/1.0",
        "generated_at": datetime.now().isoformat(timespec="seconds"),
        "total": len(assigned),
        "changed": len(changed),
        "counts": {
            "female": sum(1 for g, _ in assigned.values() if g == "female"),
            "male": sum(1 for g, _ in assigned.values() if g == "male"),
            "evidence_existing": sum(1 for _, w in assigned.values()
                                     if w == "existing_model_or_history"),
            "evidence_curated": sum(1 for _, w in assigned.values()
                                    if w == "curated_roster"),
            "evidence_default": sum(1 for _, w in assigned.values()
                                    if w == "default_male"),
        },
        "changed_items": changed,
    }
    out = ROOT / "规则资产" / "性别补全报告.json"
    out.write_text(json.dumps(report, ensure_ascii=False, indent=1), encoding="utf-8")
    print(json.dumps(report["counts"], ensure_ascii=False))
    print("changed:", len(changed), "->", out)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
