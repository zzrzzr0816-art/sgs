"""Read-only blind-annotation assistant for one prepared annotation batch.

For every batch image it measures the frame layout, proposes candidate boxes for
the four player portraits and for the own-hand card strip, and writes a
self-contained Chinese report page plus machine-readable candidate JSON.

Nothing here is a training label: every candidate is emitted as
``status=CANDIDATE`` with ``method=AUTO_ASSIST_GEOMETRY``, the batch manifest is
never rewritten, and no image is modified. The page exists so a person can see
all batch images, the anchor classes expected on each one and how much blind
labelling is left.

Usage:
    python scripts/gen_batch_assist_report.py
    python scripts/gen_batch_assist_report.py --out D:\\sgs\\output\\assist_report
    python scripts/gen_batch_assist_report.py --limit 2 --out %TEMP%\\assist_probe
"""
from __future__ import annotations

import argparse
import base64
import json
from datetime import datetime
from pathlib import Path
import statistics
import sys

import cv2
import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parent))
from check_annotation_batch import collect, image_files, zip_entries  # noqa: E402

DEFAULT_BATCH = Path(r'D:\sgs_label\codex_batches\20261017_multivideo_60frames')
DEFAULT_OUT = Path(r'D:\sgs\output\assist_report')
LAYOUTS = {
    432: {'layout_version': 'wechat_432x960', 'frame_height': 960},
    576: {'layout_version': 'wechat_576x1280', 'frame_height': 1280},
}
# Own-hand card strip. Measured on the 432x960 frames of this batch: the cards sit
# in the bottom fifth of the frame and one card face is about 45 px wide there.
CARD_STRIP_TOP = 0.780          # own-hand card tops in the 432x960 frames
CARD_TYPICAL_WIDTH_PX = 44.0    # one card face width at the reference frame height
MIN_PORTRAIT_HEIGHT = 40
MIN_PORTRAIT_WIDTH = 24
MAX_THUMB_WIDTH = 340
# Portrait detection is off: measuring the cascade over this batch showed it fires only
# on UI text and ornaments, never on the painted seat portraits. See
# ``portrait_candidates`` for the evidence.
PORTRAIT_DETECTION_ENABLED = False
# Face detections below this look like seat medallions or ornaments: on this batch
# a real portrait face is roughly 40 px tall and the false hits are 30 px or less.
# A false hit is not harmless, it would drag a plausible-looking portrait box onto
# an ornament, so borderline ones are reported as low confidence instead.
MIN_FACE_HEIGHT = 36
MIN_FACE_WIDTH = 28
FACE_WEAK_CONFIDENCE = 0.25
# Four-seat band. Measuring every cascade hit across this batch showed the detections
# cluster on repeating background art (seat health discs and card art) between
# y=0.10..0.45 of the frame, so a portrait is only proposed when its face sits in the
# band where the four seats actually are, below the top strip and above the own-hand
# cards. The measured proportions keep square ornaments and card art out.
SEAT_BAND_LEFT = 0.02
SEAT_BAND_RIGHT = 0.98
SEAT_BAND_TOP = 0.30
SEAT_BAND_BOTTOM = 0.90
SEAT_FACE_ASPECT_LOW = 0.72
SEAT_FACE_ASPECT_HIGH = 1.45
# A seat portrait face is a moderate, not dominant, fraction of the frame width. The
# window is two-sided on purpose: the cascade fires on small repeating UI art far below
# this range and on large background artwork far above it, and neither is a seat.
PORTRAIT_MIN_FACE_WIDTH_SHARE = 0.06
PORTRAIT_MAX_FACE_WIDTH_SHARE = 0.20
# Reject boxes that are too wide to be a seat portrait: the background artwork triggers
# large near-square detections, and those must not become portrait candidates.
PORTRAIT_MAX_ASPECT = 0.60
PORTRAIT_MAX_WIDTH_SHARE = 0.55
# Bottom-right emote panel, which also trips the cascade.
EMOTE_PANEL_LEFT = 0.82
EMOTE_PANEL_TOP = 0.65
# Reference portrait geometry of the calibrated layouts. On a 432x960 frame a seat
# portrait is about 45x145 px and the face inside it about 42x45 px, so the portrait
# is about 1.07 face widths wide, no taller than 3.2 face heights, and its top edge
# sits about a quarter of a face height above the face.
PORTRAIT_WIDTH_FACES = 45.0 / 42.0
PORTRAIT_FULL_HEIGHT_FACES = 145.0 / 45.0
PORTRAIT_FACE_TOP_SHARE = 0.05
# Reference portrait aspect (width / height) on the calibrated layouts.
PORTRAIT_ASPECT = 45.0 / 145.0
# A candidate that covers most of a screen dimension is a bad detection, not a seat.
PORTRAIT_FULLSCREEN_RATIO = 0.9
ANCHOR_CLASSES = ('player_frame', 'name_plate', 'hp_pip', 'hand_card')


def frame_size(batch: Path, name: str) -> tuple[int, int]:
    """Width/height from the manifest row; ``(0, 0)`` when unreadable."""
    path = batch / 'images' / name
    pixels = cv2.imread(str(path))
    if pixels is None:
        return 0, 0
    height, width = pixels.shape[:2]
    return width, height


def layout_for_width(width: int) -> dict:
    known = LAYOUTS.get(int(width))
    if known:
        return dict(known)
    return {'layout_version': 'unknown_layout:%d' % width, 'frame_height': 0}


def box(x0, y0, x1, y1) -> list[int]:
    """Axis-aligned box from two opposite corners, in any order."""
    return [int(round(min(x0, x1))), int(round(min(y0, y1))),
            int(round(max(x0, x1))), int(round(max(y0, y1)))]


def intersect_ratio(a, b) -> float:
    ax0, ay0, ax1, ay1 = a
    bx0, by0, bx1, by1 = b
    width = min(ax1, bx1) - max(ax0, bx0)
    height = min(ay1, by1) - max(ay0, by0)
    if width <= 0 or height <= 0:
        return 0.0
    smaller = min((ax1 - ax0) * (ay1 - ay0), (bx1 - bx0) * (by1 - by0))
    return (width * height) / smaller


def smallest_side(box) -> int:
    return min(box[2] - box[0], box[3] - box[1])


def suppress(boxes, limit=0.35):
    """Keep in-box duplicates, drop a detection whose face sits inside a bigger one.

    Two boxes for one face overlap but the smaller is fully inside the larger, so an
    overlap ratio alone cannot separate them. A face box contained in another face
    box is the same face at another scale and is dropped here; boxes that merely
    touch, such as neighbouring seat medallions, are preserved.
    """
    kept = []
    for candidate in sorted(boxes, key=lambda item: -smallest_side(item)):
        ax0, ay0, ax1, ay1 = candidate[:4]
        if any(other[0] <= ax0 and other[1] <= ay0 and other[2] >= ax1 and other[3] >= ay1
               and smallest_side(other) > smallest_side(candidate) for other in kept):
            continue
        kept.append(candidate)
    return kept


def face_rows(detected):
    """Convert ``detectMultiScale`` output to ``[x0, y0, x1, y1]`` boxes.

    The cascade returns ``(x, y, width, height)``, which is a different shape from
    the corner boxes used everywhere else; converting here keeps every later step on
    one convention and avoids a width being mistaken for an x1.
    """
    rows = []
    for item in detected:
        x, y, w, h = [int(value) for value in item]
        rows.append([x, y, x + w, y + h])
    return rows


def portrait_candidates(face_boxes, width, height):
    """Seated portraits from face detections.

    Disabled on this footage. The OpenCV frontal-face cascade was measured against all
    60 frames of this batch: it never fires on the painted seat portraits, and every
    detection it does return is a repeating UI element (seat health discs, the
    "电脑 / 号位 距离" status label, the emote buttons, card art). Turning those into
    portrait boxes would put confident-looking rectangles on text and ornaments, which
    is worse than proposing nothing, so this returns no portrait candidate and the
    report tells the reviewer to draw all four seats by hand. The geometry below is
    kept because it is correct for a real face detection and is covered by tests; it
    becomes useful once a detector that actually fires on these portraits is available.
    """
    if not PORTRAIT_DETECTION_ENABLED:
        return []
    min_face = max(MIN_FACE_WIDTH, MIN_FACE_HEIGHT) * (width / 432.0)
    max_face = PORTRAIT_MAX_FACE_WIDTH_SHARE * width
    band_left = width * SEAT_BAND_LEFT
    band_right = width * SEAT_BAND_RIGHT
    band_top = height * SEAT_BAND_TOP
    band_bottom = height * SEAT_BAND_BOTTOM
    lower_faces = []
    for face in face_boxes:
        x0, y0, x1, y1 = face
        face_width, face_height = x1 - x0, y1 - y0
        centre_x, centre_y = (x0 + x1) / 2, (y0 + y1) / 2
        if min(face_width, face_height) < min_face:
            continue
        if face_width > max_face or face_height > max_face:
            continue
        if not (SEAT_FACE_ASPECT_LOW <= face_width / float(max(1, face_height))
                <= SEAT_FACE_ASPECT_HIGH):
            continue
        if not (band_left <= centre_x <= band_right):
            continue
        # A seated face sits above the own-hand card strip, never inside it.
        if not (band_top <= centre_y <= band_bottom):
            continue
        if y1 > height * CARD_STRIP_TOP:
            continue
        # The emote buttons sit in the bottom-right corner and their rounded squares
        # trip the cascade; that corner is not a seat, so nothing is proposed there.
        if centre_x > width * EMOTE_PANEL_LEFT and centre_y > height * EMOTE_PANEL_TOP:
            continue
        lower_faces.append(face)
    selected = suppress([tuple(face) + (1.0,) for face in lower_faces])
    results = []
    for x0, y0, x1, y1, _score in selected:
        face_height = y1 - y0
        face_width = x1 - x0
        # The portrait must contain its own face, so its width is at least the face
        # width. The reference portrait is wider than its face (45 px portrait vs a
        # 42 px face at 432x960), which keeps this from widening ordinary portraits.
        frame_width = max(face_width * PORTRAIT_WIDTH_FACES,
                          face_height * PORTRAIT_FULL_HEIGHT_FACES * PORTRAIT_ASPECT)
        frame_height = frame_width / PORTRAIT_ASPECT
        centre_x = (x0 + x1) / 2
        top = y0 - frame_height * PORTRAIT_FACE_TOP_SHARE
        candidate = box(centre_x - frame_width / 2, top,
                        centre_x + frame_width / 2, top + frame_height)
        clipped = box(max(0, candidate[0]), max(0, candidate[1]),
                      min(width, candidate[2]), min(height, candidate[3]))
        if clipped[2] - clipped[0] < MIN_PORTRAIT_WIDTH or clipped[3] - clipped[1] < MIN_PORTRAIT_HEIGHT:
            continue
        if clipped[2] <= clipped[0] or clipped[3] <= clipped[1]:
            continue
        # The portrait must cover its own face before clipping. A detection whose
        # derived portrait misses the face means the geometry was misread, not that
        # the seat sits at the screen edge, so it is dropped instead of shown.
        if not (candidate[0] <= x0 and candidate[1] <= y0
                and candidate[2] >= x1 and candidate[3] >= y1):
            continue
        if smallest_side(clipped) >= min(width, height) * PORTRAIT_FULLSCREEN_RATIO:
            continue
        # A seat portrait is far taller than it is wide and does not swallow the whole
        # frame. Large square detections on the background art fail this, which is what
        # keeps the assistant from drawing a confident box around the artwork.
        clipped_aspect = (clipped[2] - clipped[0]) / float(max(1, clipped[3] - clipped[1]))
        if clipped_aspect > PORTRAIT_MAX_ASPECT:
            continue
        if (clipped[2] - clipped[0]) > width * PORTRAIT_MAX_WIDTH_SHARE:
            continue
        small_face = face_height < MIN_FACE_HEIGHT or face_width < MIN_FACE_WIDTH
        confidence = FACE_WEAK_CONFIDENCE if small_face else round(float(_score), 4)
        results.append({'bbox': clipped, 'source': 'face_cascade*3.6',
                        'confidence': confidence,
                        'face_bbox': [int(x0), int(y0), int(x1), int(y1)],
                        'confidence_note': ('人脸小于 %dx%d，可能是徽记或装饰误检，务必复核'
                                            % (MIN_FACE_WIDTH, MIN_FACE_HEIGHT)) if small_face else ''})
    results.sort(key=lambda row: row['bbox'][0])
    return results


def split_card_block(grey_strip, x, y, w, h, columns, typical_width):
    """Boundaries inside one bright card block, snapped to the card edges.

    Evenly spaced cuts drift on overlapping cards, so each cut is moved to the
    darkest column within half a card of it: the shadow line between two cards is
    darker than either card face. The result stays ordered and never narrower than
    roughly one card, which keeps a bad snap from collapsing a card.
    """
    profile = grey_strip[y:y + h, x:x + w].mean(axis=0)
    minimum_gap = max(4, int(typical_width * 0.6))
    cuts = [0]
    for index in range(1, columns):
        nominal = int(round(index * w / float(columns)))
        low = max(cuts[-1] + minimum_gap, nominal - int(typical_width // 2))
        high = min(w - 1, nominal + int(typical_width // 2))
        if high <= low:
            cuts.append(nominal)
            continue
        window = profile[low:high + 1]
        cuts.append(low + int(np.argmin(window)))
    cuts.append(w)
    return cuts


def hand_card_candidates(pixels, width, height, layout):
    """Own-hand card boxes from the bright card faces in the hand strip.

    The own-hand cards are the brightest large rectangles near the bottom edge: on
    the 432x960 frames of this batch one card face is 43-58 px wide and the strip
    spans roughly y=832..943 when no card is raised. Cards are found by thresholding
    the strip, taking external contours and keeping card-sized ones. A contour wide
    enough to hold several cards is split at the measured card width and reported as
    an overlap so a person checks it, rather than being silently merged or dropped.
    Returns the candidates, how many cards sit in a split block, and how many
    card-sized contours were seen.
    """
    if not layout['frame_height']:
        return [], 0, 0
    strip_top = int(height * CARD_STRIP_TOP)
    # Sizes scale with the frame's width, not with width/height, so a 432x960 frame
    # and a 576x1280 frame measure the same card in the same way.
    scale = width / 432.0
    card_min_width = max(12, int(round(28 * scale)))
    card_max_width = max(card_min_width + 1, int(round(70 * scale)))
    card_min_height = max(20, int(round(55 * scale)))
    card_max_height = max(card_min_height + 1, int(round(130 * scale)))
    strip = cv2.cvtColor(pixels[strip_top:height, :], cv2.COLOR_BGR2GRAY)
    _level, mask = cv2.threshold(strip, 0, 255, cv2.THRESH_BINARY + cv2.THRESH_OTSU)
    mask = cv2.morphologyEx(mask, cv2.MORPH_CLOSE, np.ones((5, 5), np.uint8))
    contours, _hierarchy = cv2.findContours(mask, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
    cards = []
    overlapped = 0
    found = 0
    typical_width = CARD_TYPICAL_WIDTH_PX * scale
    for contour in contours:
        x, y, w, h = [int(value) for value in cv2.boundingRect(contour)]
        if not (card_min_height <= h <= card_max_height):
            continue
        if w < card_min_width:
            continue
        if w > card_max_width:
            columns = int(round(w / typical_width))
            if columns < 2 or w / float(columns) > card_max_width:
                continue
            found += columns
            overlapped += columns
            cuts = split_card_block(strip, x, y, w, h, columns, typical_width)
            for start, end in zip(cuts, cuts[1:]):
                if end - start < card_min_width:
                    continue
                cards.append({'bbox': box(max(0, x + start), strip_top + y,
                                          min(width, x + end), strip_top + y + h),
                              'source': 'bright_card_face_split', 'confidence': 0.4,
                              'confidence_note': '相邻手牌连成一片，切分结果必须放大核对'})
            continue
        found += 1
        cards.append({'bbox': box(x, strip_top + y, x + w, strip_top + y + h),
                      'source': 'bright_card_face', 'confidence': 0.6})
    cards.sort(key=lambda row: row['bbox'][0])
    return cards, overlapped, found


def analyse_image(batch: Path, name: str):
    path = batch / 'images' / name
    try:
        pixels = cv2.imdecode(np.fromfile(str(path), dtype=np.uint8), cv2.IMREAD_COLOR)
    except (OSError, ValueError):
        pixels = None
    if not isinstance(pixels, np.ndarray) or pixels.size == 0:
        return {'file': name, 'readable': False, 'layout_version': 'unreadable',
                'width': 0, 'height': 0, 'portraits': [], 'hand_cards': [],
                'suspicious_overlaps': 0, 'notes': ['图像无法解码，未生成候选']}
    height, width = pixels.shape[:2]
    layout = layout_for_width(width)
    notes = []
    if layout['layout_version'].startswith('unknown_layout'):
        return {'file': name, 'readable': True, 'layout_version': layout['layout_version'],
                'width': width, 'height': height, 'portraits': [], 'hand_cards': [],
                'suspicious_overlaps': 0,
                'notes': ['未标定宽度 %d，凡候选一律不生成，请人工绘制' % width]}
    cascade_path = Path(cv2.data.haarcascades) / 'haarcascade_frontalface_default.xml'
    faces = []
    if cascade_path.is_file():
        grey = cv2.cvtColor(pixels, cv2.COLOR_BGR2GRAY)
        cascade = cv2.CascadeClassifier(str(cascade_path))
        # minNeighbors stays low on purpose: a real portrait face on this footage is
        # near the cascade's ceiling, so a strict setting drops it entirely. Small
        # detections come through marked as weak confidence instead of being trusted.
        detected = cascade.detectMultiScale(grey, scaleFactor=1.1, minNeighbors=2,
                                            minSize=(MIN_FACE_WIDTH // 2, MIN_FACE_HEIGHT // 2))
        faces = face_rows(detected)
    else:
        notes.append('缺少人脸级联文件，未生成人物框')
    portraits = portrait_candidates(faces, width, height)
    if not portraits:
        notes.append('未生成人物框候选：本批人脸级联只命中界面文字与装饰，'
                     '四个座位的人物框请全部人工绘制')
    elif all(row.get('confidence_note') for row in portraits):
        notes.append('人物框全部来自小尺寸人脸检测，误检风险高，必须复核')
    cards, suspicious, card_count = hand_card_candidates(pixels, width, height, layout)
    if not cards:
        notes.append('手牌带未找到牌面大小的亮块（最多 %d 个），手牌框需人工绘制' % card_count)
    if suspicious:
        notes.append('有 %d 张手牌与其他牌连成一片，切分结果必须放大核对' % suspicious)
    return {'file': name, 'readable': True, 'layout_version': layout['layout_version'],
            'width': width, 'height': height, 'face_count': len(faces),
            'portraits': portraits, 'hand_cards': cards,
            'suspicious_overlaps': suspicious, 'notes': notes}


def thumbnail_data_uri(path: Path, max_width=MAX_THUMB_WIDTH) -> str:
    try:
        pixels = cv2.imdecode(np.fromfile(str(path), dtype=np.uint8), cv2.IMREAD_COLOR)
    except (OSError, ValueError):
        return ''
    if not isinstance(pixels, np.ndarray) or pixels.size == 0:
        return ''
    height, width = pixels.shape[:2]
    if width > max_width:
        scale = max_width / width
        pixels = cv2.resize(pixels, (max_width, int(height * scale)), interpolation=cv2.INTER_AREA)
    ok, buffer = cv2.imencode('.jpg', pixels, [int(cv2.IMWRITE_JPEG_QUALITY), 72])
    if not ok:
        return ''
    return 'data:image/jpeg;base64,' + base64.b64encode(buffer.tobytes()).decode('ascii')


def build_report(batch: Path, out_dir: Path, limit=None, make_thumbnails=True):
    info = collect(batch)
    images = image_files(batch / 'images')
    metadata = {str(row.get('file') or '').strip(): row for row in (zip_entries(batch) or [])
                if isinstance(row, dict)}
    if limit is not None:
        images = images[:limit]
    analysis = [analyse_image(batch, path.name) for path in images]
    for row in analysis:
        declared = metadata.get(row['file'], {})
        row['video_id'] = str(declared.get('video_id') or '未记录')
        row['requested_seconds'] = declared.get('requested_seconds')
        row['annotation_status'] = str(declared.get('annotation_status') or 'UNKNOWN')
    for row, path in zip(analysis, images):
        if make_thumbnails:
            row['thumbnail'] = thumbnail_data_uri(path)
    totals = {
        'image_total': len(analysis),
        'with_portrait_candidates': sum(1 for row in analysis if row.get('portraits')),
        'with_hand_candidates': sum(1 for row in analysis if row.get('hand_cards')),
        'without_any_candidate': sum(1 for row in analysis
                                     if not row.get('portraits') and not row.get('hand_cards')),
        'suspicious_overlaps': sum(row.get('suspicious_overlaps', 0) for row in analysis),
        'unreadable': sum(1 for row in analysis if not row.get('readable')),
    }
    report = {
        'schema': 'annotation-assist-report/1.0',
        'generated_at': datetime.now().isoformat(timespec='seconds'),
        'batch': str(batch),
        'out_dir': str(out_dir),
        'image_total': info['image_total'],
        'analyzed_total': len(analysis),
        'label_total': info['label_total'],
        'unlabeled_images': info['unlabeled_images'],
        'source_count': info['source_count'],
        'source_list': info['source_list'],
        'images_per_source': info['images_per_source'],
        'label_dir': info['label_dir'],
        'manifest_entries': info['manifest_entries'],
        'anchor_classes': list(ANCHOR_CLASSES),
        'candidate_status': 'CANDIDATE',
        'candidate_method': 'AUTO_ASSIST_GEOMETRY',
        'automatic_recognition': False,
        'training_eligible': False,
        'remote_model_calls': 0,
        'unverified_items': [],
        'totals': totals,
        'images': analysis,
    }
    if info['manifest_entries'] != info['image_total']:
        report['unverified_items'].append('manifest 条数与图片总数不一致')
    if not report['images'] or not any(row.get('thumbnail') for row in report['images']):
        report['unverified_items'].append('未生成缩略图，页面只显示数据行')
    if info['source_videos_on_disk'][1] != info['source_videos_on_disk'][0]:
        report['unverified_items'].append('部分来源录像不在本地')
    return report


def render_html(report) -> str:
    totals = report['totals']
    rows = []
    for row in report['images']:
        boxes = []
        for item in row.get('portraits', []):
            boxes.append(('player_frame', item['bbox']))
        for item in row.get('hand_cards', []):
            boxes.append(('hand_card', item['bbox']))
        box_text = '；'.join('%s %s' % (name, box) for name, box in boxes) or '无候选，需人工绘制'
        notes = '；'.join(row.get('notes', [])) or '—'
        image = ('<img src="%s" alt="%s" loading="lazy">' % (row['thumbnail'], row['file'])
                 if row.get('thumbnail') else '<div class="nojpg">未生成缩略图</div>')
        rows.append("""    <section class="shot" data-file="{file}">
      <div class="thumb">{image}</div>
      <div class="meta">
        <h3>{file}</h3>
        <dl>
          <dt>录像</dt><dd>{video}</dd>
          <dt>秒数</dt><dd>{seconds}</dd>
          <dt>画面</dt><dd>{width}×{height} · {layout}</dd>
          <dt>锚点类别</dt><dd>{anchors}</dd>
          <dt>候选框</dt><dd>{boxes}</dd>
          <dt>可疑重叠</dt><dd>{overlaps}</dd>
          <dt>标注状态</dt><dd>{status}</dd>
          <dt>提示</dt><dd>{notes}</dd>
        </dl>
      </div>
    </section>""".format(file=row['file'], image=image, video=row.get('video_id', '未知'),
        seconds=row.get('requested_seconds', '未知'), width=row.get('width', 0),
        height=row.get('height', 0), layout=row.get('layout_version', '未知'),
        anchors='、'.join(report['anchor_classes']), boxes=box_text,
        overlaps=row.get('suspicious_overlaps', 0), status=row.get('annotation_status', '未知'),
        notes=notes))
    listing = '\n'.join(rows)
    return """<!DOCTYPE html>
<html lang="zh-CN">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>标注助手报告 · {batch_name}</title>
<style>
:root{{color-scheme:light}}
*{{box-sizing:border-box}}
body{{margin:0;padding:18px;font-family:"Microsoft YaHei","Segoe UI",system-ui,sans-serif;
  background:#f4f6f4;color:#1d2b1d;line-height:1.6}}
h1{{font-size:20px;margin:0 0 6px}}
h2{{font-size:16px;margin:22px 0 8px;border-left:4px solid #4b7d4b;padding-left:8px}}
.sub{{color:#4a5a4a;font-size:13px;margin:0 0 10px}}
.warn{{border:1px solid #c9a227;background:#fffbe8;padding:10px 12px;border-radius:8px;font-size:13px;margin:10px 0}}
table{{border-collapse:collapse;width:100%;background:#fff;font-size:13px;table-layout:fixed}}
th,td{{border:1px solid #d7e0d7;padding:6px 8px;text-align:left;vertical-align:top;
  overflow-wrap:anywhere;word-break:break-word}}
th{{background:#eef4ee;width:150px}}
.grid{{display:grid;grid-template-columns:repeat(auto-fill,minmax(320px,1fr));gap:12px}}
.shot{{background:#fff;border:1px solid #d7e0d7;border-radius:8px;padding:10px;display:flex;gap:10px}}
.thumb img{{display:block;width:150px;height:auto;border:1px solid #cfd8cf;border-radius:4px}}
.nojpg{{width:150px;height:180px;display:flex;align-items:center;justify-content:center;
  border:1px dashed #b9c4b9;color:#7a867a;font-size:12px}}
.meta{{flex:1;min-width:0}}
.meta h3{{font-size:13px;margin:0 0 6px;word-break:break-all}}
.meta dl{{display:grid;grid-template-columns:76px 1fr;gap:2px 8px;margin:0;font-size:12px}}
.meta dt{{color:#5b6b5b}}
.meta dd{{margin:0;word-break:break-word}}
code{{overflow-wrap:anywhere}}
ol li{{overflow-wrap:anywhere}}
@media(max-width:640px){{
  body{{padding:10px}}
  .shot{{flex-direction:column}}
  .thumb img,.nojpg{{width:100%;height:auto}}
  .meta dl{{grid-template-columns:70px 1fr}}
  .meta h3{{font-size:12px}}
  .meta dt,.meta dd{{overflow-wrap:anywhere}}
  .overview th{{width:88px;font-size:12px;padding:5px 6px}}
  .overview td{{font-size:12px;padding:5px 6px}}
}}
</style>
</head>
<body>
<h1>标注助手报告（只读）</h1>
<p class="sub">批次 {batch} · 生成 {generated_at} · 检查方式：只读统计与本地几何算法，未修改任何图片、标注或源码</p>
<div class="warn">
<b>候选不是真值。</b>本页所有框都是本地几何算法给出的候选（status={status}，method={method}），
只用于减少盲标工作量；训练前必须人工逐张复核。报告不写入批次 manifest，也不改动任何图片或标注。
</div>
<h2>批次总览</h2>
<table class="overview">
<tr><th>图片总数</th><td>{image_total} 张（本次分析 {analyzed_total} 张）</td></tr>
<tr><th>来源录像</th><td>{source_count} 段（{sources}）</td></tr>
<tr><th>已保存标签</th><td>{label_total} 个 · 未标注 {unlabeled} 张</td></tr>
<tr><th>标签目录</th><td>{label_dir}</td></tr>
<tr><th>锚点类别</th><td>{anchors}</td></tr>
<tr><th>有人物框候选</th><td>{with_portrait} 张</td></tr>
<tr><th>有手牌框候选</th><td>{with_hand} 张</td></tr>
<tr><th>无任何候选</th><td>{no_candidate} 张（需完全人工绘制）</td></tr>
<tr><th>可疑重叠手牌</th><td>{overlaps} 处</td></tr>
<tr><th>远端调用/训练资格</th><td>远端模型调用 {remote} 次 · 训练资格 {eligible}</td></tr>
</table>
<h2>怎么用</h2>
<ol>
<li>先看本页每张图的候选框位置，判断人物框与手牌框是否大体合理。</li>
<li>再双击 <code>D:\\sgs_label\\codex_batches\\20261017_multivideo_60frames\\serve_batch.py</code>
启动标注页面（http://127.0.0.1:8765/），按提示先选类别再拖框，每张点红色保存并下一张。</li>
<li>本页不代替标注，也不产生训练数据；保存后的标签数可用
<code>python scripts\\check_annotation_batch.py</code> 复核。</li>
</ol>
<h2>逐张明细（{analyzed_total} 张）</h2>
<div class="grid">
{listing}
</div>
</body>
</html>
""".format(batch_name=Path(report['batch']).name, batch=report['batch'],
        generated_at=report['generated_at'], status=report['candidate_status'],
        method=report['candidate_method'], image_total=report['image_total'],
        analyzed_total=report['analyzed_total'], source_count=report['source_count'],
        sources='、'.join(report['source_list']), label_total=report['label_total'],
        unlabeled=report['unlabeled_images'], label_dir=report['label_dir'] or '未找到',
        anchors='、'.join(report['anchor_classes']),
        with_portrait=totals['with_portrait_candidates'], with_hand=totals['with_hand_candidates'],
        no_candidate=totals['without_any_candidate'], overlaps=totals['suspicious_overlaps'],
        remote=report['remote_model_calls'], eligible=report['training_eligible'],
        listing=listing)


def candidates_payload(report):
    return {
        'schema': 'annotation-assist-candidates/1.0',
        'generated_at': report['generated_at'],
        'batch': report['batch'],
        'candidate_status': report['candidate_status'],
        'candidate_method': report['candidate_method'],
        'automatic_recognition': False,
        'training_eligible': False,
        'source_manifest': str(Path(report['batch']) / 'manifest.json'),
        'note': '候选框仅供人工复核参考，不是训练标签，未写回批次 manifest。',
        'images': [{'file': row['file'], 'layout_version': row['layout_version'],
                    'width': row['width'], 'height': row['height'],
                    'portraits': row.get('portraits', []), 'hand_cards': row.get('hand_cards', []),
                    'suspicious_overlaps': row.get('suspicious_overlaps', 0),
                    'notes': row.get('notes', [])} for row in report['images']],
    }


def write_outputs(report, out_dir: Path):
    out_dir.mkdir(parents=True, exist_ok=True)
    (out_dir / 'assist_report.json').write_text(
        json.dumps(report, ensure_ascii=False, indent=2), encoding='utf-8')
    (out_dir / 'assist_candidates.json').write_text(
        json.dumps(candidates_payload(report), ensure_ascii=False, indent=2), encoding='utf-8')
    (out_dir / 'assist_report.html').write_text(render_html(report), encoding='utf-8')
    return out_dir


def summary_lines(report, out_dir: Path):
    totals = report['totals']
    return [
        '标注助手报告（只读）：%s' % report['batch'],
        '图片总数：%d 张（本次分析 %d 张）' % (report['image_total'], report['analyzed_total']),
        '来源录像数：%d 段' % report['source_count'],
        '已保存标签数：%d 个，未标注 %d 张' % (report['label_total'], report['unlabeled_images']),
        '人物框候选：%d 张；手牌框候选：%d 张；无候选需人工绘制：%d 张' % (
            totals['with_portrait_candidates'], totals['with_hand_candidates'],
            totals['without_any_candidate']),
        '可疑重叠手牌：%d 处；无法解码图片：%d 张' % (
            totals['suspicious_overlaps'], totals['unreadable']),
        '候选性质：status=%s，method=%s，训练资格=%s，远端模型调用=%d 次' % (
            report['candidate_status'], report['candidate_method'],
            report['training_eligible'], report['remote_model_calls']),
        'HTML 报告：%s' % (out_dir / 'assist_report.html'),
        '候选 JSON：%s' % (out_dir / 'assist_candidates.json'),
        '汇总 JSON：%s' % (out_dir / 'assist_report.json'),
        '检查方式：只读统计与本地几何算法，未修改任何图片、标注或源码。',
    ]


def main(argv=None):
    parser = argparse.ArgumentParser(
        description='只读生成标注助手报告：批次总览 + 逐张候选框 + 中文 HTML 页面。')
    parser.add_argument('--batch', default=str(DEFAULT_BATCH), help='批次目录')
    parser.add_argument('--out', default=str(DEFAULT_OUT), help='输出目录')
    parser.add_argument('--limit', type=int, default=None, help='只处理前 N 张，便于快速核对')
    parser.add_argument('--no-thumbnails', action='store_true', help='不内嵌缩略图，页面更小')
    parser.add_argument('--json', action='store_true', help='额外打印报告 JSON')
    args = parser.parse_args(argv)

    batch = Path(args.batch)
    out_dir = Path(args.out)
    if not (batch / 'images').is_dir():
        print('批次图片目录不存在：%s' % (batch / 'images'))
        return 1
    report = build_report(batch, out_dir, limit=args.limit, make_thumbnails=not args.no_thumbnails)
    write_outputs(report, out_dir)
    for line in summary_lines(report, out_dir):
        print(line)
    if args.json:
        print(json.dumps(report, ensure_ascii=False, indent=2))
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
