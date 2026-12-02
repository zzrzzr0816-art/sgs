"""识别出牌指向线与目标高亮。

画面上“指向谁”的证据有两类：

* 指向线：连接“打出的牌”和“目标头像”的细长直线。配色不止一种——淡粉紫、
  偏红箭头，以及淡金色/米色的细线（旧实现只筛红/粉，金字线与金色箭头全部
  漏检）。这里按颜色族分别筛候选像素，再用“细长 + 直线拟合残差小 + 不是
  固定文字带里的水平条”过滤，最后给出两端、长度、颜色与置信度。
* 目标环/高亮：被选中（或正在响应）的座位头像会带一圈彩色描边（青、红、
  金三种）。描边只说明“画面在强调这个座位”，不等于“这张牌打向它”，因此
  返回时标成 ``kind='RING'`` 且置信度较低；上层只在没有别的证据、且能唯一
  对应座位时才可以用它，且必须写“推断”。

接口保持兼容：``read_target_lines(image)`` 返回线段列表（每项含
``from/to/length``），并附带 ``kind``。RING 项没有 ``from/to``，仍带
``center``，只由需要它的调用方读取。``read_target_signals(image)`` 返回
``{'lines': [...], 'rings': [...]}`` 便于测试与统计。
"""
from __future__ import annotations

import cv2
import numpy as np

# 旧的两族颜色：偏红箭头（H<12 或 H>168）与淡紫红细线。
RED_LOW = 12
PINK_HIGH = 168
MIN_SATURATION = 110
MIN_VALUE = 120
MIN_DIAGONAL = 100.0
MIN_AREA = 60
MAX_THICKNESS = 14.0
MAX_RESIDUAL = 7.0
TEXT_BANDS = ((268, 312), (455, 505), (558, 608), (762, 788))
HORIZONTAL_TOLERANCE = 12

# 金色/米色细线：出牌指向线在部分牌/皮肤下是淡金色（H 12~40、V 偏低）。
# 门槛比红/粉更严：界面里大量金色描边/横条都是金色，必须靠“细 + 高对比 +
# 端点落在牌区/头像区”才能区分（见 _contrast_ok）。
GOLD_HUE = (12, 40)
GOLD_MIN_SAT = 90
GOLD_MAX_SAT = 200
GOLD_MIN_VALUE = 175
GOLD_MIN_DIAGONAL = 90.0
GOLD_MAX_RESIDUAL = 6.0
GOLD_MAX_THICKNESS = 8.0
# 指向线一端应在“打出的牌”中心区域附近，另一端在头像区；用于排除文字条/
# 卡框/血条等长直边。
CARD_ZONE = (95, 300, 340, 560)      # x1,y1,x2,y2（牌飞向目标前停在中央）
HAND_ZONE = (0, 620, 431, 788)       # 手牌区：指向线也可能从手牌出发
PORTRAIT_ZONES = ((140, 60, 300, 290), (0, 260, 145, 490),
                  (290, 260, 431, 490), (290, 540, 431, 788))

# 颜色无关的指向线检测：指向线在不同牌/皮下有红、粉、金、青、白等多种颜色，
# 不能用色相作为特征。只利用“细长 + 亮/饱和高于周围”的通用属性：
# TopHat 形态学提取比局部背景更亮/更饱和的细结构，再做直线拟合与端点布局过滤。
AGNOSTIC_TOPHAT_GRAY = 14
AGNOSTIC_TOPHAT_SAT = 28
AGNOSTIC_MIN_LENGTH = 90.0
AGNOSTIC_MAX_RESIDUAL = 8.0
AGNOSTIC_MAX_THICKNESS = 12.0
AGNOSTIC_MAX_GAP = 16

# 头像描边（目标环）检测：四个座位头像的固定矩形（431x788 布局）。
PORTRAIT_BOXES = {
    'TOP': (150, 70, 285, 285),
    'LEFT': (0, 280, 140, 480),
    'RIGHT': (295, 280, 431, 480),
    'SELF': (295, 555, 431, 788),
}
RING_BAND = 7              # 描边宽度（像素）
RING_MIN_FRACTION = 0.55   # 边框带上同色像素占比
RING_COLORS = {
    'cyan': lambda hsv: ((hsv[:, :, 0] >= 78) & (hsv[:, :, 0] <= 105)
                         & (hsv[:, :, 1] > 110) & (hsv[:, :, 2] > 140)),
    'red': lambda hsv: (((hsv[:, :, 0] < 12) | (hsv[:, :, 0] > 168))
                        & (hsv[:, :, 1] > 120) & (hsv[:, :, 2] > 120)),
    'gold': lambda hsv: ((hsv[:, :, 0] >= 12) & (hsv[:, :, 0] <= 40)
                         & (hsv[:, :, 1] > 120) & (hsv[:, :, 2] > 170)),
}


def _dist(a, b):
    return ((a[0] - b[0]) ** 2 + (a[1] - b[1]) ** 2) ** .5


def _pink_mask(image):
    hsv = cv2.cvtColor(image, cv2.COLOR_BGR2HSV)
    hue, saturation, value = hsv[:, :, 0], hsv[:, :, 1], hsv[:, :, 2]
    pink = (((hue < RED_LOW) | (hue > PINK_HIGH))
            & (saturation > MIN_SATURATION) & (value > MIN_VALUE))
    blue, green, red = (image[:, :, 0].astype(int),
                        image[:, :, 1].astype(int),
                        image[:, :, 2].astype(int))
    mauve = (red > 125) & (red - blue > 35) & (green > 80) & (blue < 150)
    return (pink | mauve).astype(np.uint8)


def _gold_mask(image):
    hsv = cv2.cvtColor(image, cv2.COLOR_BGR2HSV)
    hue, saturation, value = hsv[:, :, 0], hsv[:, :, 1], hsv[:, :, 2]
    gold = ((hue >= GOLD_HUE[0]) & (hue <= GOLD_HUE[1])
            & (saturation > GOLD_MIN_SAT) & (value > GOLD_MIN_VALUE))
    return gold.astype(np.uint8)


def _is_text_band(middle_y):
    return any(low <= middle_y <= high for low, high in TEXT_BANDS)


def _in_zone(point, zone):
    x1, y1, x2, y2 = zone
    return x1 <= point[0] <= x2 and y1 <= point[1] <= y2


def _endpoint_layout_ok(line):
    """指向线的端点布局：一端在头像区，另一端在“打出的牌/手牌”区。

    这条约束把卡框、血条、金色横条这类同样细长的 UI 直边排除掉；真实指向线
    正是从中央的牌（或手牌）连到头像。两端都落在头像区的线是头像描边/人物
    轮廓，不是指向线。
    """
    start, end = line['from'], line['to']

    def zone_of(point):
        for index, zone in enumerate(PORTRAIT_ZONES):
            if _in_zone(point, zone):
                return ('PORTRAIT', index)
        if _in_zone(point, CARD_ZONE):
            return ('CARD', None)
        if _in_zone(point, HAND_ZONE):
            return ('HAND', None)
        return (None, None)

    start_zone, start_index = zone_of(start)
    end_zone, end_index = zone_of(end)
    if start_zone == 'PORTRAIT' and end_zone == 'PORTRAIT':
        return False
    if start_zone == 'PORTRAIT':
        return end_zone in ('CARD', 'HAND')
    if end_zone == 'PORTRAIT':
        return start_zone in ('CARD', 'HAND')
    return False


def _contrast_ok(image, line, *, min_ratio=0.55, min_delta=22):
    """沿线采样：线芯比两侧更亮才算“画上去的线”，而不是卡面/描边的直边。"""
    if image is None or image.ndim != 3:
        return True
    gray = cv2.cvtColor(image, cv2.COLOR_BGR2GRAY).astype(int)
    x1, y1 = line['from']
    x2, y2 = line['to']
    length = max(1.0, _dist(line['from'], line['to']))
    nx, ny = -(y2 - y1) / length, (x2 - x1) / length
    height, width = gray.shape
    hits = 0
    samples = 18
    for index in range(samples):
        t = 0.12 + 0.76 * index / max(1, samples - 1)
        x = int(round(x1 + (x2 - x1) * t))
        y = int(round(y1 + (y2 - y1) * t))
        profile = []
        for offset in (-4, -2, 0, 2, 4):
            sx = int(round(x + nx * offset))
            sy = int(round(y + ny * offset))
            if 0 <= sx < width and 0 <= sy < height:
                profile.append(gray[sy, sx])
        if len(profile) < 5:
            continue
        center = max(profile[1:4])
        sides = (profile[0] + profile[-1]) / 2
        if center - sides >= min_delta:
            hits += 1
    return hits / samples >= min_ratio


def _keep_line(image, line):
    if not _endpoint_layout_ok(line):
        return False
    return _contrast_ok(image, line)


def _component_lines(mask, *, min_diagonal, max_residual, max_thickness=MAX_THICKNESS):
    """现有连通域 + 直线拟合路径（对完整连续线最稳）。"""
    if int(mask.sum()) < MIN_AREA:
        return []
    closed = cv2.morphologyEx(mask, cv2.MORPH_CLOSE, np.ones((3, 3), np.uint8))
    count, labels, stats, _centers = cv2.connectedComponentsWithStats(closed, 8)
    lines = []
    for index in range(1, count):
        x, y, width, height, area = stats[index]
        diagonal = (float(width) ** 2 + float(height) ** 2) ** .5
        if diagonal < min_diagonal or area < MIN_AREA:
            continue
        if area / diagonal > max_thickness:
            continue
        ys, xs = np.nonzero(labels[y:y + height, x:x + width] == index)
        points = np.column_stack((xs + x, ys + y)).astype(np.float32)
        if len(points) < 8:
            continue
        vx, vy, cx, cy = cv2.fitLine(points, cv2.DIST_L2, 0, 0.01, 0.01).ravel()
        residual = np.abs((points[:, 0] - cx) * (-vy)
                          + (points[:, 1] - cy) * vx)
        if float(np.percentile(residual, 90)) > max_residual:
            continue
        projection = (points[:, 0] - cx) * vx + (points[:, 1] - cy) * vy
        head = points[int(projection.argmin())]
        tail = points[int(projection.argmax())]
        start = [int(head[0]), int(head[1])]
        end = [int(tail[0]), int(tail[1])]
        length = _dist(start, end)
        if length < min_diagonal:
            continue
        if (abs(end[1] - start[1]) <= HORIZONTAL_TOLERANCE
                and _is_text_band((start[1] + end[1]) / 2)):
            continue
        lines.append({'from': start, 'to': end, 'length': length,
                      'residual': float(np.percentile(residual, 90))})
    return lines


def _hough_lines(mask, *, min_length, max_residual):
    """Hough 兜底：断续/半透明/被牌面切断的指向线，连通域会碎成几段。"""
    if int(mask.sum()) < MIN_AREA:
        return []
    segments = cv2.HoughLinesP(mask, 1, np.pi / 180, threshold=25,
                               minLineLength=int(min_length * 0.55),
                               maxLineGap=18)
    if segments is None:
        return []
    lines = []
    for x1, y1, x2, y2 in segments[:, 0]:
        start, end = [int(x1), int(y1)], [int(x2), int(y2)]
        length = _dist(start, end)
        if length < min_length:
            continue
        if (abs(end[1] - start[1]) <= HORIZONTAL_TOLERANCE
                and _is_text_band((start[1] + end[1]) / 2)):
            continue
        # 用线段附近的掩膜像素核对“是否细而直”，避免把牌面斜边当指向线。
        xs = np.linspace(start[0], end[0], 24).astype(int)
        ys = np.linspace(start[1], end[1], 24).astype(int)
        band = np.zeros((3, 3), np.uint8)
        hits = 0
        height, width = mask.shape
        for x, y in zip(xs, ys):
            x0, x1 = max(0, x - 2), min(width, x + 3)
            y0, y1 = max(0, y - 2), min(height, y + 3)
            if mask[y0:y1, x0:x1].any():
                hits += 1
        if hits < 16:
            continue
        lines.append({'from': start, 'to': end, 'length': length,
                      'residual': 0.0, 'hough': True})
    return lines


def _merge_lines(lines):
    """同一方向上重叠的 Hough 碎段合并成一条，并去重。"""
    merged = []
    for line in sorted(lines, key=lambda row: row['length'], reverse=True):
        duplicate = False
        for kept in merged:
            ends = [(line['from'], kept['from']), (line['to'], kept['to'])]
            reverse = [(line['from'], kept['to']), (line['to'], kept['from'])]
            if all(_dist(a, b) <= 12 for a, b in ends) or \
                    all(_dist(a, b) <= 12 for a, b in reverse):
                duplicate = True
                if line.get('agnostic'):
                    kept['agnostic'] = True
                break
        if not duplicate:
            merged.append(line)
    return merged


def _confidence(line, *, max_residual):
    length = max(1.0, float(line.get('length') or 0))
    residual = float(line.get('residual') or 0)
    score = 0.55 + min(0.30, length / 400.0 * 0.30)
    score -= min(0.25, residual / max_residual * 0.25)
    if line.get('hough'):
        score -= 0.05
    return round(max(0.0, min(1.0, score)), 3)


def _agnostic_mask(image):
    """颜色无关的“细亮/细饱和”结构掩膜：指向线不依赖色相。

    TopHat 只保留比局部背景更亮（灰度）或更饱和（饱和度）的细结构；
    灰蓝色底板、头像渐变、牌面大块色面都会被抑制。该掩膜同时覆盖
    红/粉/金/青/白等任何颜色的指向线，供直线拟合使用。
    """
    gray = cv2.cvtColor(image, cv2.COLOR_BGR2GRAY)
    hsv = cv2.cvtColor(image, cv2.COLOR_BGR2HSV)
    kernel = np.ones((5, 5), np.uint8)
    gray_hat = cv2.morphologyEx(gray, cv2.MORPH_TOPHAT, kernel)
    sat_hat = cv2.morphologyEx(hsv[:, :, 1], cv2.MORPH_TOPHAT, kernel)
    mask = ((gray_hat >= AGNOSTIC_TOPHAT_GRAY)
            | (sat_hat >= AGNOSTIC_TOPHAT_SAT)).astype(np.uint8) * 255
    return cv2.morphologyEx(mask, cv2.MORPH_CLOSE, np.ones((3, 3), np.uint8))


def _agnostic_contrast_ok(image, line, *, min_ratio=0.55,
                          min_gray_delta=16, min_sat_delta=22):
    """颜色无关对比度：线芯比两侧“更亮”或“更饱和”都算画上去的线。

    仅靠灰度会把深色/同亮度的彩色指向线漏掉（例如深红、深紫、亮青），
    所以这里同时比较饱和度差。不使用色相，颜色种类不影响判定。
    """
    if image is None or image.ndim != 3:
        return True
    gray = cv2.cvtColor(image, cv2.COLOR_BGR2GRAY).astype(int)
    sat = cv2.cvtColor(image, cv2.COLOR_BGR2HSV)[:, :, 1].astype(int)
    x1, y1 = line['from']
    x2, y2 = line['to']
    length = max(1.0, _dist(line['from'], line['to']))
    nx, ny = -(y2 - y1) / length, (x2 - x1) / length
    height, width = gray.shape
    hits = 0
    samples = 18
    for index in range(samples):
        t = 0.12 + 0.76 * index / max(1, samples - 1)
        x = int(round(x1 + (x2 - x1) * t))
        y = int(round(y1 + (y2 - y1) * t))
        gray_profile, sat_profile = [], []
        for offset in (-4, -2, 0, 2, 4):
            sx = int(round(x + nx * offset))
            sy = int(round(y + ny * offset))
            if 0 <= sx < width and 0 <= sy < height:
                gray_profile.append(gray[sy, sx])
                sat_profile.append(sat[sy, sx])
        if len(gray_profile) < 5:
            continue
        gray_center = max(gray_profile[1:4])
        gray_sides = (gray_profile[0] + gray_profile[-1]) / 2
        sat_center = max(sat_profile[1:4])
        sat_sides = (sat_profile[0] + sat_profile[-1]) / 2
        if (gray_center - gray_sides >= min_gray_delta
                or sat_center - sat_sides >= min_sat_delta):
            hits += 1
    return hits / samples >= min_ratio


def _agnostic_lines(image):
    """颜色无关路径：掩膜 → 连通域/霍夫直线 → 端点布局 + 对比度过滤。"""
    mask = _agnostic_mask(image)
    if int(mask.sum()) // 255 < MIN_AREA:
        return []
    lines = []
    lines.extend(_component_lines(mask, min_diagonal=AGNOSTIC_MIN_LENGTH,
                                  max_residual=AGNOSTIC_MAX_RESIDUAL,
                                  max_thickness=AGNOSTIC_MAX_THICKNESS))
    lines.extend(_hough_lines(mask, min_length=AGNOSTIC_MIN_LENGTH,
                              max_residual=AGNOSTIC_MAX_RESIDUAL))
    lines = _merge_lines(lines)
    kept = [line for line in lines
            if _endpoint_layout_ok(line)
            and _agnostic_contrast_ok(image, line)]
    for line in kept:
        line['agnostic'] = True
    return kept


def read_target_lines(image, *, include_rings=True):
    """返回画面中的指向线（最多 6 条，按置信度降序）。

    当 ``include_rings`` 为真时，尾部追加 ``kind='RING'`` 的头像描边候选
    （没有 ``from/to``，带 ``center``/``color``/``confidence``），供上层在
    没有线段证据时做“低置信推断”。
    """
    if image is None or image.ndim != 3:
        return []
    signals = read_target_signals(image, include_rings=include_rings)
    return signals['lines'] + signals['rings']


def read_target_rings(image):
    """只读头像描边（目标/响应高亮），不重算整条指向线。

    worker 每帧已经用 ``TargetLineDetector`` 算过 lines；再为了 rings 跑一遍
    完整的 ``read_target_signals`` 等于白烧 70ms，所以单独暴露这个入口。
    """
    if image is None or getattr(image, 'ndim', 0) != 3:
        return []
    return _portrait_rings(image)


def read_target_signals(image, *, include_rings=True):
    if image is None or image.ndim != 3:
        return {'lines': [], 'rings': []}
    lines = []
    pink = _pink_mask(image)
    lines.extend(_component_lines(pink, min_diagonal=MIN_DIAGONAL,
                                  max_residual=MAX_RESIDUAL))
    lines.extend(_hough_lines(pink, min_length=MIN_DIAGONAL,
                              max_residual=MAX_RESIDUAL))
    gold = _gold_mask(image)
    lines.extend(_component_lines(gold, min_diagonal=GOLD_MIN_DIAGONAL,
                                  max_residual=GOLD_MAX_RESIDUAL))
    lines.extend(_hough_lines(gold, min_length=GOLD_MIN_DIAGONAL,
                              max_residual=GOLD_MAX_RESIDUAL))
    color_lines = _merge_lines(lines)
    color_lines = [line for line in color_lines if _keep_line(image, line)]
    # 颜色无关路径：覆盖红/粉/金以外的所有指向线颜色。单独过滤后再合并，
    # 避免与颜色路径的重复线段合并时丢失“颜色无关”标记。
    lines = _merge_lines(color_lines + _agnostic_lines(image))
    lines = [line for line in lines
             if (_agnostic_contrast_ok(image, line) if line.get('agnostic')
                 else _keep_line(image, line))]
    lines = [line for line in lines
             if (_agnostic_contrast_ok(image, line) if line.get('agnostic')
                 else _keep_line(image, line))]
    for line in lines:
        line['kind'] = 'LINE'
        line['confidence'] = _confidence(line, max_residual=MAX_RESIDUAL)
        line['length'] = round(float(line['length']), 1)
        line.pop('residual', None)
        line.pop('hough', None)
    lines.sort(key=lambda row: (row['confidence'], row['length']), reverse=True)
    rings = _portrait_rings(image) if include_rings else []
    return {'lines': lines[:6], 'rings': rings}


def _portrait_rings(image):
    """头像描边（目标/响应高亮）检测：只给“画面正在强调哪个座位”。"""
    hsv = cv2.cvtColor(image, cv2.COLOR_BGR2HSV)
    rings = []
    for seat, (x1, y1, x2, y2) in PORTRAIT_BOXES.items():
        crop = hsv[max(0, y1):y2, max(0, x1):x2]
        if crop.size == 0:
            continue
        height, width = crop.shape[:2]
        band = RING_BAND
        if height <= 2 * band + 10 or width <= 2 * band + 10:
            continue
        for color, selector in RING_COLORS.items():
            mask = selector(crop)
            edges = np.concatenate([
                mask[:band, :].ravel(), mask[-band:, :].ravel(),
                mask[:, :band].ravel(), mask[:, -band:].ravel()])
            fraction = float(edges.mean()) if edges.size else 0.0
            if fraction < RING_MIN_FRACTION:
                continue
            rings.append({'kind': 'RING', 'seat': seat, 'color': color,
                          'center': [int((x1 + x2) / 2), int((y1 + y2) / 2)],
                          'fraction': round(fraction, 3),
                          'confidence': round(min(0.6, 0.3 + fraction * 0.3), 3)})
            break
    rings.sort(key=lambda row: row['confidence'], reverse=True)
    return rings[:2]

# ---- 目标“已选中”证据（task-33） ------------------------------------
# 实机选中目标后：目标头像出现金色圆角描边（顶部/底部横边最明显），
# 同时绘制红色候选标记与指向线。只保留“可核实、能唯一归属座位”的证据。
PORTRAIT_CENTERS = {'TOP': (218, 170), 'LEFT': (70, 380),
                    'RIGHT': (360, 380), 'SELF': (361, 673)}
# 金色描边在头像底边/顶边的计数阈值（SELF 头像自带金色装饰，单列阈值）。
GOLD_BORDER_THRESHOLD = {'TOP': 40, 'LEFT': 40, 'RIGHT': 40, 'SELF': 220}
# 金色选中框在头像 ROI 内的矩形轮廓（宽、高、空心度）范围。
GOLD_RECT_SIZE = ((70, 190), (90, 250))
GOLD_RECT_EXTENT = (0.02, 0.35)


def _gold_mask(image):
    hsv = cv2.cvtColor(image, cv2.COLOR_BGR2HSV)
    hue, sat, value = hsv[:, :, 0], hsv[:, :, 1], hsv[:, :, 2]
    return ((hue >= 10) & (hue <= 45) & (sat > 90)
            & (value > 150)).astype(np.uint8)


def _gold_border_score(gold, center, *, offset=85, half=70):
    cx, cy = center
    y = cy + offset
    patch = gold[max(0, y - 5):y + 5, max(0, cx - half):cx + half]
    return int(patch.sum())


def _gold_rect_highlight(gold, center):
    """金色圆角矩形轮廓：返回 (score, bbox) 或 None。"""
    cx, cy = center
    roi_x1, roi_y1 = max(0, cx - 110), max(0, cy - 130)
    roi_x2 = min(gold.shape[1], cx + 110)
    roi_y2 = min(gold.shape[0], cy + 130)
    roi = gold[roi_y1:roi_y2, roi_x1:roi_x2]
    roi = cv2.morphologyEx(roi, cv2.MORPH_CLOSE, np.ones((3, 3), np.uint8))
    contours, _ = cv2.findContours(roi, cv2.RETR_LIST, cv2.CHAIN_APPROX_SIMPLE)
    best = None
    for contour in contours:
        x, y, width, height = cv2.boundingRect(contour)
        if not (GOLD_RECT_SIZE[0][0] <= width <= GOLD_RECT_SIZE[0][1]
                and GOLD_RECT_SIZE[1][0] <= height <= GOLD_RECT_SIZE[1][1]):
            continue
        area = cv2.contourArea(contour)
        if area <= 0:
            continue
        extent = area / float(width * height)
        if not (GOLD_RECT_EXTENT[0] <= extent <= GOLD_RECT_EXTENT[1]):
            continue
        center_x = x + width / 2 + roi_x1
        center_y = y + height / 2 + roi_y1
        distance = ((center_x - cx) ** 2 + (center_y - cy) ** 2) ** 0.5
        if distance > 70:
            continue
        score = area * (1 - min(1.0, distance / 70.0))
        if best is None or score > best[0]:
            best = (score, (x + roi_x1, y + roi_y1, width, height))
    return best


def _anchor_seat(point, anchors, limit):
    best = None
    for role, anchor in (anchors or {}).items():
        distance = ((point[0] - anchor[0]) ** 2
                    + (point[1] - anchor[1]) ** 2) ** .5
        if distance <= limit and (best is None or distance < best[0]):
            best = (distance, role)
    return best


def read_selected_target_evidence(image, anchors=None):
    """返回“目标已选中”的结构化证据（金色选中框 / 目标线端点 / 头像高亮）。"""
    if image is None or image.ndim != 3:
        return {'selected': [], 'evidence': []}
    anchors = anchors or {}
    gold = _gold_mask(image)
    evidence = []
    for seat, center in PORTRAIT_CENTERS.items():
        score = _gold_border_score(gold, center)
        threshold = GOLD_BORDER_THRESHOLD.get(seat, 40)
        if score >= threshold:
            evidence.append({'seat': seat, 'kind': 'GOLD_BORDER',
                             'score': score,
                             'center': list(center)})
            continue
        rect = _gold_rect_highlight(gold, center)
        if rect is not None:
            evidence.append({'seat': seat, 'kind': 'GOLD_RECT',
                             'score': round(float(rect[0]), 1),
                             'bbox': list(rect[1]),
                             'center': list(center)})
    # 目标线端点落在某个头像锚点上：也算“指向/选中”证据（弱证据，低置信）。
    try:
        signals = read_target_signals(image)
    except Exception:
        signals = {'lines': [], 'rings': []}
    for line in signals.get('lines') or ():
        for point in (line.get('from'), line.get('to')):
            if not (isinstance(point, (list, tuple)) and len(point) == 2):
                continue
            hit = _anchor_seat(point, anchors, limit=90)
            if hit and hit[1] != 'SELF':
                evidence.append({'seat': hit[1], 'kind': 'LINE_ENDPOINT',
                                 'score': round(100.0 - hit[0], 1),
                                 'center': list(point)})
    for ring in signals.get('rings') or ():
        seat = ring.get('seat')
        if seat:
            evidence.append({'seat': seat, 'kind': 'RING',
                             'score': float(ring.get('confidence') or 0) * 100,
                             'center': ring.get('center')})
    # 同一座位保留最强证据；座位按证据强度排序。
    best = {}
    for item in evidence:
        seat = item['seat']
        if seat not in best or item['score'] > best[seat]['score']:
            best[seat] = item
    ordered = sorted(best.values(), key=lambda item: item['score'], reverse=True)
    return {'selected': [item['seat'] for item in ordered],
            'evidence': ordered}


def evaluate_target_selection(image, expected_seat=None, anchors=None):
    """点击目标后的“已选中”验证：返回 {verified, seat, kind, reason}。

    reason: NO_EVIDENCE（画面无选中证据）/ OTHER_SEAT_SELECTED（选到别的座位）/
    VERIFIED（与预期座位一致）。
    """
    result = read_selected_target_evidence(image, anchors=anchors)
    selected = result['selected']
    evidence = result['evidence']
    if not selected:
        return {'verified': False, 'seat': None, 'kind': None,
                'reason': 'NO_EVIDENCE', 'evidence': []}
    if expected_seat in selected:
        item = next(row for row in evidence if row['seat'] == expected_seat)
        return {'verified': True, 'seat': expected_seat,
                'kind': item['kind'], 'reason': 'VERIFIED',
                'evidence': evidence}
    return {'verified': False, 'seat': selected[0], 'kind': evidence[0]['kind'],
            'reason': 'OTHER_SEAT_SELECTED', 'evidence': evidence}

