"""公开牌角点缓存（默认关闭的 SGS_PUBLIC_CARDS_CACHE 开关）行为测试。

开关关闭时：行为与原来完全一致（每帧都扫描角点）。
开关打开时：粗粒度像素摘要相同的帧复用上一次角点；画面大变则重新扫描。
"""
from __future__ import annotations

import sys
from pathlib import Path

import cv2
import numpy as np

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from sgs_core.app.worker import PROFILE  # noqa: E402
from sgs_core.common import public_cards  # noqa: E402
from sgs_core.common.public_cards import PublicCardReader  # noqa: E402


def _frame(level=80):
    return np.full((788, 431, 3), level, np.uint8)


def _noisy(image):
    """同粗粒度摘要、但与原图逐像素不等：用来绕过“整帧完全相同”的短路。"""
    noisy = image.copy()
    noisy[300:320, 150:170] = np.clip(
        noisy[300:320, 150:170].astype(np.int16) + 2, 0, 255).astype(np.uint8)
    return noisy


def _gray(image):
    return cv2.cvtColor(image, cv2.COLOR_BGR2GRAY)


def _patch_corners(monkeypatch, enabled):
    calls = []

    def fake(gray):
        calls.append(1)
        return []

    monkeypatch.setattr(public_cards, '_card_corners', fake)
    monkeypatch.setattr(public_cards, 'CORNER_CACHE_ENABLED', enabled)
    return calls


def test_switch_is_off_by_default():
    # 未设置环境变量时必须是关闭状态：默认行为不能变。
    import os

    if os.environ.get('SGS_PUBLIC_CARDS_CACHE'):
        return
    assert public_cards.CORNER_CACHE_ENABLED is False


def test_corners_recomputed_every_frame_when_disabled(monkeypatch):
    calls = _patch_corners(monkeypatch, enabled=False)
    reader = PublicCardReader()
    image = _frame()
    reader.read(image, _gray(image), [], PROFILE)
    reader.read(_noisy(image), _gray(_noisy(image)), [], PROFILE)
    assert len(calls) == 2


def test_corners_reused_when_enabled_and_pixels_unchanged(monkeypatch):
    calls = _patch_corners(monkeypatch, enabled=True)
    reader = PublicCardReader()
    image = _frame()
    reader.read(image, _gray(image), [], PROFILE)
    reader.read(_noisy(image), _gray(_noisy(image)), [], PROFILE)
    assert len(calls) == 1


def test_corners_recomputed_when_scene_changes(monkeypatch):
    calls = _patch_corners(monkeypatch, enabled=True)
    reader = PublicCardReader()
    image = _frame()
    reader.read(image, _gray(image), [], PROFILE)
    darker = _frame(level=20)
    reader.read(darker, _gray(darker), [], PROFILE)
    assert len(calls) == 2


def test_coarse_digest_ignores_small_noise_but_not_scene_change():
    image = _gray(_frame())
    assert public_cards._coarse_digest(image) == \
        public_cards._coarse_digest(_gray(_noisy(_frame())))
    assert public_cards._coarse_digest(image) != \
        public_cards._coarse_digest(_gray(_frame(level=20)))


def test_coarse_digest_notices_a_thin_card_edge():
    """只露出一条 6px 宽的牌边也必须改变摘要，否则会漏掉刚打出的牌。"""
    base = _gray(_frame())
    edge = base.copy()
    edge[300:410, 200:206] = 200
    assert public_cards._coarse_digest(base) != \
        public_cards._coarse_digest(edge)
