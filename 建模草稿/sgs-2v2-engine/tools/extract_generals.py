# -*- coding: utf-8 -*-
"""从 351 武将手册生成 data/武将统计/generals.json 与 data/skill_ir/skill_templates.json。

严格遵循手册『来源、边界』节与开发文档 §25：
  * 技能原文逐字保留；性别、势力、平台等手册未明确的字段一律 UNKNOWN，不推测；
  * 标记『—』记为不含专属标记，不推断初值；
  * 护甲『技能获得（上限5）』记为 initial_armor=0 并保留原文说明；
  * base_max_hp 与 initial_hp 严格分离（§5.3）；
  * 任何解析失败必须进入 unparsed_entries 并以非零退出码结束。
"""
from __future__ import annotations

import hashlib
import json
import re
import sys
from collections import Counter
from datetime import datetime, timezone, timedelta
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SRC = ROOT / "data" / "source" / "generals-handbook-351.md"
OUT_GENERALS = ROOT / "data" / "generals" / "generals.json"
OUT_SKILLS = ROOT / "data" / "skill_ir" / "skill_templates.json"
SCHEMA_VERSION = "1.0.0"
IR_VERSION = "0.1.0"
TZ = timezone(timedelta(hours=8))

VERSION_PREFIXES = ["SP", "极", "志", "界", "谋", "星", "神"]

RE_ANCHOR = re.compile(r'^<a id="g(\d{3})"></a>$')
RE_HEADING = re.compile(r"^### (\d{3}) (.+)$")
RE_VERSION = re.compile(r"^\*\*版本与来源：\*\*(.+)$")
RE_HPBOX = re.compile(r"^> \*\*体力\*\*\s*(.+?)\s*\u3000\s*\*\*护甲\*\*\s*(.+?)\s*\u3000\s*\*\*标记\*\*\s*(.+?)\s*$")
RE_SKILL = re.compile(r"^- 【(.+?)】\s*(.+)$")
RE_INDEX = re.compile(r"^\| (\d{3}) \| \[(.+?)\]\(#g\d+\) \| (.+?) \| (.+?) \| (.+?) \| (.+?) \|$")
RE_HP_NUM = re.compile(r"^(\d+)\s*/\s*(\d+)")
RE_TAG_SPLIT = re.compile(r"\s*/\s*")
RE_SKILL_ID = re.compile(r"^g\d{3}:[A-Za-z0-9_\u4e00-\u9fa5]+$")


def norm_version_prefix(name: str) -> str:
    for p in VERSION_PREFIXES:
        if name.startswith(p) and len(name) > len(p):
            return p
    return ""


def parse_hp(raw: str) -> tuple[int, int]:
    """『4/4』→ (4,4)；『1/6（开局4血，上限6）』→ (4,6)。

    返回 (initial_hp, base_max_hp)。原文形如 a/b 时 a=开局体力、b=上限。
    """
    m = RE_HP_NUM.match(raw.strip())
    if not m:
        raise ValueError(f"无法解析体力字段：{raw!r}")
    initial, maximum = int(m.group(1)), int(m.group(2))
    # 括号补注可能改写开局体力（如『2/2（开局2血）』一致性检查）
    m2 = re.search(r"开局\s*(\d+)\s*血", raw)
    if m2 and int(m2.group(1)) != initial:
        initial = int(m2.group(1))
    return initial, maximum


def split_tags(raw: str) -> list[str]:
    raw = raw.strip()
    if raw in ("—", "-", "", "无"):
        return []
    return [t.strip() for t in RE_TAG_SPLIT.split(raw) if t.strip()]


def split_marks(raw: str) -> tuple[list[str], str]:
    raw = raw.strip()
    if raw in ("—", "-", "", "无"):
        return [], "源文档未列出专属标记（『—』）；不表示没有限定技/转换状态/次数记录"
    parts = [p.strip() for p in re.split(r"[、,，/]", raw) if p.strip()]
    return parts, ""


def main() -> int:
    text = SRC.read_text(encoding="utf-8")
    lines = text.split("\n")
    source_hash = hashlib.sha256(SRC.read_bytes()).hexdigest()

    # --- 索引表 ---
    index: dict[str, dict] = {}
    for i, ln in enumerate(lines, 1):
        m = RE_INDEX.match(ln)
        if m:
            index[m.group(1)] = {
                "name": m.group(2).strip(),
                "ruleset": m.group(3).strip(),
                "tags_raw": m.group(4).strip(),
                "hp_raw_index": m.group(5).strip(),
                "marks_raw_index": m.group(6).strip(),
                "line": i,
            }

    # --- 条目块定位 ---
    starts: list[tuple[int, str, str]] = []  # (line_idx0, number, name)
    for i, ln in enumerate(lines):
        m = RE_HEADING.match(ln)
        if m and i > 0 and RE_ANCHOR.match(lines[i - 1]):
            starts.append((i, m.group(1), m.group(2).strip()))

    generals: list[dict] = []
    skills: list[dict] = []
    unparsed: list[int] = []
    warnings: list[str] = []
    hp_counter: Counter = Counter()
    armor_counter: Counter = Counter()

    for k, (i0, num, name) in enumerate(starts):
        i1 = starts[k + 1][0] if k + 1 < len(starts) else len(lines)
        block = lines[i0:i1]
        try:
            gid = f"g{num}"
            idx = index.get(num)
            if idx is None:
                raise ValueError("索引表缺少该条目")

            version_line = next((ln for ln in block if RE_VERSION.match(ln)), None)
            if version_line is None:
                raise ValueError("缺少『版本与来源』行")

            hp_raw = armor_raw = marks_raw = None
            for ln in block:
                mm = RE_HPBOX.match(ln)
                if mm:
                    hp_raw, armor_raw, marks_raw = (mm.group(1).strip(),
                                                    mm.group(2).strip(),
                                                    mm.group(3).strip())
                    break
            if hp_raw is None:
                raise ValueError("缺少体力/护甲/标记来源事实行")

            initial_hp, base_max_hp = parse_hp(hp_raw)
            idx_initial, idx_max = parse_hp(idx["hp_raw_index"])
            if (initial_hp, base_max_hp) != (idx_initial, idx_max):
                warnings.append(
                    f"{gid} {name}: 索引体力 {idx['hp_raw_index']} 与条目体力 {hp_raw} 不一致，"
                    f"以条目『来源事实』为准"
                )

            # 护甲
            if re.match(r"^\d+$", armor_raw):
                initial_armor = int(armor_raw)
                armor_note = ""
            else:
                initial_armor = 0
                armor_note = armor_raw
            armor_counter[armor_raw] += 1

            marks, marks_note = split_marks(marks_raw)

            # 技能
            skill_lines = [(j, RE_SKILL.match(lines[j])) for j in range(i0, i1)
                           if RE_SKILL.match(lines[j])]
            if not skill_lines:
                raise ValueError("未解析到任何技能段")
            native_skills = []
            for j, mm in skill_lines:
                sname, stext = mm.group(1).strip(), mm.group(2).strip()
                sid = f"{gid}:{sname}"
                if not RE_SKILL_ID.match(sid):
                    raise ValueError(f"技能名包含未支持字符，无法构造 skill_id：{sid!r}")
                if sid in native_skills:
                    warnings.append(f"{gid} {name}: 重复技能名 {sname}")
                    continue
                native_skills.append(sid)
                skills.append({
                    "skill_id": sid,
                    "version_id": f"{gid}@UNKNOWN",
                    "source_general": gid,
                    "name": sname,
                    "text": stext,
                    "source_line": j + 1,
                    "parsed_ir": None,
                    "ir_status": "NOT_ATTEMPTED",
                })

            hp_counter[f"{initial_hp}/{base_max_hp}"] += 1
            generals.append({
                "general_id": gid,
                "version_id": f"{gid}@UNKNOWN",
                "platform": "UNKNOWN",
                "ruleset": idx["ruleset"],
                "patch_version": None,
                "name": name,
                "version_prefix": norm_version_prefix(name),
                "gender": "UNKNOWN",
                "kingdom": "UNKNOWN",
                "base_max_hp": base_max_hp,
                "initial_hp": initial_hp,
                "initial_armor": initial_armor,
                "armor_note": armor_note,
                "marks": marks,
                "marks_note": marks_note,
                "native_skills": native_skills,
                "candidate_tags": split_tags(idx["tags_raw"]),
                "hp_raw": hp_raw,
                "source_entry": int(num),
            })
        except Exception as exc:  # noqa: BLE001 - 必须记录而不丢弃
            unparsed.append(int(num))
            print(f"[PARSE-FAIL] entry={num} {name} err={exc}", file=sys.stderr)

    if unparsed:
        print(f"ERROR: {len(unparsed)} 个条目解析失败：{unparsed[:40]}", file=sys.stderr)
        return 2
    if len(generals) != 351:
        print(f"ERROR: 解析到 {len(generals)} 个条目，应为 351", file=sys.stderr)
        return 3
    if len(skills) != 701:
        print(f"ERROR: 解析到 {len(skills)} 个技能段，应为 701", file=sys.stderr)
        return 4

    skills_by_source: Counter = Counter(s["source_general"] for s in skills)

    def envelope(payload_core: dict, key: str, items: list, extra: dict) -> dict:
        canonical = json.dumps({**payload_core, key: items}, ensure_ascii=False,
                               sort_keys=True, separators=(",", ":"))
        return {
            "schema_version": SCHEMA_VERSION,
            "generator": {
                "tool": "tools/extract_generals.py",
                "source_file": "data/source/generals-handbook-351.md",
                "source_hash": source_hash,
                "generated_at": datetime.now(TZ).isoformat(timespec="seconds"),
                "content_hash": hashlib.sha256(canonical.encode("utf-8")).hexdigest(),
            },
            **payload_core,
            key: items,
        }, extra

    gen_core = {
        "stats": {
            "entries": len(generals),
            "skills": len(skills),
            "platform_all": "UNKNOWN",
            "gender_all": "UNKNOWN（手册未记录性别，禁止推测）",
            "kingdom_all": "UNKNOWN（手册未记录势力，禁止推测）",
            "hp_distribution": dict(sorted(hp_counter.items(), key=lambda x: -x[1])),
            "armor_field_distribution": dict(armor_counter),
            "with_marks": sum(1 for g in generals if g["marks"]),
            "with_candidate_tags": sum(1 for g in generals if g["candidate_tags"]),
            "skills_per_general": dict(sorted(Counter(skills_by_source.values()).items())),
        },
        "unparsed_entries": [],
    }
    generals_payload, _ = envelope(gen_core, "generals", generals, {})
    skills_payload, _ = envelope(
        {
            "stats": {
                "skills": len(skills),
                "ir_status": {"NOT_ATTEMPTED": len(skills)},
                "note": "parsed_ir 全部为 null：IR 解析在 tools/parse_skill_ir.py 中独立进行，禁止在此处猜测（§24）。",
            }
        },
        "skills", skills, {},
    )

    OUT_GENERALS.parent.mkdir(parents=True, exist_ok=True)
    OUT_SKILLS.parent.mkdir(parents=True, exist_ok=True)
    OUT_GENERALS.write_text(json.dumps(generals_payload, ensure_ascii=False, indent=2) + "\n",
                            encoding="utf-8")
    OUT_SKILLS.write_text(json.dumps(skills_payload, ensure_ascii=False, indent=2) + "\n",
                          encoding="utf-8")

    print(f"OK generals={len(generals)} skills={len(skills)} "
          f"marks={gen_core['stats']['with_marks']} tagged={gen_core['stats']['with_candidate_tags']}")
    print("hp:", gen_core["stats"]["hp_distribution"])
    print("armor:", gen_core["stats"]["armor_field_distribution"])
    if warnings:
        print(f"WARN {len(warnings)}:")
        for w in warnings[:20]:
            print("  -", w)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
