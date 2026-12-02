"""重开三国杀小程序（关闭当前小程序窗口 → 从微信“找游戏”最近玩过重新进入）。

默认点击都走**不移动鼠标**的 PostMessage 注入；但微信自身的窗口/标题栏
控件必须用真实输入，因此这里对微信窗口临时使用 SendInput，并在结束时
把鼠标指针恢复到调用前的位置。

用法：
    python -X utf8 脚本/重开三国杀小程序.py           # 仅在窗口丢失时重开
    python -X utf8 脚本/重开三国杀小程序.py --force   # 先关闭再重开
"""
from __future__ import annotations

import argparse
import ctypes
import ctypes.wintypes
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from PIL import ImageGrab

from sgs_core.app.live_capture import WindowCaptureSession, list_windows
from sgs_core.app.live_input import click_client
from sgs_core.vision.rapid_text import read_texts


class _POINT(ctypes.Structure):
    _fields_ = [('x', ctypes.c_long), ('y', ctypes.c_long)]


_user32 = ctypes.windll.user32


def _cursor():
    point = _POINT()
    _user32.GetCursorPos(ctypes.byref(point))
    return (point.x, point.y)


def _set_cursor(position):
    _user32.SetCursorPos(int(position[0]), int(position[1]))


def _game_windows():
    return [w for w in list_windows() if w.title == '三国杀']


def _wechat_windows():
    return [w for w in list_windows() if w.title == '微信']


def _grab_client(window):
    """屏幕抓取微信窗口客户区（PrintWindow 对部分微信子窗口是空图）。"""
    x, y = window.rect[0], window.rect[1]
    # 客户区原点：窗口矩形左上角 + 非客户区偏移，由 Win32 计算。
    rect = ctypes.wintypes.RECT()
    _user32.GetClientRect(window.hwnd, ctypes.byref(rect))
    origin = ctypes.wintypes.POINT(0, 0)
    _user32.ClientToScreen(window.hwnd, ctypes.byref(origin))
    width = rect.right - rect.left
    height = rect.bottom - rect.top
    return ImageGrab.grab(bbox=(origin.x, origin.y,
                                origin.x + width, origin.y + height))


def close_game(force=False):
    games = _game_windows()
    if not games:
        return True
    window = games[0]
    before = _cursor()
    try:
        session = WindowCaptureSession.lock(window.hwnd)
        # 右上角胶囊“关闭”按钮属于窗口 chrome，必须真实输入。
        click_client(session.window, 405, 28, backend='sendinput')
        time.sleep(2.0)
    finally:
        _set_cursor(before)
    return not _game_windows()


def _find_text(window, keyword):
    image = _grab_client(window)
    rows = read_texts(image)
    for row in rows:
        if keyword in str(row.get('text') or ''):
            return row
    return None


def open_game(tries=3):
    if _game_windows():
        return True
    windows = _wechat_windows()
    if not windows:
        return False
    window = max(windows, key=lambda item: item.client_size[0] * item.client_size[1])
    before = _cursor()
    try:
        _user32.ShowWindow(window.hwnd, 9)
        _user32.SetForegroundWindow(window.hwnd)
        time.sleep(0.6)
        session = WindowCaptureSession.lock(window.hwnd)
        hit = _find_text(window, '三国杀')
        if hit is None:
            return False
        center = hit.get('center') or (0, 0)
        click_client(session.window, int(center[0]), int(center[1]),
                     backend='sendinput')
        time.sleep(2.0)
        for _ in range(tries):
            hit = _find_text(window, '三国杀')
            if hit is None:
                break
            center = hit.get('center') or (0, 0)
            click_client(session.window, int(center[0]),
                         max(1, int(center[1]) - 28), backend='sendinput')
            time.sleep(5.0)
            if _game_windows():
                return True
        return bool(_game_windows())
    finally:
        _set_cursor(before)


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--force', action='store_true')
    args = parser.parse_args()
    if args.force:
        print('关闭小程序:', close_game(force=True))
    opened = open_game()
    print('小程序窗口:', [(w.hwnd, w.client_size) for w in _game_windows()])
    return 0 if opened else 1


if __name__ == '__main__':
    sys.exit(main())
