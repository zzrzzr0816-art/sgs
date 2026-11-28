# -*- coding: utf-8 -*-
import os, glob

BASE = r"D:\sgs\武将原始信息\神话"
subs = ["山", "林", "火", "神", "阴", "雷", "风"]
issues = []
total = 0
by_sub = {}

for sub in subs:
    folder = os.path.join(BASE, sub)
    files = sorted(glob.glob(os.path.join(folder, "*.txt")))
    by_sub[sub] = len(files)
    for fp in files:
        total += 1
        with open(fp, "rb") as f:
            raw = f.read()
        name = os.path.splitext(os.path.basename(fp))[0]
        # BOM check
        if raw[:3] != b"\xef\xbb\xbf":
            issues.append("NO BOM: " + fp)
        # CRLF check: no lone LF not preceded by CR
        body = raw[3:]
        if b"\n" in body.replace(b"\r\n", b""):
            issues.append("LF without CR: " + fp)
        text = raw.decode("utf-8-sig")
        lines = text.split("\r\n")
        # first line
        if lines[0] != name:
            issues.append("FIRST LINE != filename: %s -> [%s]" % (fp, lines[0]))
        # skill lines
        skill_lines = [l for l in lines if l.startswith("【")]
        if len(skill_lines) < 1:
            issues.append("NO skill line: " + fp)
        # duplicate skill names
        names = [l.split("】")[0] + "】" for l in skill_lines]
        if len(names) != len(set(names)):
            issues.append("DUP skill: %s -> %s" % (fp, names))

print("By subcategory:", by_sub)
print("TOTAL files:", total)
print("Issues count:", len(issues))
for i in issues:
    print(" -", i)
