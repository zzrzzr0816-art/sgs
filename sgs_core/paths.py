"""项目路径解析（迁移到 sgs_core 后统一入口）。"""
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parents[1]
SCREEN_PKG = PROJECT_ROOT / "屏幕桥接"
PROFILE_DIR = SCREEN_PKG / "profiles" / "wechat_431"
DOCS_DIR = PROJECT_ROOT / "文档资料"
