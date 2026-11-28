"""B5：剩余实验模块 → legacy/screen（冻结），旧路径保留 alias shim。"""
import re, subprocess, shutil
from pathlib import Path
ROOT = Path(r"D:\sgs"); PKG = ROOT/"屏幕桥接"; CORE = ROOT/"sgs_core"; LEGACY = ROOT/"legacy"/"screen"
LEGACY.mkdir(parents=True, exist_ok=True)
(ROOT/"legacy"/"__init__.py").write_text('"""legacy: 冻结的旧实验代码（不参与核心运行）。"""\n', encoding="utf-8")
(LEGACY/"__init__.py").write_text('"""已冻结的旧屏幕层模块（保留 import 兼容）。"""\n', encoding="utf-8")

existing = {}
for d in CORE.iterdir():
    if d.is_dir():
        for f in d.glob("*.py"):
            if f.name != "__init__.py":
                existing[f.stem] = f"sgs_core.{d.name}.{f.stem}"

to_move = [p for p in PKG.glob("*.py") if p.name not in ("__init__.py", "__main__.py")
           and "兼容 shim" not in p.read_text(encoding="utf-8")]
mapping = dict(existing)
for p in to_move:
    mapping[p.stem] = f"legacy.screen.{p.stem}"

for p in to_move:
    dst = LEGACY/p.name
    subprocess.run(["git","-C",str(ROOT),"mv",str(p.relative_to(ROOT)),str(dst.relative_to(ROOT))],
                   check=False, capture_output=True)
    if not dst.exists():
        shutil.move(str(p), str(dst))

for p in LEGACY.glob("*.py"):
    if p.name == "__init__.py": continue
    text = p.read_text(encoding="utf-8")
    def repl(m):
        dep = m.group(1)
        if dep in mapping:
            target = mapping[dep]
            if target.startswith("legacy.screen."):
                return f"from .{dep} import"
            return f"from {target} import"
        return m.group(0)
    text = re.sub(r"from \.([A-Za-z_]\w*) import", repl, text)
    for stem, dotted in mapping.items():
        text = text.replace(f"from 屏幕桥接.{stem} import", f"from {dotted} import")
    text = re.sub(r"Path\(__file__\)\.resolve\(\)\.parents\[1\]", "PROJECT_ROOT", text)
    if "PROJECT_ROOT" in text and "from sgs_core.paths import" not in text:
        m = re.search(r"^from __future__ import .*\n", text, re.M)
        ins = "from sgs_core.paths import PROJECT_ROOT  # noqa: E402\n"
        pos = m.end() if m else 0
        text = text[:pos] + ins + text[pos:]
    p.write_text(text, encoding="utf-8")
    stem = p.stem
    (PKG/p.name).write_text(
        f'"""兼容 shim：模块对象直接指向 legacy.screen.{stem}（冻结代码）。"""\n'
        f'import sys as _sys, importlib as _importlib\n'
        f'_sys.modules[__name__] = _importlib.import_module(\'legacy.screen.{stem}\')\n',
        encoding="utf-8")
print("B5 legacy moved:", len(to_move))
