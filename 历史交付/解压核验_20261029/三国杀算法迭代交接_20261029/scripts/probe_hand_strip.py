"""Read-only lookup of the own-hand card strip geometry on one real frame.

Prints, for the bottom of a frame, the row-by-row and column-by-column evidence a
card strip must satisfy, plus what the shipped card detector currently finds. It
exists so the strip parameters can be derived from measurements instead of guessed
numbers. Only the image is read.

Usage:
    python scripts/probe_hand_strip.py
    python scripts/probe_hand_strip.py --file 02_V01_0056.0s_overlapping_hand.png
"""
from __future__ import annotations

import argparse
from pathlib import Path
import sys

import cv2
import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parent))
import gen_batch_assist_report as assist  # noqa: E402

DEFAULT_BATCH = Path(r'D:\sgs_label\codex_batches\20261017_multivideo_60frames')


def read(path: Path):
    return cv2.imdecode(np.fromfile(str(path), dtype=np.uint8), cv2.IMREAD_COLOR)


def main(argv=None):
    parser = argparse.ArgumentParser(description='只读测量手牌带几何。')
    parser.add_argument('--batch', default=str(DEFAULT_BATCH))
    parser.add_argument('--file', default=None)
    parser.add_argument('--rows', type=int, default=24)
    args = parser.parse_args(argv)
    batch = Path(args.batch)
    path = batch / 'images' / args.file if args.file else sorted((batch / 'images').glob('*.png'))[0]
    pixels = read(path)
    height, width = pixels.shape[:2]
    print('图像：%s  %dx%d' % (path.name, width, height))
    grey = cv2.cvtColor(pixels, cv2.COLOR_BGR2GRAY)
    edges = cv2.Canny(grey, 60, 160)
    print('按行（画面纵坐标, 该行边缘像素数, 该行亮度均值, 该行饱和度均值）从上到下：')
    hsv = cv2.cvtColor(pixels, cv2.COLOR_BGR2HSV)
    step = max(1, height // args.rows)
    for y in range(0, height, step):
        band = slice(y, min(height, y + step))
        print('  y=%4d  edges=%4d  value=%5.1f  sat=%5.1f'
              % (y, int(edges[band].sum() // 255), float(grey[band].mean()),
                 float(hsv[band, :, 1].mean())))
    print('整幅边缘像素：%d' % int(edges.sum() // 255))
    cards, suspicious, pips = assist.medallion_candidates(
        pixels, width, height, assist.layout_for_width(width))
    print('现有手牌检测：命中 %d 个徽记，%d 张候选，可疑重叠 %d'
          % (pips, len(cards), suspicious))
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
