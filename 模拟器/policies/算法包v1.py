# -*- coding: utf-8 -*-
"""模拟器插件薄壳：导入算法包即可在下拉框选择并驱动对局。"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))   # D:\sgs

from 算法包 import NAME, build  # noqa: E402,F401
