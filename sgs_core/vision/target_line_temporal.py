"""高帧率时序指向线检测：用“相对稳定背景的瞬态差分”找指向线。

单帧检测在真实 2v2 画面里会被头像/卡框/人物轮廓的直边干扰（颜色无关路径
尤其明显）。指向线本身是**瞬态叠加物**：只在出牌/选目标的一小段时间内出现，
而 UI 直边在多帧里保持静止。因此：

1. 维护一张缓慢更新的背景（只在“没有瞬态差异”的像素上更新）；
2. 当前帧与背景的逐像素差分 → 只保留瞬态结构；
3. 差分掩膜上做直线拟合/霍夫，保留“细长 + 端点一端头像、一端出牌区/手牌区”；
4. 画面大幅变化（换场景/切屏）时整体重置背景，不产生误报。

颜色无关：差分在 BGR 三通道取最大值，不依赖色相。
"""
from __future__ import annotations

import cv2
import numpy as np

from . import target_line as tl

MIN_LENGTH = 90.0
MAX_THICKNESS = 12.0
MIN_AREA = 60
MAX_LINES = 4
SCENE_CHANGE_RATIO = 0.55
# 头像高亮/描边（目标环、选中框）也是瞬态矩形边框；它们不是指向线。
# 当某个头像框的边框带上有足够多的差分像素时，把这些边框像素从线掩膜里剔除。
RING_BAND = 8
RING_SUPPRESS_RATIO = 0.30


class TemporalTargetLineDetector:
    def __init__(self, warmup: int = 4, threshold: int = 24,
                 background_alpha: float = 0.15):
        self.warmup = max(1, int(warmup))
        self.threshold = max(4, int(threshold))
        self.background_alpha = max(0.01, min(0.5, background_alpha))
        self._background = None
        self._frames = 0

    def reset(self):
        self._background = None
        self._frames = 0

    # ---- 差分与背景 ------------------------------------------------------
    def _diff_mask(self, image):
        img = image.astype(np.float32)
        if self._background is None:
            self._background = img.copy()
            self._frames = 1
            return None
        diff = np.abs(img - self._background).max(axis=2)
        changed = diff >= self.threshold
        ratio = float(changed.mean())
        if ratio >= SCENE_CHANGE_RATIO:
            # 换场景：整体重置背景，本帧不产出线（避免把整屏变化当指向线）。
            self._background = img.copy()
            self._frames = 1
            return None
        mask = (changed.astype(np.uint8) * 255)
        static = ~changed
        if np.any(static):
            alpha = self.background_alpha
            self._background[static] = (
                self._background[static] * (1.0 - alpha) + img[static] * alpha)
        self._frames += 1
        mask = cv2.morphologyEx(mask, cv2.MORPH_CLOSE,
                                np.ones((3, 3), np.uint8))
        return self._suppress_portrait_borders(mask)

    @staticmethod
    def _suppress_portrait_borders(mask):
        """剔除头像高亮/选中框的边框带，避免把“目标环”当成指向线。

        高亮边框可能贴着头像框外沿，也可能内缩若干像素（不同皮肤/状态），
        因此在 0/4/8/12/16 像素内缩位置各检查一圈边框带。
        """
        for x1, y1, x2, y2 in tl.PORTRAIT_BOXES.values():
            if x2 - x1 <= 2 * RING_BAND + 8 or y2 - y1 <= 2 * RING_BAND + 8:
                continue
            for inset in (0, 4, 8, 12, 16):
                band = RING_BAND
                bx1, by1 = x1 + inset, y1 + inset
                bx2, by2 = x2 - inset, y2 - inset
                if bx2 - bx1 <= 2 * band + 8 or by2 - by1 <= 2 * band + 8:
                    break
                ring = np.zeros_like(mask)
                ring[by1:by1 + band, bx1:bx2] = 1
                ring[by2 - band:by2, bx1:bx2] = 1
                ring[by1:by2, bx1:bx1 + band] = 1
                ring[by1:by2, bx2 - band:bx2] = 1
                ring = ring.astype(bool)
                area = int(ring.sum())
                if area == 0:
                    continue
                coverage = float((mask[ring] > 0).mean())
                if coverage >= RING_SUPPRESS_RATIO:
                    mask[ring] = 0
        return mask

    # ---- 候选线段 --------------------------------------------------------
    @staticmethod
    def _reject_ui_bars(line):
        """剔除手牌行/底部条这类“整行横线”，它们不是指向线。"""
        x1, y1 = line['from']
        x2, y2 = line['to']
        dx, dy = abs(x2 - x1), abs(y2 - y1)
        if dx >= 300 and dy <= 45:          # 接近整宽的横条（手牌行/底部栏）
            return True
        in_hand = all(tl._in_zone((x, y), tl.HAND_ZONE)
                      for x, y in ((x1, y1), (x2, y2)))
        if in_hand and dy <= 25:            # 手牌区内的横边
            return True
        return False

    def _mask_lines(self, mask):
        if int(mask.sum()) // 255 < MIN_AREA:
            return []
        lines = []
        lines.extend(tl._component_lines(
            mask, min_diagonal=MIN_LENGTH, max_residual=8.0,
            max_thickness=MAX_THICKNESS))
        lines.extend(tl._hough_lines(mask, min_length=MIN_LENGTH,
                                     max_residual=8.0))
        lines = tl._merge_lines(lines)
        return [line for line in lines
                if tl._endpoint_layout_ok(line)
                and not self._reject_ui_bars(line)]

    def detect(self, image):
        """返回本帧瞬态指向线；暖机/场景切换帧返回空列表。"""
        if image is None or getattr(image, 'ndim', 0) != 3:
            return []
        mask = self._diff_mask(image)
        if mask is None or self._frames <= self.warmup:
            return []
        lines = self._mask_lines(mask)
        results = []
        for line in lines:
            length = float(line.get('length') or 0.0)
            confidence = 0.55 + min(0.35, length / 400.0 * 0.35)
            if line.get('hough'):
                confidence -= 0.05
            results.append({'from': list(line['from']),
                            'to': list(line['to']),
                            'length': round(length, 1),
                            'residual': float(line.get('residual') or 0.0),
                            'kind': 'LINE', 'temporal': True,
                            'confidence': round(max(0.0, min(1.0, confidence)), 3)})
        results.sort(key=lambda row: (row['confidence'], row['length']),
                     reverse=True)
        for row in results:
            row.pop('residual', None)
        return results[:MAX_LINES]
