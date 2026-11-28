# -*- coding: utf-8 -*-
import os, re, glob

base = r"D:\sgs\武将原始信息\万象"
subs = ["乾", "兑", "坎", "坤"]
problems = []
counts = {}
all_files = []

for sub in subs:
    d = os.path.join(base, sub)
    files = sorted(glob.glob(os.path.join(d, "*.txt")))
    counts[sub] = len(files)
    for fp in files:
        all_files.append(fp)
        name = os.path.splitext(os.path.basename(fp))[0]
        raw = open(fp, "rb").read()
        # BOM check
        if not raw.startswith(b"\xef\xbb\xbf"):
            problems.append((fp, "NO_BOM"))
        # CRLF check: should contain \r\n and no lone \n
        if b"\r\n" not in raw:
            problems.append((fp, "NO_CRLF"))
        if re.search(rb"(?<!\r)\n", raw):
            problems.append((fp, "LF_WITHOUT_CR"))
        text = raw.decode("utf-8-sig")
        lines = text.split("\r\n")
        # first non-empty line = name
        first = lines[0]
        if first != name:
            problems.append((fp, "FIRST_LINE_MISMATCH", first, name))
        # skill lines
        skill_lines = [l for l in lines if l.startswith("【") and "】" in l]
        if not skill_lines:
            problems.append((fp, "NO_SKILL"))
        # duplicate skill names
        skills = [l.split("】")[0] + "】" for l in skill_lines]
        seen = set()
        for s in skills:
            if s in seen:
                problems.append((fp, "DUP_SKILL", s))
            seen.add(s)

print("COUNTS:", counts, "TOTAL:", sum(counts.values()))
print("PROBLEMS:")
for p in problems:
    print("  ", p)
if not problems:
    print("  (none)")

# spot print two files
for fp in [os.path.join(base, r"乾\关索.txt"), os.path.join(base, r"坤\马云騄.txt")]:
    print("==== ", fp)
    print(open(fp, encoding="utf-8-sig").read())
