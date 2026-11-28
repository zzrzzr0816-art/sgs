"""B1 机械迁移：屏幕桥接/vision 核心模块 → sgs_core/vision，旧路径生成 shim。"""
import re, subprocess, shutil
from pathlib import Path

ROOT = Path(r"D:\sgs")
PKG = ROOT / "屏幕桥接"
CORE = ROOT / "sgs_core"
VISION = CORE / "vision"
MOVED = ["recognition.py", "local_ocr.py", "board.py", "seat_labels.py",
         "target_line.py", "portrait_names.py", "portrait_status.py",
         "skill_buttons.py", "skill_prompts.py"]

CORE.mkdir(exist_ok=True)
VISION.mkdir(parents=True, exist_ok=True)
(CORE / "__init__.py").write_text(
    '"""sgs_core: 长期维护的核心包（分层：vision/state/engine/decision/io/app）。"""\n', encoding="utf-8")
(VISION / "__init__.py").write_text(
    '"""vision 层：画面 → 结构化事实（识别/牌面/座位/技能/目标）。不决定动作。"""\n', encoding="utf-8")

moved_stems = {Path(name).stem for name in MOVED}
compat_shims = []

for name in MOVED:
    src = PKG / name
    dst = VISION / name
    if not src.exists():
        print("skip missing:", name); continue
    subprocess.run(["git", "-C", str(ROOT), "mv", str(src.relative_to(ROOT)), str(dst.relative_to(ROOT))],
                   check=False, capture_output=True)
    if not dst.exists():  # git mv 可能因未跟踪文件失败 → 直接移动
        shutil.move(str(src), str(dst))
    text = dst.read_text(encoding="utf-8")
    def repl(match):
        target = match.group(1)
        if target in moved_stems:
            return f"from .{target} import"
        return f"from 屏幕桥接.{target} import"
    text = re.sub(r"from \\.([A-Za-z_][\\w]*) import", repl, text)
    dst.write_text(text, encoding="utf-8")
    # 旧路径 shim
    shim = PKG / name
    shim.write_text(
        f'"""兼容 shim：实现已迁移到 sgs_core/vision/{name}（后续删除本文件）。"""\n'
        f'from sgs_core.vision.{Path(name).stem} import *  # noqa: F401,F403\n',
        encoding="utf-8")
    compat_shims.append(name)

print("moved:", len(compat_shims), MOVED)
print("shims:", compat_shims)
