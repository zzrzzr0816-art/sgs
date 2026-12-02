"""Locked-window real-time capture through Win32; no OCR, planning or input.

Primary path is PrintWindow(PW_RENDERFULLCONTENT), which can read a window that
is not in front. When the renderer refuses to paint into the bitmap (all black),
we fall back to BitBlt from the desktop only for a visible window. Every frame
records which method produced it, and the window handle/size are re-validated
before and after capture so a frame can never be attributed to another window.
"""
from __future__ import annotations

import ctypes
from ctypes import wintypes
from dataclasses import dataclass
import os
from pathlib import Path
import time

import cv2
import numpy as np

if os.name != 'nt':
    raise RuntimeError('实时窗口采集仅支持 Windows')

user32 = ctypes.WinDLL('user32', use_last_error=True)
gdi32 = ctypes.WinDLL('gdi32', use_last_error=True)
kernel32 = ctypes.WinDLL('kernel32', use_last_error=True)

# Per-monitor DPI awareness keeps GetWindowRect/ClientToScreen and the GUI in
# the same coordinate space. Failure is harmless on older systems.
try:
    user32.SetProcessDpiAwarenessContext(ctypes.c_void_p(-4))
except Exception:
    try:
        user32.SetProcessDPIAware()
    except Exception:
        pass

WNDENUMPROC = ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)

user32.EnumWindows.argtypes = [WNDENUMPROC, wintypes.LPARAM]
user32.EnumWindows.restype = wintypes.BOOL
user32.IsWindow.argtypes = [wintypes.HWND]
user32.IsWindowVisible.argtypes = [wintypes.HWND]
user32.IsIconic.argtypes = [wintypes.HWND]
user32.GetWindowTextLengthW.argtypes = [wintypes.HWND]
user32.GetWindowTextLengthW.restype = ctypes.c_int
user32.GetWindowTextW.argtypes = [wintypes.HWND, wintypes.LPWSTR, ctypes.c_int]
user32.GetWindowTextW.restype = ctypes.c_int
user32.GetForegroundWindow.restype = wintypes.HWND
user32.GetWindowThreadProcessId.argtypes = [wintypes.HWND, ctypes.POINTER(wintypes.DWORD)]
user32.GetWindowThreadProcessId.restype = wintypes.DWORD
user32.GetWindowRect.argtypes = [wintypes.HWND, ctypes.POINTER(wintypes.RECT)]
user32.GetClientRect.argtypes = [wintypes.HWND, ctypes.POINTER(wintypes.RECT)]
user32.ClientToScreen.argtypes = [wintypes.HWND, ctypes.POINTER(wintypes.POINT)]
user32.GetWindowDC.argtypes = [wintypes.HWND]
user32.GetWindowDC.restype = ctypes.c_void_p
user32.GetDC.argtypes = [wintypes.HWND]
user32.GetDC.restype = ctypes.c_void_p
user32.ReleaseDC.argtypes = [wintypes.HWND, ctypes.c_void_p]
user32.PrintWindow.argtypes = [wintypes.HWND, ctypes.c_void_p, wintypes.UINT]
user32.PrintWindow.restype = wintypes.BOOL
user32.SetWindowPos.argtypes = [wintypes.HWND, wintypes.HWND, ctypes.c_int, ctypes.c_int,
                                ctypes.c_int, ctypes.c_int, wintypes.UINT]
user32.SetWindowPos.restype = wintypes.BOOL

gdi32.CreateCompatibleDC.argtypes = [ctypes.c_void_p]
gdi32.CreateCompatibleDC.restype = ctypes.c_void_p
gdi32.CreateCompatibleBitmap.argtypes = [ctypes.c_void_p, ctypes.c_int, ctypes.c_int]
gdi32.CreateCompatibleBitmap.restype = ctypes.c_void_p
gdi32.SelectObject.argtypes = [ctypes.c_void_p, ctypes.c_void_p]
gdi32.SelectObject.restype = ctypes.c_void_p
gdi32.DeleteObject.argtypes = [ctypes.c_void_p]
gdi32.DeleteDC.argtypes = [ctypes.c_void_p]
gdi32.BitBlt.argtypes = [ctypes.c_void_p, ctypes.c_int, ctypes.c_int, ctypes.c_int,
                         ctypes.c_int, ctypes.c_void_p, ctypes.c_int, ctypes.c_int,
                         wintypes.DWORD]
gdi32.BitBlt.restype = wintypes.BOOL

kernel32.OpenProcess.argtypes = [wintypes.DWORD, wintypes.BOOL, wintypes.DWORD]
kernel32.OpenProcess.restype = ctypes.c_void_p
kernel32.QueryFullProcessImageNameW.argtypes = [ctypes.c_void_p, wintypes.DWORD,
                                                wintypes.LPWSTR, ctypes.POINTER(wintypes.DWORD)]
kernel32.QueryFullProcessImageNameW.restype = wintypes.BOOL
kernel32.CloseHandle.argtypes = [ctypes.c_void_p]

PW_CLIENTONLY = 0x1
PW_RENDERFULLCONTENT = 0x2
SRCCOPY = 0x00CC0020
DIB_RGB_COLORS = 0


class WindowCaptureError(RuntimeError):
    """Capture refused; the reason is safe to show to the operator."""


class BITMAPINFOHEADER(ctypes.Structure):
    _fields_ = [('biSize', wintypes.DWORD), ('biWidth', wintypes.LONG),
                ('biHeight', wintypes.LONG), ('biPlanes', wintypes.WORD),
                ('biBitCount', wintypes.WORD), ('biCompression', wintypes.DWORD),
                ('biSizeImage', wintypes.DWORD), ('biXPelsPerMeter', wintypes.LONG),
                ('biYPelsPerMeter', wintypes.LONG), ('biClrUsed', wintypes.DWORD),
                ('biClrImportant', wintypes.DWORD)]


class BITMAPINFO(ctypes.Structure):
    _fields_ = [('bmiHeader', BITMAPINFOHEADER), ('bmiColors', wintypes.DWORD * 3)]


gdi32.GetDIBits.argtypes = [ctypes.c_void_p, ctypes.c_void_p, wintypes.UINT,
                            wintypes.UINT, ctypes.c_void_p,
                            ctypes.POINTER(BITMAPINFO), wintypes.UINT]
gdi32.GetDIBits.restype = ctypes.c_int


def _process_name(pid):
    handle = kernel32.OpenProcess(0x1000, False, pid)
    if not handle:
        return ''
    try:
        buffer = ctypes.create_unicode_buffer(1024)
        size = wintypes.DWORD(len(buffer))
        if kernel32.QueryFullProcessImageNameW(handle, 0, buffer, ctypes.byref(size)):
            return Path(buffer.value).name
        return ''
    finally:
        kernel32.CloseHandle(handle)


def _title(hwnd):
    length = user32.GetWindowTextLengthW(hwnd)
    if length <= 0:
        return ''
    buffer = ctypes.create_unicode_buffer(length + 1)
    user32.GetWindowTextW(hwnd, buffer, len(buffer))
    return buffer.value


@dataclass(frozen=True)
class WindowInfo:
    hwnd: int
    title: str
    pid: int
    process: str
    rect: tuple[int, int, int, int]
    client_size: tuple[int, int]
    minimized: bool
    foreground: bool

    @property
    def label(self):
        return f'{self.title or "(无标题)"} | {self.client_size[0]}x{self.client_size[1]} | pid {self.pid}'


def list_windows(keyword=None):
    """List visible top-level windows; keyword is a case-insensitive substring."""
    foreground = int(user32.GetForegroundWindow() or 0)
    rows = []

    @WNDENUMPROC
    def collect(hwnd, _):
        if not user32.IsWindowVisible(hwnd):
            return True
        title = _title(hwnd)
        if not title:
            return True
        if keyword and keyword.casefold() not in title.casefold():
            return True
        pid = wintypes.DWORD()
        user32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
        rect = wintypes.RECT()
        user32.GetWindowRect(hwnd, ctypes.byref(rect))
        client = wintypes.RECT()
        user32.GetClientRect(hwnd, ctypes.byref(client))
        rows.append(WindowInfo(
            hwnd=int(hwnd), title=title, pid=int(pid.value),
            process=_process_name(int(pid.value)),
            rect=(rect.left, rect.top, rect.right, rect.bottom),
            client_size=(client.right - client.left, client.bottom - client.top),
            minimized=bool(user32.IsIconic(hwnd)),
            foreground=int(hwnd) == foreground))
        return True

    user32.EnumWindows(collect, 0)
    rows.sort(key=lambda row: (not row.foreground, row.title))
    return rows


@dataclass(frozen=True)
class LockedWindow:
    hwnd: int
    title: str
    pid: int
    process: str
    client_width: int
    client_height: int
    locked_at: float

    @property
    def label(self):
        return f'{self.title} | {self.client_width}x{self.client_height} | pid {self.pid}'


@dataclass(frozen=True)
class CapturedFrame:
    image: np.ndarray
    captured_at: float
    monotonic_ns: int
    hwnd: int
    title: str
    width: int
    height: int
    method: str
    foreground: bool
    path: Path | None = None


def _client_origin(hwnd):
    rect = wintypes.RECT()
    if not user32.GetClientRect(hwnd, ctypes.byref(rect)):
        raise WindowCaptureError('无法读取窗口客户区')
    point = wintypes.POINT(0, 0)
    if not user32.ClientToScreen(hwnd, ctypes.byref(point)):
        raise WindowCaptureError('无法换算窗口客户区坐标')
    return point.x, point.y, rect.right - rect.left, rect.bottom - rect.top


def resize_client(hwnd, width, height, timeout=1.5):
    """Resize the outer window so its client area becomes width x height."""
    window_rect = wintypes.RECT()
    client_rect = wintypes.RECT()
    if not user32.GetWindowRect(hwnd, ctypes.byref(window_rect)):
        raise WindowCaptureError('无法读取窗口外框')
    if not user32.GetClientRect(hwnd, ctypes.byref(client_rect)):
        raise WindowCaptureError('无法读取窗口客户区')
    frame_width = (window_rect.right - window_rect.left) - (client_rect.right - client_rect.left)
    frame_height = (window_rect.bottom - window_rect.top) - (client_rect.bottom - client_rect.top)
    if not user32.SetWindowPos(hwnd, None, 0, 0, width + frame_width, height + frame_height,
                              0x0002 | 0x0004):  # SWP_NOMOVE | SWP_NOZORDER
        raise WindowCaptureError('调整窗口尺寸失败')
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if user32.GetClientRect(hwnd, ctypes.byref(client_rect)):
            if (client_rect.right - client_rect.left, client_rect.bottom - client_rect.top) == (width, height):
                return True
        time.sleep(0.05)
    raise WindowCaptureError(f'窗口未能调整到标定尺寸 {width}x{height}，请手动调整后重试')


class WindowCaptureSession:
    """One locked window handle; every capture re-checks it is unchanged."""

    def __init__(self, window):
        if not isinstance(window, LockedWindow):
            raise WindowCaptureError('需要先锁定一个窗口')
        self.window = window

    @classmethod
    def lock(cls, hwnd):
        hwnd = int(hwnd)
        if not user32.IsWindow(hwnd):
            raise WindowCaptureError('窗口句柄已失效，请刷新窗口列表')
        if user32.IsIconic(hwnd):
            raise WindowCaptureError('目标窗口已最小化，请先恢复')
        title = _title(hwnd)
        pid = wintypes.DWORD()
        user32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
        _, _, width, height = _client_origin(hwnd)
        if width < 100 or height < 100:
            raise WindowCaptureError(f'目标窗口客户区过小：{width}x{height}')
        return cls(LockedWindow(hwnd=hwnd, title=title, pid=int(pid.value),
                                process=_process_name(int(pid.value)),
                                client_width=width, client_height=height,
                                locked_at=time.time()))

    def _validate(self):
        if not user32.IsWindow(self.window.hwnd):
            raise WindowCaptureError('目标窗口已关闭，请重新锁定')
        if user32.IsIconic(self.window.hwnd):
            raise WindowCaptureError('目标窗口已最小化，请先恢复')
        x, y, width, height = _client_origin(self.window.hwnd)
        if (width, height) != (self.window.client_width, self.window.client_height):
            raise WindowCaptureError(
                f'窗口客户区尺寸变化：{width}x{height}，锁定值为 '
                f'{self.window.client_width}x{self.window.client_height}；请重新锁定')
        return x, y, width, height

    def capture(self, save_dir=None, sequence=None, keep=80):
        origin_x, origin_y, width, height = self._validate()
        image, method = self._print_window(width, height)
        if method == 'PRINTWINDOW':
            window_rect = wintypes.RECT()
            user32.GetWindowRect(self.window.hwnd, ctypes.byref(window_rect))
            left = origin_x - window_rect.left
            top = origin_y - window_rect.top
            if (left, top, left + width, top + height) != (
                    0, 0, image.shape[1], image.shape[0]):
                crop = image[top:top + height, left:left + width]
                if crop.shape[:2] == (height, width):
                    image = crop
        if image.shape[:2] != (height, width):
            raise WindowCaptureError(f'截图尺寸不符：{image.shape[1]}x{image.shape[0]}')
        # 识别模型/区域按 431x788 标定；窗口尺寸不同时把截图归一化，
        # 点击坐标由 live_input 按实际客户区尺寸反向缩放。
        if (width, height) != (431, 788) and image.size:
            image = cv2.resize(image, (431, 788), interpolation=cv2.INTER_AREA)
            width, height = 431, 788
        path = None
        if save_dir is not None:
            directory = Path(save_dir)
            directory.mkdir(parents=True, exist_ok=True)
            name = f'frame-{int(sequence or 0):06d}.png'
            path = directory / name
            path.write_bytes(cv2.imencode('.png', image)[1].tobytes())
            files = sorted(directory.glob('frame-*.png'))
            for old in files[:-keep]:
                try:
                    old.unlink()
                except OSError:
                    pass
        return CapturedFrame(image=image, captured_at=time.time(),
                             monotonic_ns=time.monotonic_ns(),
                             hwnd=self.window.hwnd, title=self.window.title,
                             width=width, height=height, method=method,
                             foreground=int(user32.GetForegroundWindow() or 0) == self.window.hwnd,
                             path=path)

    def _print_window(self, width, height):
        window_dc = user32.GetWindowDC(self.window.hwnd)
        if not window_dc:
            raise WindowCaptureError('无法获取窗口绘制句柄')
        memory_dc = gdi32.CreateCompatibleDC(window_dc)
        bitmap = gdi32.CreateCompatibleBitmap(window_dc, width, height)
        previous = gdi32.SelectObject(memory_dc, bitmap)
        try:
            painted = user32.PrintWindow(self.window.hwnd, memory_dc,
                                         PW_CLIENTONLY | PW_RENDERFULLCONTENT)
            if not painted:
                user32.PrintWindow(self.window.hwnd, memory_dc, PW_RENDERFULLCONTENT)
            image = self._bitmap_pixels(memory_dc, bitmap, width, height)
            if image is not None and float(image.std()) > 1.0:
                return image, 'PRINTWINDOW'
        finally:
            if previous:
                gdi32.SelectObject(memory_dc, previous)
            gdi32.DeleteObject(bitmap)
            gdi32.DeleteDC(memory_dc)
            user32.ReleaseDC(self.window.hwnd, window_dc)
        return self._screen_bitblt(width, height)

    def _screen_bitblt(self, width, height):
        origin_x, origin_y, _, _ = self._validate()
        screen_dc = user32.GetDC(None)
        if not screen_dc:
            raise WindowCaptureError('无法获取屏幕绘制句柄')
        memory_dc = gdi32.CreateCompatibleDC(screen_dc)
        bitmap = gdi32.CreateCompatibleBitmap(screen_dc, width, height)
        previous = gdi32.SelectObject(memory_dc, bitmap)
        try:
            if not gdi32.BitBlt(memory_dc, 0, 0, width, height, screen_dc,
                                origin_x, origin_y, SRCCOPY):
                raise WindowCaptureError('窗口截图失败（PrintWindow 与屏幕回退均失败）')
            image = self._bitmap_pixels(memory_dc, bitmap, width, height)
            if image is None:
                raise WindowCaptureError('窗口截图解码失败')
            return image, 'SCREEN_BITBLT'
        finally:
            if previous:
                gdi32.SelectObject(memory_dc, previous)
            gdi32.DeleteObject(bitmap)
            gdi32.DeleteDC(memory_dc)
            user32.ReleaseDC(None, screen_dc)

    @staticmethod
    def _bitmap_pixels(memory_dc, bitmap, width, height):
        info = BITMAPINFO()
        info.bmiHeader.biSize = ctypes.sizeof(BITMAPINFOHEADER)
        info.bmiHeader.biWidth = width
        info.bmiHeader.biHeight = -height  # top-down
        info.bmiHeader.biPlanes = 1
        info.bmiHeader.biBitCount = 32
        info.bmiHeader.biCompression = 0
        buffer = ctypes.create_string_buffer(width * height * 4)
        copied = gdi32.GetDIBits(memory_dc, bitmap, 0, height, buffer,
                                 ctypes.byref(info), DIB_RGB_COLORS)
        if not copied:
            return None
        pixels = np.frombuffer(buffer, dtype=np.uint8).reshape(height, width, 4)
        return cv2.cvtColor(pixels[:, :, :3], cv2.COLOR_BGRA2BGR)
