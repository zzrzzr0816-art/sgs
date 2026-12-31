"""Locate visible card faces outside the player's hand from a full client frame."""
import hashlib
import os
from collections import OrderedDict

import cv2
import numpy as np

from .cards import _read_face_column, reading_gray, suit_bank

# 角点扫描（两次 boxFilter + dilate + 峰值排序）实机 100ms+，但结果只取决于画面像素。
# 默认**关闭**：只有 SGS_PUBLIC_CARDS_CACHE=1 时才用“粗粒度像素摘要”复用上一次角点，
# 避免动画导致的逐帧重扫。开关存在的原因是它属于“会改变识别输入”的一类优化，
# 必须先经过实机验证（见 文档资料/实机闭环交接.md §6）。
CORNER_CACHE_ENABLED = os.environ.get('SGS_PUBLIC_CARDS_CACHE') == '1'


def _coarse_digest(gray):
    """粗粒度摘要：1/4 下采样 + 量化，动画抖动不会使它变化，牌出现/消失会。

    用 1/4 而不是 1/8 是为了“只露出一条边的牌”也能改变摘要：6px 宽的亮边在 1/4 下采样后
    仍会明显抬高对应块的均值。代价只是一次 ~21k 像素的哈希（<0.5ms），远低于重扫的 100ms+。
    """
    if gray is None or getattr(gray, 'size', 0) == 0:
        return None
    small = cv2.resize(gray, None, fx=0.25, fy=0.25,
                       interpolation=cv2.INTER_AREA)
    return hashlib.sha256((small // 24).tobytes()).digest()


class PublicCardReader:
    def __init__(self):
        self._faces = OrderedDict()
        self._bank = None
        self._last = None
        self._corners = {}

    def reset(self):
        self._faces.clear()
        self._bank = None
        self._last = None
        self._corners.clear()

    def read(self, image, gray, hand, profile):
        # Opaque hand faces are also visible on screen, but already have their
        # own detector and identity fields. Do not emit them twice.
        hand_slots = tuple((c['left'], c['top']) for c in hand)
        if self._last is not None:
            previous, previous_slots, cards = self._last
            if previous_slots == hand_slots and np.array_equal(previous, image):
                return cards
        if self._bank is None:
            self._bank = suit_bank(profile)
        clean = reading_gray(image)
        cards = []
        for x, y, corner_score in self._corner_list(gray):
            if y>=640 and x<306:
                continue
            if any(abs(left-x)<=13 and abs(top-y)<=18 for left,top in hand_slots):
                continue
            height, width = 110, 86
            # The edge response is a few pixels inside the rendered card.
            # Try nearby alignments; a clipped rank can otherwise shift all
            # subsequent glyphs up and produce a completely different card.
            faces = []
            shifts = ((0,0),(-2,-3),(-4,-5),(-5,-2)) if corner_score>=94 else ((0,0),)
            for dx,dy in shifts:
                left,top = x+dx,y+dy
                column = clean[top:top+height,left:left+24]
                key = column.tobytes()
                if key not in self._faces:
                    self._faces[key] = _read_face_column(column, {'left':0,'top':0}, self._bank)
                    if len(self._faces)>128:
                        self._faces.popitem(last=False)
                face = self._faces[key]
                strong_suit=(face.get('suit_error',1)<=.08 and face.get('suit_margin',0)>=.10
                             and face.get('rank_margin',0)>=.035 and (face.get('name_error') or 1)<=.19)
                max_rank_error=.29 if strong_suit else .26
                if (not face.get('name') or face.get('name_groups')!=len(face['name'])
                        or face.get('identity_status')!='CONSISTENT'
                        or face.get('rank_error',1)>max_rank_error or face.get('suit_error',1)>.22
                        or face.get('rank_margin',0)<.025 or face.get('suit_margin',0)<.02):
                    continue
                faces.append((face,left,top))
            if not faces:
                continue
            face,left,top = min(faces,key=lambda hit: _face_cost(hit[0]))
            cards.append({**face,'left':left,'top':top,'bbox':[left,top,left+width,top+height],
                          'center':[left+width//2,top+height//2],'zone':'PUBLIC_SCREEN',
                          '_corner_score':corner_score})
        cards = _unique_faces(cards)
        self._last = (image, hand_slots, cards)
        return cards

    def _corner_list(self, gray):
        """角点候选；开关打开时按粗粒度像素摘要复用上一次结果。"""
        if not CORNER_CACHE_ENABLED:
            return _card_corners(gray)
        key = _coarse_digest(gray)
        if key is not None:
            cached = self._corners.get(key)
            if cached is not None:
                return cached
        corners = _card_corners(gray)
        if key is not None:
            if len(self._corners) >= 16:
                self._corners.pop(next(iter(self._corners)))
            self._corners[key] = corners
        return corners


def _face_cost(card):
    return card['rank_error'] + card['suit_error'] + card['name_error']


def _unique_faces(cards):
    """One accepted face per overlapping printed identity column.

    Artwork and text can each supply a plausible corner for the same face.
    Match by location rather than by name so conflicting reads cannot both
    survive. Side-by-side cards, including identical copies, keep their own
    independent rank columns.
    """
    def confidence(card):
        return card['_corner_score'] - 40 * _face_cost(card)

    unique = []
    for card in sorted(cards, key=confidence, reverse=True):
        if any(abs(card['left']-kept['left']) < 18 and
               abs(card['top']-kept['top']) < 72 for kept in unique):
            continue
        unique.append({key: value for key,value in card.items() if key != '_corner_score'})
    return sorted(unique, key=lambda card: (card['top'],card['left']))


def _card_corners(gray):
    """Propose face corners from the upper and left edge of the light face column."""
    height,width = gray.shape
    pixels = gray.astype(np.float32)
    # The rank/name column has a bright interior and a sustained left
    # edge. The short upper edge anchors its height.
    side = cv2.boxFilter(pixels, -1, (3, 53), anchor=(1,0))
    rim = cv2.boxFilter(pixels, -1, (17,3), anchor=(0,1))
    y0, y1, x0, x1 = 75, height-114, 4, width-89
    inside = side[y0+8:y1+8,x0+5:x1+5]
    outside = side[y0+8:y1+8,x0-3:x1-3]
    top_inside = rim[y0+5:y1+5,x0+4:x1+4]
    top_outside = rim[y0-3:y1-3,x0+4:x1+4]
    left = inside-outside
    top = top_inside-top_outside
    score = np.minimum(left,top) + .2*(left+top)
    peak = score == cv2.dilate(score, np.ones((9,9),np.uint8))
    # 展示手牌 / 选牌类大遮挡和阵亡都会把整屏压暗。正常画面亮度高，
    # 缩放系数为 1，阈值与原来完全一致；只有明显变暗时才按比例放宽。
    base = float(np.percentile(pixels[80:640, 4:max(5, width-4)], 90))
    scale = min(1.0, max(0.55, base / 170.0))
    rows,cols = np.where(peak & (left>18*scale) & (top>17*scale)
                         & (inside>103*scale) & (top_inside>115*scale))
    ranked = sorted(zip(rows,cols), key=lambda point: score[point], reverse=True)
    kept = []
    for row,col in ranked:
        x,y = int(col)+x0+3, int(row)+y0+4
        if any(abs(x-a)<=9 and abs(y-b)<=12 for a,b,_ in kept):
            continue
        kept.append((x,y,float(score[row,col])))
        if len(kept)==16:
            break
    return kept
