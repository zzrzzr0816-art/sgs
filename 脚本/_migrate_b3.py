"""B3 机械迁移：decision/io/app 层 → sgs_core/*，旧路径生成 shim。"""
import re, subprocess, shutil
from pathlib import Path

ROOT = Path(r"D:\sgs"); PKG = ROOT/"屏幕桥接"; CORE = ROOT/"sgs_core"
BATCH = {
  "decision": ["ui_policy.py", "action_plan.py", "action_clicker.py"],
  "io": ["algorithm_feed.py"],
  "app": ["worker.py", "live_runner.py", "live_app.py", "live_capture.py", "live_input.py"],
}
# 全局：已迁移模块 → dotted path
mapping = {}
for pkg_dir in CORE.iterdir():
    if not pkg_dir.is_dir(): continue
    for f in pkg_dir.glob("*.py"):
        if f.name != "__init__.py":
            mapping[f.stem] = f"sgs_core.{pkg_dir.name}.{f.stem}"
for sub, names in BATCH.items():
    d = CORE/sub; d.mkdir(parents=True, exist_ok=True)
    (d/"__init__.py").write_text(f'"""{"decision" if sub=="decision" else "io" if sub=="io" else "app"} 层（B3 迁移）。"""\n', encoding="utf-8")
    for name in names:
        mapping[Path(name).stem] = f"sgs_core.{sub}.{Path(name).stem}"

for sub, names in BATCH.items():
    d = CORE/sub
    for name in names:
        src = PKG/name; dst = d/name
        if not src.exists():
            print("skip missing:", name); continue
        subprocess.run(["git","-C",str(ROOT),"mv",str(src.relative_to(ROOT)),str(dst.relative_to(ROOT))],
                       check=False, capture_output=True)
        if not dst.exists():
            shutil.move(str(src), str(dst))
        text = dst.read_text(encoding="utf-8")
        def repl(m):
            mod = m.group(1)
            if mod in mapping:
                target = mapping[mod]
                if target.startswith(f"sgs_core.{sub}."):
                    return f"from .{mod} import"
                return f"from {target} import"
            return f"from 屏幕桥接.{mod} import"
        text = re.sub(r"from \.([A-Za-z_]\w*) import", repl, text)
        text = re.sub(r"Path\(__file__\)\.resolve\(\)\.parents\[1\]", "PROJECT_ROOT", text)
        if "PROJECT_ROOT" in text and "from sgs_core.paths import" not in text:
            m = re.search(r"^from __future__ import .*\n", text, re.M)
            ins = "from sgs_core.paths import PROJECT_ROOT  # noqa: E402\n"
            pos = m.end() if m else 0
            text = text[:pos] + ins + text[pos:]
        dst.write_text(text, encoding="utf-8")
        (PKG/name).write_text(
            f'"""兼容 shim：实现已迁移到 sgs_core/{sub}/{name}（后续删除本文件）。"""\n'
            f'from sgs_core.{sub}.{Path(name).stem} import *  # noqa: F401,F403\n',
            encoding="utf-8")
print("B3 migrated:", BATCH)
