"""Read-only diagnostics: why a frame produced candidates or not.

Prints the anchor class list of a batch, the fixed layout of one frame, and for a
handful of frames the number of face/pip detections at increasing thresholds, so
a person can see whether a miss is a detection problem or a threshold problem.
Only images are read; nothing is written into the batch.

Usage:
    python scripts/diagnose_batch_assist.py
"""
from __future__ import annotations

import argparse
from collections import Counter, defaultdict
from pathlib import Path
import sys

import cv2
import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parent))
import gen_batch_assist_report as assist  # noqa: E402
from check_annotation_batch import zip_entries  # noqa: E402

DEFAULT_BATCH = Path(r'D:\sgs_label\codex_batches\20261017_multivideo_60frames')


def class_counts(batch: Path):
    path = batch / 'classes.txt'
    if not path.is_file():
        return {}
    return {line.strip(): index for index, line in enumerate(
        path.read_text(encoding='utf-8').splitlines()) if line.strip()}


def candidate_box_counts(batch: Path):
    counts = Counter()
    for path in sorted((batch / 'images').glob('*.json')):
        try:
            import json
            payload = json.loads(path.read_text(encoding='utf-8'))
        except (OSError, ValueError):
            continue
        for shape in payload.get('shapes', []) or []:
            counts[str(shape.get('label'))] += 1
        if payload.get('shapes'):
            counts['<已标注图>'] += 1
    return counts


def face_sweep(pixels, width):
    grey = cv2.cvtColor(pixels, cv2.COLOR_BGR2GRAY)
    cascade = cv2.CascadeClassifier(str(Path(cv2.data.haarcascades)
                                         / 'haarcascade_frontalface_default.xml'))
    rows = []
    for neighbours in (2, 3, 5):
        for minimum in (12, 20, 28):
            found = cascade.detectMultiScale(grey, scaleFactor=1.1, minNeighbors=neighbours,
                                             minSize=(minimum, minimum))
            rows.append((neighbours, minimum, len(found)))
    return rows


def pip_scan(pixels, width, height, layout):
    scale = height / layout['frame_height']
    pip_height, pip_width = 48 * scale, 10 * scale
    results = []
    top, bottom = int(height * assist.JADE_BAND_TOP), int(height * assist.JADE_BAND_BOTTOM)
    band = cv2.cvtColor(pixels[top:bottom, :], cv2.COLOR_BGR2HSV)
    mask = cv2.inRange(band, np.array(assist.JADE_HSV_LOW, np.uint8),
                       np.array(assist.JADE_HSV_HIGH, np.uint8))
    mask = cv2.morphologyEx(mask, cv2.MORPH_CLOSE, np.ones((3, 3), np.uint8))
    count, _labels, stats, _c = cv2.connectedComponentsWithStats(mask, 8)
    components = []
    for index in range(1, count):
        x, y, w, h, area = stats[index]
        if area < 12:
            continue
        components.append((int(x), int(top + y), int(w), int(h), int(area)))
        if abs(h - pip_height) <= pip_height * assist.JADE_HEIGHT_TOLERANCE and \
                abs(w - pip_width) <= max(2.0, pip_width * assist.JADE_WIDTH_TOLERANCE):
            results.append((int(x), int(top + y), int(w), int(h)))
    components.sort(key=lambda item: -item[4])
    return results, components[:12], int(mask.sum() // 255)


def main(argv=None):
    parser = argparse.ArgumentParser(description='只读诊断助手候选为何缺失。')
    parser.add_argument('--batch', default=str(DEFAULT_BATCH))
    parser.add_argument('--sample', type=int, default=6, help='抽看前 N 张图')
    args = parser.parse_args(argv)
    batch = Path(args.batch)
    print('批次：%s' % batch)
    classes = class_counts(batch)
    print('classes.txt 锚点类别：%s' % ('、'.join('%s=%d' % item for item in classes.items()) or '无'))
    shapes = candidate_box_counts(batch)
    print('图旁 JSON 已有标注：%s' % ('、'.join('%s=%d' % item for item in shapes.items()) or '无'))
    entries = zip_entries(batch) or []
    status = Counter(str(row.get('annotation_status')) for row in entries if isinstance(row, dict))
    print('manifest 标注状态：%s' % '、'.join('%s=%d' % item for item in status.items()))
    sources = defaultdict(list)
    for row in entries:
        if isinstance(row, dict):
            sources[str(row.get('video_id'))].append(row.get('file'))
    print('录像段数：%d' % len(sources))
    images = sorted((batch / 'images').glob('*.png'))
    for path in images[:args.sample]:
        pixels = cv2.imread(str(path))
        if pixels is None:
            print('%s：无法解码' % path.name)
            continue
        height, width = pixels.shape[:2]
        layout = assist.layout_for_width(width)
        sweep = face_sweep(pixels, width)
        pips, components, mask_area = pip_scan(pixels, width, height, layout)
        print('— %s  %dx%d  %s' % (path.name, width, height, layout['layout_version']))
        print('   人脸级联(minNeighbors,minSize)->数量：%s' %
              '，'.join('%d/%d→%d' % row for row in sweep))
        print('   玉牌徽记命中 %d 个；绿色像素 %d；前几个绿色连通块(左上角,宽高,面积)：%s'
              % (len(pips), mask_area, components))
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
