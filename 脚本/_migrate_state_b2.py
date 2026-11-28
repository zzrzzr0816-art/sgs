"""B2 机械迁移：state 层 → sgs_core/state，旧路径生成 shim。"""
import re, subprocess, shutil
from pathlib import Path

ROOT = Path(r"D:\sgs"); PKG = ROOT/"屏幕桥接"
CORE = ROOT/"sgs_core"; STATE = CORE/"state"
MOVED = ["stable_state.py", "world_session.py", "world_constraints.py",
         "event_assembler.py", "situation.py", "skill_events.py", "card_flow.py"]
moved_stems = {Path(n).stem for n in MOVED}

STATE.mkdir(parents=True, exist_ok=True)
(STATE/"__init__.py").write_text(
    '"""state 层：结构化事实 → 稳定局面/日志/约束。不决定动作。"""\n', encoding="utf-8")

for name in MOVED:
    src = PKG/name; dst = STATE/name
    if not src.exists():
        print("skip missing:", name); continue
    subprocess.run(["git","-C",str(ROOT),"mv",str(src.relative_to(ROOT)),str(dst.relative_to(ROOT))],
                   check=False, capture_output=True)
    if not dst.exists():
        shutil.move(str(src), str(dst))
    text = dst.read_text(encoding="utf-8")
    def repl(m):
        mod = m.group(1)
        if mod in moved_stems:
            return f"from .{mod} import"
        return f"from 屏幕桥接.{mod} import"
    text = re.sub(r"from \.([A-Za-z_]\w*) import", repl, text)
    # 路径解析：parents[1] → 项目根 helper
    text = re.sub(r"Path\(__file__\)\.resolve\(\)\.parents\[1\]", "PROJECT_ROOT", text)
    if "PROJECT_ROOT" in text and "from sgs_core.paths import" not in text:
        m = re.search(r"^from __future__ import .*\n", text, re.M)
        ins = "from sgs_core.paths import PROJECT_ROOT  # noqa: E402\n"
        pos = m.end() if m else 0
        text = text[:pos] + ins + text[pos:]
    dst.write_text(text, encoding="utf-8")
    (PKG/name).write_text(
        f'"""兼容 shim：实现已迁移到 sgs_core/state/{name}（后续删除本文件）。"""\n'
        f'from sgs_core.state.{Path(name).stem} import *  # noqa: F401,F403\n',
        encoding="utf-8")
print("state migrated:", MOVED)
