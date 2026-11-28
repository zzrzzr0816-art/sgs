"""摸牌动画检测：看“牌背盖在出牌者头像上”，不靠手牌数字模板。

实机观察（wechat_431，2v2）：

* 摸牌时，摸到的牌以**牌背**形式并排盖在摸牌者头像上，持续约 0.3~0.6 秒；
* 出牌/亮牌时，经过同一块区域的牌是**牌面**（左上角有点数花色，
  顶部有“锦囊/装备”字样），牌背只有中间那幅“三国杀”书法；
* 牌背整体是低饱和纸色，除了中间书法几乎没有墨迹，牌面顶部墨迹明显。

因此这里只用两个与模板无关的量：头像区域的“纸色像素”相对基线的亮度
变化（事件），以及脉冲峰值帧里牌矩形顶部的墨迹比例（牌背/牌面）。
真正决定“这是一次摸牌”的还有时机：摸牌阶段紧跟在行动者绿框出现之后，
所以只把**该座位刚成为行动者后短时间内**出现的第一次牌动画作为候选；
牌背还是牌面、以及队友手牌可见的情况，交给上层结合阵营判断。

整套计算只有灰度/颜色统计，单帧成本远低于完整识别，可以高频跑。
"""
from __future__ import annotations

import threading
import time

import cv2
import numpy as np

from .turn_context import _active_border

# 每个座位“牌盖在头像上”的区域，比头像框略大一点。
AREAS = {
    'TOP': (128, 92, 312, 268),
    'LEFT': (0, 296, 148, 474),
    'RIGHT': (284, 296, 431, 474),
    'SELF': (292, 588, 431, 788),
}
BRIGHT = 178
RISE = 0.09          # 相对基线至少抬升这么多才算一次脉冲
FALL = 0.05          # 回落到基线+这个值以下算脉冲结束
MIN_SECONDS = 0.10
MAX_SECONDS = 1.8
COOLDOWN = 0.7       # 同一座位两次脉冲之间的最小间隔
BASELINE_ALPHA = 0.02
# 牌背顶部/整体墨迹都很少；牌面至少有一处明显。牌背重叠加叠时，
# 相邻牌背的边纹会带出一点顶部墨迹，所以阈值留有余量。
BACK_MAX_TOP_INK = 0.16
BACK_MAX_INK = 0.22
# 摸牌窗口：绿框出现前后这段时间里，该座位第一次出现的牌动画属于摸牌阶段。
DRAW_BEFORE = 0.7
DRAW_AFTER = 2.6
# 牌背并排时单张宽度与牌高之比（实测约 0.62）；宽度只用于识别 3 张及
# 以上的摸牌，标准的 2 张由规则补足，避免在 2/1 之间摇摆。
CARD_PITCH_RATIO = 0.62


def _blob(gray_roi):
    """牌矩形：亮的纸色块；返回 (宽, 高, 顶部墨迹比例, 整体墨迹比例)。"""
    mask = (gray_roi > BRIGHT).astype(np.uint8)
    mask = cv2.morphologyEx(mask, cv2.MORPH_CLOSE, np.ones((9, 9), np.uint8))
    rows, cols = mask.mean(axis=1), mask.mean(axis=0)
    ys = np.where(rows > 0.40)[0]
    xs = np.where(cols > 0.40)[0]
    if not len(ys) or not len(xs):
        return None
    sub = gray_roi[int(ys[0]):int(ys[-1]) + 1, int(xs[0]):int(xs[-1]) + 1]
    height, width = sub.shape
    if height < 45 or width < 25:
        return None
    ink = sub < 125
    top = ink[int(height * .05):int(height * .20), :].mean()
    return width, height, float(top), float(ink.mean())


class _Seat:
    __slots__ = ('base', 'active', 'start', 'peak', 'best', 'low', 'last_end',
                 'turn_role', 'turn_since')

    def __init__(self):
        self.base = None
        self.active = False
        self.start = 0.0
        self.peak = 0.0
        self.best = None      # (宽, 高, 顶部墨迹, 整体墨迹)
        self.low = 0
        self.last_end = -1e9
        # 脉冲开始那一刻的行动者快照；脉冲结束时回合可能已经换了人。
        self.turn_role = None
        self.turn_since = 0.0


class DrawWatcher:
    """按帧喂入画面，产出“某座位刚接回合时出现的牌动画”事件。

    事件字段：role / start / end / in_window / back / cards / peak。
    in_window 表示这次牌动画落在该座位接回合后的摸牌窗口里；back 是
    牌背（敌人摸牌），否则是牌面（队友手牌可见，或出牌/亮牌）。
    cards 只在动画宽度足以认出 3 张及以上时给出，2 张由规则补。
    """

    def __init__(self, areas=None):
        self._lock = threading.Lock()
        self.areas = dict(areas or AREAS)
        self.seats = {role: _Seat() for role in self.areas}
        self.active = None
        self.active_since = 0.0
        self._candidate = None
        self._candidate_count = 0
        self.draw_done = {}   # 座位 → 本次行动者周期里已经记过摸牌
        self.events = []
        self.reset()

    def reset(self):
        with self._lock:
            for seat in self.seats.values():
                seat.base = None
                seat.active = False
                seat.best = None
                seat.low = 0
                seat.last_end = -1e9
                seat.turn_role = None
                seat.turn_since = 0.0
            self.active = None
            self.active_since = 0.0
            self._candidate = None
            self._candidate_count = 0
            self.draw_done = {}
            self.events = []

    def update(self, image, now=None):
        """喂一帧；返回本次确认的摸牌事件（通常为空）。"""
        now = time.monotonic() if now is None else now
        if image is None or image.shape[:2] != (788, 431):
            return []
        gray = cv2.cvtColor(image, cv2.COLOR_BGR2GRAY)
        # 截屏偶发全黑/全白帧：基线会被拉偏，跳过而不是当成一次脉冲。
        if float(gray.mean()) < 8:
            return []
        with self._lock:
            hsv = cv2.cvtColor(image, cv2.COLOR_BGR2HSV)
            self._track_active(_active_border(hsv), now)
            done = []
            for role, (x1, y1, x2, y2) in self.areas.items():
                roi = gray[y1:y2, x1:x2]
                if roi.size == 0:
                    continue
                ratio = float((roi > BRIGHT).mean())
                event = self._step(role, self.seats[role], ratio, roi, now)
                if event is None:
                    continue
                self.events.append(event)
                if event['in_window']:
                    done.append(event)
            self.events = self.events[-200:]
        return done

    def _track_active(self, role, now):
        """绿框行动者，连续两帧一致才换人，避免单帧漏检抖动。"""
        if role is None:
            return
        if role == self.active:
            self._candidate = None
            self._candidate_count = 0
            return
        if role == self._candidate:
            self._candidate_count += 1
        else:
            self._candidate = role
            self._candidate_count = 1
        if self._candidate_count >= 2:
            self.active = role
            self.active_since = now
            self.draw_done = {}
            self._candidate = None
            self._candidate_count = 0

    def _step(self, role, seat, ratio, roi, now):
        if seat.base is None:
            seat.base = ratio
            return None
        base = seat.base
        if ratio > base + RISE:
            seat.low = 0
            if not seat.active:
                if now - seat.last_end < COOLDOWN:
                    return None
                seat.active = True
                seat.start = now
                seat.peak = ratio
                seat.best = _blob(roi)
                # 记住脉冲开始时的行动者，脉冲结束时回合可能已经换人。
                seat.turn_role = self.active
                seat.turn_since = self.active_since
            elif ratio > seat.peak:
                seat.peak = ratio
                seat.best = _blob(roi)
            if now - seat.start > MAX_SECONDS:
                return self._finish(role, seat, now)
            return None
        if not seat.active:
            seat.base = base * (1 - BASELINE_ALPHA) + ratio * BASELINE_ALPHA
            return None
        seat.low += 1
        if ratio > base + FALL or seat.low < 2:
            if now - seat.start > MAX_SECONDS:
                return self._finish(role, seat, now)
            return None
        return self._finish(role, seat, now)

    def _finish(self, role, seat, now):
        seat.active = False
        seat.low = 0
        seat.last_end = now
        duration = now - seat.start
        stats = seat.best
        seat.best = None
        if duration < MIN_SECONDS or stats is None:
            return None
        width, height, top_ink, all_ink = stats
        back = top_ink <= BACK_MAX_TOP_INK and all_ink <= BACK_MAX_INK
        cards = None
        if back:
            pitch = max(40.0, CARD_PITCH_RATIO * height)
            estimate = int(round(width / pitch))
            if 3 <= estimate <= 4:
                cards = estimate
        in_window = self._in_draw_window(role, seat.start, seat.turn_role,
                                         seat.turn_since)
        if in_window:
            # 同一回合的摸牌只认第一次出现的牌动画。
            self.draw_done[role] = now
        since = (seat.start - seat.turn_since) if seat.turn_since else None
        return {'role': role, 'start': seat.start, 'end': now,
                'peak': seat.peak, 'kind': 'BACK' if back else 'FACE',
                'back': back, 'in_window': in_window, 'cards': cards,
                'since_turn': None if since is None else round(since, 2),
                'top_ink': round(top_ink, 3), 'all_ink': round(all_ink, 3),
                'width': width, 'height': height}

    def _in_draw_window(self, role, start, turn_role, turn_since):
        """只有刚接过回合的座位才会在摸牌阶段出现牌动画。"""
        if role in self.draw_done:
            return False
        return (turn_role == role and turn_since > 0
                and start - turn_since >= -DRAW_BEFORE
                and start - turn_since <= DRAW_AFTER)
