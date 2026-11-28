# -*- coding: utf-8 -*-
import os, re, glob

BASE = r"D:\sgs\武将原始信息\限定"
subs = ["SP", "始", "杰", "玄", "竹"]
report = []
total = 0
per_sub = {}
issues = []

for sub in subs:
    d = os.path.join(BASE, sub)
    files = sorted(glob.glob(os.path.join(d, "*.txt")))
    per_sub[sub] = len(files)
    for fp in files:
        total += 1
        with open(fp, "rb") as f:
            raw = f.read()
        # BOM check
        bom_ok = raw[:3] == b"\xef\xbb\xbf"
        # CRLF check: has \r\n and no lone \n not preceded by \r
        text = raw.decode("utf-8-sig")
        crlf_ok = "\r\n" in text
        lone_lf = re.search(rb"(?<!\r)\n", raw)
        # first line
        first = text.split("\r\n")[0]
        fname = os.path.splitext(os.path.basename(fp))[0]
        first_ok = (first == fname)
        # skill lines
        skill_lines = [ln for ln in text.split("\r\n") if ln.startswith("【") and ln.endswith("】") is False and "】 " in ln]
        has_skill = len(skill_lines) >= 1
        # duplicate skill names
        names = re.findall(r"【([^】]+)】", text)
        # only count actual skill lines (【name】 ) not the note mentions; dedupe
        dup = len(names) != len(set(names))
        if not (bom_ok and crlf_ok and first_ok and has_skill and not lone_lf and not dup):
            issues.append((fp, bom_ok, crlf_ok, first_ok, has_skill, bool(lone_lf), dup))

print("per_sub:", per_sub)
print("total:", total)
print("issues:", len(issues))
for i in issues:
    print(i)
