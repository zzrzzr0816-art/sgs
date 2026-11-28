# -*- coding: utf-8 -*-
import os

old = r"D:\sgs\武将原始信息\一将\将5\曹睿.txt"
new = r"D:\sgs\武将原始信息\一将\将5\曹叡.txt"

with open(old, "r", encoding="utf-8-sig") as f:
    text = f.read()

# 去掉可能的尾部换行，按行处理
lines = text.split("\n")
# 第一行武将名替换
assert lines[0] == "曹睿", "首行不是曹睿，实际=" + repr(lines[0])
lines[0] = "曹叡"
# 还原时保留原本的行结构；CRLF 由 open(newline='\r\n') 处理
body = "\n".join(lines)
if not body.endswith("\n"):
    body += "\n"

with open(new, "w", encoding="utf-8-sig", newline="\r\n") as f:
    f.write(body)

os.remove(old)
print("RENAMED ->", new)
print("OLD EXISTS:", os.path.exists(old))
print("NEW EXISTS:", os.path.exists(new))
