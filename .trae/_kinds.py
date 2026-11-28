import glob
import re

for f in sorted(glob.glob('world_model/*.py')):
    s = open(f, encoding='utf8').read()
    kinds = sorted(set(re.findall(r"kind\s*==\s*'([a-z_0-9]+)'", s)))
    kinds += sorted(set(re.findall(r"kind\s*in\s*\(([^)]*)\)", s)))
    if kinds:
        print(f, kinds)
