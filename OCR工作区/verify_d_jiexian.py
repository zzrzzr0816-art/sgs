# -*- coding: utf-8 -*-
import os, glob, collections

BASE = r"D:\sgs\武将原始信息\界限"
subs = ["将1界","将2界","将3界","将4界","山界","林界","标界","火界","风界"]
expected = {"将1界":4,"将2界":8,"将3界":4,"将4界":3,"山界":5,"林界":2,"标界":21,"火界":6,"风界":4}

problems = []
total = 0
for sub in subs:
    d = os.path.join(BASE, sub)
    files = sorted(glob.glob(os.path.join(d, "*.txt")))
    print(f"{sub}: {len(files)} (期望{expected[sub]})")
    total += len(files)
    for fp in files:
        name = os.path.splitext(os.path.basename(fp))[0]
        raw = open(fp,"rb").read()
        # BOM
        if not raw.startswith(b"\xef\xbb\xbf"):
            problems.append(f"[无BOM] {fp}")
        # CRLF check: should contain \r\n, and no bare \n without \r
        if b"\r\n" not in raw:
            problems.append(f"[无CRLF] {fp}")
        if b"\n" in raw.replace(b"\r\n", b""):
            problems.append(f"[含裸LF] {fp}")
        text = raw.decode("utf-8-sig")
        lines = text.split("\r\n")
        # strip trailing empty
        while lines and lines[-1]=="":
            lines.pop()
        # first line
        if lines[0] != name:
            problems.append(f"[首行不符] {fp}: 首行={lines[0]!r}")
        # skill lines
        skills = [l for l in lines[1:] if l.startswith("【") and "】" in l]
        if len(skills) < 1:
            problems.append(f"[无技能行] {fp}")
        # duplicate skill names
        sknames = []
        for l in skills:
            sn = l.split("】",1)[0]+"】"
            sknames.append(sn)
        dup = [k for k,v in collections.Counter(sknames).items() if v>1]
        if dup:
            problems.append(f"[重复技能] {fp}: {dup}")

print("TOTAL:", total)
print("PROBLEMS:", len(problems))
for p in problems:
    print(" -", p)
