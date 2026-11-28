# -*- coding: utf-8 -*-
import os, json, re

SHARD_DIR = r"D:\sgs\OCR工作区\shards"
OUT_ROOT = r"D:\sgs\武将原始信息"

# 源(文件夹/文件名) -> 图中实际武将名(=输出txt名) 的已知订正
CORRECT = {
    "曹睿": "曹叡",
    "严睃": "严畯",
    "马云騷": "马云騄",
    "刘怜": "刘伶",
    "某徐晃": "谋徐晃",
}

# 汇总每个分片
shards = ["A_一将","B_万象上","C_万象下","D_界限","E_神话","F_限定非谋","G_限定谋"]
expected = {}   # (series, sub) -> set(output stem)
series_subs = {}
for sh in shards:
    with open(os.path.join(SHARD_DIR, sh + ".json"), encoding="utf-8") as f:
        d = json.load(f)
    s = d["series"]
    series_subs.setdefault(s, [])
    for sub in d["subs"]:
        if sub not in series_subs[s]:
            series_subs[s].append(sub)
        expected.setdefault((s, sub), set())
    for u in d["units"]:
        name = CORRECT.get(u["name"], u["name"])
        expected[(s, u["sub"])].add(name)

MOJI = re.compile(r"(<a href|ï¿½|�|href=|\\u0000|锛|鐢|鐨)")
problems = []
notes = []
total_files = 0
grand_expected = 0

for s, subs in series_subs.items():
    print(f"===== {s} =====")
    s_total = 0
    for sub in subs:
        ddir = os.path.join(OUT_ROOT, s, sub)
        exp = expected[(s, sub)]
        grand_expected += len(exp)
        have = set()
        files = []
        if os.path.isdir(ddir):
            for fn in os.listdir(ddir):
                if fn.lower().endswith(".txt"):
                    files.append(os.path.join(ddir, fn))
                    have.add(os.path.splitext(fn)[0])
        # missing / extra
        missing = exp - have
        extra = have - exp
        if missing:
            problems.append(f"[缺txt] {s}\\{sub}: {sorted(missing)}")
        if extra:
            problems.append(f"[多余txt] {s}\\{sub}: {sorted(extra)}")
        # per-file checks
        for p in sorted(files):
            total_files += 1
            stem = os.path.splitext(os.path.basename(p))[0]
            raw = open(p, "rb").read()
            if not raw.startswith(b"\xef\xbb\xbf"):
                problems.append(f"[无BOM] {p}")
            # CRLF / bare LF
            if b"\n" in raw.replace(b"\r\n", b""):
                problems.append(f"[裸LF] {p}")
            text = raw.decode("utf-8-sig")
            lines = text.split("\r\n")
            # strip a single trailing empty line produced by final CRLF
            while lines and lines[-1] == "":
                lines.pop()
            if not lines or lines[0].strip() != stem:
                problems.append(f"[首行≠文件名] {p} 首行={lines[0] if lines else '(空)'}")
            skill_lines = [ln for ln in lines if ln.startswith("【")]
            if not skill_lines:
                problems.append(f"[无技能行] {p}")
            # duplicate skill-def names (line-start 【name】)
            names = [ln.split("】")[0] + "】" for ln in skill_lines]
            dup = {n for n in names if names.count(n) > 1}
            if dup:
                problems.append(f"[重复技能] {p}: {sorted(dup)}")
            if MOJI.search(text):
                problems.append(f"[疑似乱码] {p}")
            # blank line between name and first skill
            if len(lines) < 3 or lines[1].strip() != "":
                problems.append(f"[缺空行] {p}")
            # gather note lines
            for ln in lines:
                if ln.startswith("（注") or "未显示" in ln or "浮窗" in ln or ln.startswith("（机制说明") or ln.startswith("（技能标签"):
                    notes.append(f"{s}\\{sub}\\{stem}: {ln}")
        s_total += len(files)
        flag = "" if (not missing and not extra and len(files)==len(exp)) else "  <<<"
        print(f"  {sub}: 期望{len(exp)} 实有{len(files)}{flag}")
    print(f"  -- {s} 小计 txt: {s_total}")

print("\n======== 汇总 ========")
print("期望武将总数:", grand_expected, " 实有txt总数:", total_files)
print("\n--- 问题(%d) ---" % len(problems))
for x in problems:
    print(x)
print("\n--- 底注/截断/浮窗注记 (%d) ---" % len(notes))
for x in notes:
    print(x)
