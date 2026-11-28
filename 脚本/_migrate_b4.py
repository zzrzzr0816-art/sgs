"""B4：把 sgs_core 依赖的 屏幕桥接 模块整体迁到 sgs_core/common（依赖闭包）。"""
import re
from pathlib import Path

ROOT = Path(r"D:\sgs"); PKG = ROOT/"屏幕桥接"; CORE = ROOT/"sgs_core"
COMMON = CORE/"common"; COMMON.mkdir(parents=True, exist_ok=True)
(COMMON/"__init__.py").write_text('"""common 层：跨层共享的契约/牌数据/输入工具（B4 迁移）。"""\n', encoding="utf-8")

# 已有 sgs_core 模块名
existing = {}
for d in CORE.iterdir():
    if d.is_dir():
        for f in d.glob("*.py"):
            if f.name != "__init__.py":
                existing[f.stem] = f"sgs_core.{d.name}.{f.stem}"

# 依赖闭包：从 sgs_core 内引用的 屏幕桥接.X
current = set()
for f in CORE.rglob("*.py"):
    text = f.read_text(encoding="utf-8")
    for m in re.finditer(r"from 屏幕桥接\.([A-Za-z_]\w*) import", text):
        current.add(m.group(1))
# 迭代：被收集模块自身的相对依赖
pending = set(current)
while pending:
    mod = pending.pop()
    path = PKG / f"{mod}.py"
    if not path.exists():
        continue
    text = path.read_text(encoding="utf-8")
    for m in re.finditer(r"from \.([A-Za-z_]\w*) import", text):
        dep = m.group(1)
        if dep not in current and (PKG / f"{dep}.py").exists():
            current.add(dep); pending.add(dep)
print("B4 closure:", sorted(current), "count:", len(current))

mapping = dict(existing)
for mod in current:
    mapping[mod] = f"sgs_core.common.{mod}"
# 移动 + 改写
changed = []
for mod in sorted(current):
    src = PKG/f"{mod}.py"; dst = COMMON/f"{mod}.py"
    import subprocess, shutil
    subprocess.run(["git","-C",str(ROOT),"mv",str(src.relative_to(ROOT)),str(dst.relative_to(ROOT))],
                   check=False, capture_output=True)
    if not dst.exists():
        shutil.move(str(src), str(dst))
    text = dst.read_text(encoding="utf-8")
    def repl(m):
        dep = m.group(1)
        if dep in mapping:
            target = mapping[dep]
            if target.startswith("sgs_core.common."):
                return f"from .{dep} import"
            return f"from {target} import"
        return f"from 屏幕桥接.{dep} import"
    text = re.sub(r"from \.([A-Za-z_]\w*) import", repl, text)
    for dep in list(mapping):
        text = text.replace(f"from 屏幕桥接.{dep} import", f"from {mapping[dep]} import")
    text = re.sub(r"Path\(__file__\)\.resolve\(\)\.parents\[1\]", "PROJECT_ROOT", text)
    text = text.replace("Path(__file__).parent.parent", "PROJECT_ROOT")
    if "PROJECT_ROOT" in text and "from sgs_core.paths import" not in text:
        m = re.search(r"^from __future__ import .*\n", text, re.M)
        ins = "from sgs_core.paths import PROJECT_ROOT  # noqa: E402\n"
        pos = m.end() if m else 0
        text = text[:pos] + ins + text[pos:]
    dst.write_text(text, encoding="utf-8")
    (PKG/f"{mod}.py").write_text(
        f'"""兼容 shim：模块对象直接指向 sgs_core.common.{mod}（后续删除本文件）。"""\n'
        f'import sys as _sys, importlib as _importlib\n'
        f'_sys.modules[__name__] = _importlib.import_module(\'sgs_core.common.{mod}\')\n',
        encoding="utf-8")
    changed.append(mod)
print("B4 migrated:", changed)
