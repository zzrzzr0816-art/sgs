"""采集/扩充竖排名牌模板：把一帧里某个座位的名牌条存进模板库。

用法（先人工确认该座位武将名，例如通过截图或自己武将 OCR）：
    python -X utf8 脚本/采集名字条模板.py --role LEFT --name 关羽
    python -X utf8 脚本/采集名字条模板.py --role TOP --name 黄月英 --image 帧.png

模板库扩充后，portrait_names 的模板匹配即可识别同款 UI/字体的该武将，
减少中途进入对局时身份无法确认的问题。只保存“已确认名字”的模板，不猜。
"""
from __future__ import annotations

import argparse
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import cv2
import numpy as np

from sgs_core.app.live_capture import WindowCaptureSession, list_windows
from sgs_core.vision.portrait_names import (PortraitReader, append_template,
                                            extract_strip)


def _read_image(path):
    data = Path(path).read_bytes()
    return cv2.imdecode(np.frombuffer(data, np.uint8), cv2.IMREAD_COLOR)


def _capture(title='三国杀'):
    windows = [w for w in list_windows() if w.title == title]
    if not windows:
        raise SystemExit(f'未找到窗口「{title}」')
    session = WindowCaptureSession.lock(windows[0].hwnd)
    return session.capture().image


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--role', required=True,
                        choices=('TOP', 'LEFT', 'RIGHT', 'SELF'))
    parser.add_argument('--name', required=True)
    parser.add_argument('--image', default=None,
                        help='帧图片路径；缺省时现场截取窗口')
    args = parser.parse_args()
    image = _read_image(args.image) if args.image else _capture()
    extracted = extract_strip(image, args.role)
    if not extracted:
        print('未能从该帧提取名牌条（名字被遮挡或字体不匹配）')
        return 1
    count = append_template(args.name, extracted['strip'])
    print(f"已写入模板：{args.name} 条={extracted['strip'].shape} "
          f"库内模板数={count}")
    check = PortraitReader().read(image, [args.role])
    name = (check.get(args.role) or {}).get('general_name')
    print(f'回读校验：{args.role} -> {name}')
    return 0 if name == args.name else 2


if __name__ == '__main__':
    sys.exit(main())
