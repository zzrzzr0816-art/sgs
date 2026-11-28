# -*- coding: utf-8 -*-
import os, re, glob

BASE = r"D:\sgs\武将原始信息\限定"
subs = ["SP", "始", "杰", "玄", "竹"]
real_issues = []
for sub in subs:
    d = os.path.join(BASE, sub)
    for fp in sorted(glob.glob(os.path.join(d, "*.txt"))):
        raw = open(fp, "rb").read()
        text = raw.decode("utf-8-sig")
        lines = text.split("\r\n")
        # skill lines = start with 【 and contain 】 (a real skill line)
        skill_names = [re.match(r"^【([^】]+)】", ln).group(1) for ln in lines if re.match(r"^【[^】]+】", ln)]
        dup = [n for n in set(skill_names) if skill_names.count(n) > 1]
        if dup:
            real_issues.append((fp, dup))
print("real dup skill-name issues:", real_issues)

# sample byte header check + content of one file
p = os.path.join(BASE, "竹", "刘伶.txt")
raw = open(p, "rb").read()
print("刘伶 head bytes:", raw[:6].hex())
print("----")
print(raw.decode("utf-8-sig"))
