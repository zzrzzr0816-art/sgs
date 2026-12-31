# -*- coding: utf-8 -*-
import re, sys
p = sys.argv[1]
src = open(p, encoding='utf-8').read()
bad = 0
for m in re.finditer(r'"([^"\n]*)"', src):
    s = m.group(1)
    if s.count('（') != s.count('）') or s.count('(') != s.count(')') or s.count('「') != s.count('」'):
        print('行%d | %s' % (src[:m.start()].count('\n') + 1, s[:50]))
        bad += 1
print('异常 %d 处' % bad)
