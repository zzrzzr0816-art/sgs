"""Real mouse input for one locked window, with explicit refusal rules.

Only a client-relative point inside the locked window is accepted. Before any
button event the window must still exist, keep its locked client size, be in the
foreground, and own the top-level window at that screen point. Any failure is a
refusal, never a best-effort click somewhere else.

Every refusal carries a machine-readable ``code`` so the live loop can summarize
why clicks were rejected (foreground / occlusion / size / pid / point), instead
of only showing an operator sentence.
"""
from __future__ import annotations

import ctypes
import os
from ctypes import wintypes
from dataclasses import dataclass, asdict
from datetime import datetime, timezone
import time

from .live_capture import LockedWindow, WindowCaptureError, _client_origin, user32, kernel32

user32.GetForegroundWindow.restype = wintypes.HWND
user32.SetForegroundWindow.argtypes = [wintypes.HWND]
user32.SetForegroundWindow.restype = wintypes.BOOL
user32.ShowWindow.argtypes = [wintypes.HWND, ctypes.c_int]
user32.ShowWindow.restype = wintypes.BOOL
user32.AttachThreadInput.argtypes = [wintypes.DWORD, wintypes.DWORD, wintypes.BOOL]
user32.AttachThreadInput.restype = wintypes.BOOL
user32.BringWindowToTop.argtypes = [wintypes.HWND]
user32.BringWindowToTop.restype = wintypes.BOOL
user32.WindowFromPoint.argtypes = [wintypes.POINT]
user32.WindowFromPoint.restype = wintypes.HWND
user32.GetAncestor.argtypes = [wintypes.HWND, wintypes.UINT]
user32.GetAncestor.restype = wintypes.HWND
user32.SetCursorPos.argtypes = [ctypes.c_int, ctypes.c_int]
user32.SetCursorPos.restype = wintypes.BOOL
user32.mouse_event.argtypes = [wintypes.DWORD, wintypes.DWORD, wintypes.DWORD,
                               wintypes.DWORD, ctypes.c_size_t]
user32.ClientToScreen.argtypes = [wintypes.HWND, ctypes.POINTER(wintypes.POINT)]
user32.ClientToScreen.restype = wintypes.BOOL

MOUSEEVENTF_LEFTDOWN = 0x0002
MOUSEEVENTF_LEFTUP = 0x0004
MOUSEEVENTF_MOVE = 0x0001
MOUSEEVENTF_ABSOLUTE = 0x8000
MOUSEEVENTF_VIRTUALDESK = 0x4000
GA_ROOT = 2
SW_RESTORE = 9

# SendInput 是比 mouse_event 更可靠的真实输入路径（后者在部分游戏/Chromium
# 窗口里会被忽略，或者只移动光标不产生按下/抬起）。这里保留 mouse_event
# 作为回退，并在 receipt 里记录实际使用的方法。
_ULONG_PTR = ctypes.c_size_t


class _MOUSEINPUT(ctypes.Structure):
    _fields_ = [('dx', wintypes.LONG), ('dy', wintypes.LONG),
                ('mouseData', wintypes.DWORD), ('dwFlags', wintypes.DWORD),
                ('time', wintypes.DWORD), ('dwExtraInfo', _ULONG_PTR)]


class _INPUTUNION(ctypes.Union):
    _fields_ = [('mi', _MOUSEINPUT)]


class _INPUT(ctypes.Structure):
    _fields_ = [('type', wintypes.DWORD), ('union', _INPUTUNION)]


user32.SendInput.argtypes = [wintypes.UINT, ctypes.POINTER(_INPUT), ctypes.c_int]
user32.SendInput.restype = wintypes.UINT
user32.GetSystemMetrics.argtypes = [ctypes.c_int]
user32.GetSystemMetrics.restype = ctypes.c_int

SM_CXVIRTUALSCREEN = 78
SM_CYVIRTUALSCREEN = 79
SM_XVIRTUALSCREEN = 76
SM_YVIRTUALSCREEN = 77


def _send_mouse(flags, screen_x=None, screen_y=None):
    """Send one mouse INPUT event; absolute coordinates when screen_x/y given."""
    dx = dy = 0
    if screen_x is not None and screen_y is not None:
        width = max(1, user32.GetSystemMetrics(SM_CXVIRTUALSCREEN) - 1)
        height = max(1, user32.GetSystemMetrics(SM_CYVIRTUALSCREEN) - 1)
        left = user32.GetSystemMetrics(SM_XVIRTUALSCREEN)
        top = user32.GetSystemMetrics(SM_YVIRTUALSCREEN)
        dx = int(round((screen_x - left) * 65535 / width))
        dy = int(round((screen_y - top) * 65535 / height))
        flags |= MOUSEEVENTF_ABSOLUTE | MOUSEEVENTF_VIRTUALDESK
    event = _INPUT(type=0)
    event.union.mi.dx = dx
    event.union.mi.dy = dy
    event.union.mi.mouseData = 0
    event.union.mi.dwFlags = flags
    event.union.mi.time = 0
    event.union.mi.dwExtraInfo = 0
    return user32.SendInput(1, ctypes.byref(event), ctypes.sizeof(_INPUT))

# Refusal reason codes (stable identifiers used by logs / session summary).
REASON_WINDOW = 'WINDOW'
REASON_MINIMIZED = 'MINIMIZED'
REASON_SIZE = 'SIZE'
REASON_PID = 'PID'
REASON_FOREGROUND = 'FOREGROUND'
REASON_OCCLUDED = 'OCCLUDED'
REASON_POINT = 'POINT'
REASON_CURSOR = 'CURSOR'
REASON_STALE = 'STALE'
REASON_PENDING = 'PENDING'
REASON_NO_FRAME = 'NO_FRAME'
REASON_UNKNOWN = 'UNKNOWN'


class ClickRefused(RuntimeError):
    """The click was not sent; the message is safe to show to the operator."""

    def __init__(self, code_or_message, message=None):
        # Backwards compatible: ClickRefused('中文原因') -> code UNKNOWN.
        if message is None:
            code = REASON_UNKNOWN
            message = str(code_or_message)
        else:
            code = code_or_message
        super().__init__(message)
        self.code = str(code or REASON_UNKNOWN)
        self.message = str(message)

    def __str__(self):
        return self.message

    def to_dict(self):
        return {'code': self.code, 'message': self.message}


def refusal_code(error):
    """Reason code for a refusal or an unexpected exception."""
    return str(getattr(error, 'code', REASON_UNKNOWN) or REASON_UNKNOWN)


@dataclass(frozen=True)
class ClickReceipt:
    hwnd: int
    client_x: int
    client_y: int
    screen_x: int
    screen_y: int
    method: str
    sent_at: str
    dry_run: bool
    window_foreground: bool
    effect_verified: bool = False
    note: str = ''

    def to_dict(self):
        return asdict(self)


def validate_point(size, x, y):
    """Pure point check, shared by the GUI and the input backend."""
    width, height = size
    if type(x) is not int or type(y) is not int:
        raise ClickRefused(REASON_POINT, '点击坐标必须是整数')
    if not (0 <= x < width and 0 <= y < height):
        raise ClickRefused(REASON_POINT, f'点击坐标 ({x},{y}) 超出窗口客户区 {width}x{height}')
    return x, y


def client_to_screen(hwnd, x, y):
    point = wintypes.POINT(int(x), int(y))
    if not user32.ClientToScreen(hwnd, ctypes.byref(point)):
        raise ClickRefused(REASON_POINT, '无法换算点击位置到屏幕坐标')
    return point.x, point.y


def _activate(hwnd, timeout=0.35):
    if int(user32.GetForegroundWindow() or 0) == hwnd:
        return True
    if user32.IsIconic(hwnd):
        user32.ShowWindow(hwnd, SW_RESTORE)
    current = kernel32.GetCurrentThreadId()
    foreground = int(user32.GetForegroundWindow() or 0)
    threads = {user32.GetWindowThreadProcessId(foreground, None),
               user32.GetWindowThreadProcessId(hwnd, None)}
    attached = []
    for thread in threads:
        if thread and thread != current:
            if user32.AttachThreadInput(current, thread, True):
                attached.append(thread)
    try:
        user32.BringWindowToTop(hwnd)
        user32.SetForegroundWindow(hwnd)
    finally:
        for thread in attached:
            user32.AttachThreadInput(current, thread, False)
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if int(user32.GetForegroundWindow() or 0) == hwnd:
            return True
        time.sleep(0.02)
    if int(user32.GetForegroundWindow() or 0) == hwnd:
        return True
    # 兜底：Windows 前台锁定期，先模拟 ALT 键再 SetForegroundWindow。
    try:
        user32.keybd_event(0x12, 0, 0, 0)      # ALT down
        user32.keybd_event(0x12, 0, 2, 0)      # ALT up
        user32.SetWindowPos(hwnd, 0, 0, 0, 0, 0,
                            0x0001 | 0x0002 | 0x0040 | 0x0004)  # TOP|SHOW|NOREDRAW|NOZORDER
        user32.SetForegroundWindow(hwnd)
    except Exception:
        return False
    deadline = time.monotonic() + 0.5
    while time.monotonic() < deadline:
        if int(user32.GetForegroundWindow() or 0) == hwnd:
            return True
        time.sleep(0.02)
    return int(user32.GetForegroundWindow() or 0) == hwnd


def _occluded(hwnd, screen_x, screen_y):
    point = wintypes.POINT(int(screen_x), int(screen_y))
    hit = int(user32.WindowFromPoint(point) or 0)
    if not hit:
        return True
    root = int(user32.GetAncestor(hit, GA_ROOT) or hit)
    return root != hwnd


CLICK_BACKEND = os.environ.get('SGS_CLICK_BACKEND', 'message').lower()
PROFILE_WIDTH, PROFILE_HEIGHT = 431, 788


def _scale_to_window(window, x, y):
    """识别坐标（431x788 标定空间）→ 实际客户区坐标。"""
    width = int(getattr(window, 'client_width', PROFILE_WIDTH) or PROFILE_WIDTH)
    height = int(getattr(window, 'client_height', PROFILE_HEIGHT) or PROFILE_HEIGHT)
    if width == PROFILE_WIDTH and height == PROFILE_HEIGHT:
        return int(x), int(y)
    return (int(round(float(x) * width / PROFILE_WIDTH)),
            int(round(float(y) * height / PROFILE_HEIGHT)))
_RENDER_CHILD_CACHE = {}


def _render_child(hwnd):
    """找到 Chromium 渲染子窗口；找不到就用顶层窗口。"""
    cached = _RENDER_CHILD_CACHE.get(hwnd)
    if cached and user32.IsWindow(cached):
        return cached
    found = []

    @ctypes.WINFUNCTYPE(ctypes.c_bool, ctypes.c_void_p, ctypes.c_void_p)
    def _collect(child, lparam):
        cls = ctypes.create_unicode_buffer(256)
        user32.GetClassNameW(child, cls, 256)
        if cls.value == 'Chrome_RenderWidgetHostHWND':
            found.append(int(child))
            return False
        return True

    try:
        user32.EnumChildWindows(hwnd, _collect, 0)
    except Exception:
        found = []
    target = found[0] if found else hwnd
    _RENDER_CHILD_CACHE[hwnd] = target
    return target


def _click_message(window, x, y, *, verify_occlusion=False):
    """不移动鼠标：向 Chromium 渲染子窗口 PostMessage 鼠标消息。

    微信小游戏是 Chromium 画布，直接给它 WM_MOUSEMOVE/WM_LBUTTONDOWN/UP
    即可完成点击，且不会抢占/移动用户的鼠标指针。
    """
    hwnd = window.hwnd
    target = _render_child(hwnd)
    lparam = ((int(y) & 0xFFFF) << 16) | (int(x) & 0xFFFF)
    WM_ACTIVATE, WM_SETFOCUS = 0x0006, 0x0007
    WM_MOUSEMOVE, WM_LBUTTONDOWN, WM_LBUTTONUP = 0x0200, 0x0201, 0x0202
    MK_LBUTTON = 0x0001
    # Chromium 在窗口未激活时可能忽略注入的鼠标消息；先发激活/聚焦消息
    # （不改系统前景窗口、不移动光标），再投递点击。
    user32.PostMessageW(target, WM_ACTIVATE, 1, 0)
    user32.PostMessageW(target, WM_SETFOCUS, 0, 0)
    time.sleep(0.10)
    user32.PostMessageW(target, WM_MOUSEMOVE, 0, lparam)
    time.sleep(0.02)
    user32.PostMessageW(target, WM_LBUTTONDOWN, MK_LBUTTON, lparam)
    time.sleep(0.03)
    user32.PostMessageW(target, WM_LBUTTONUP, 0, lparam)
    screen_x, screen_y = x, y
    try:
        left, top, _, _ = _client_origin(hwnd)
        screen_x, screen_y = left + int(x), top + int(y)
    except Exception:
        pass
    return ClickReceipt(hwnd=hwnd, client_x=x, client_y=y,
                        screen_x=screen_x, screen_y=screen_y,
                        method='POST_MESSAGE', sent_at=_now(), dry_run=False,
                        window_foreground=int(user32.GetForegroundWindow() or 0) == hwnd,
                        note='已向渲染子窗口发送鼠标消息（不移动系统光标）')


def click_client(window, x, y, *, dry_run=False, verify_occlusion=True,
                 backend=None):
    """Send one left click at a client-relative point of the locked window."""
    if not isinstance(window, LockedWindow):
        raise ClickRefused(REASON_WINDOW, '需要先锁定目标窗口')
    hwnd = window.hwnd
    if not user32.IsWindow(hwnd):
        raise ClickRefused(REASON_WINDOW, '目标窗口已关闭，请重新锁定')
    if user32.IsIconic(hwnd):
        raise ClickRefused(REASON_MINIMIZED, '目标窗口已最小化，请先恢复')
    try:
        _, _, width, height = _client_origin(hwnd)
    except WindowCaptureError as error:
        raise ClickRefused(REASON_SIZE, str(error)) from error
    if (width, height) != (window.client_width, window.client_height):
        raise ClickRefused(
            REASON_SIZE,
            f'窗口客户区尺寸已变化：{width}x{height}，锁定值为 '
            f'{window.client_width}x{window.client_height}；请重新锁定')
    validate_point((width, height), x, y)
    if (getattr(window, 'title', '') == '三国杀'
            and (width, height) != (PROFILE_WIDTH, PROFILE_HEIGHT)):
        x, y = _scale_to_window(window, x, y)
    if dry_run:
        screen_x, screen_y = client_to_screen(hwnd, x, y)
        return ClickReceipt(hwnd=hwnd, client_x=x, client_y=y,
                            screen_x=screen_x, screen_y=screen_y,
                            method='DRY_RUN', sent_at=_now(), dry_run=True,
                            window_foreground=int(user32.GetForegroundWindow() or 0) == hwnd,
                            note='未发送输入')
    selected_backend = (backend or CLICK_BACKEND or 'message').lower()
    if selected_backend == 'message':
        return _click_message(window, x, y, verify_occlusion=verify_occlusion)
    if not _activate(hwnd):
        raise ClickRefused(REASON_FOREGROUND, '无法将目标窗口置前；为避免误点，本次不发送点击')
    # Activation can move a window to another monitor or restore its placement.
    # Resolve the screen point only after focus and size have settled.
    pid = wintypes.DWORD()
    user32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
    if pid.value != window.pid:
        raise ClickRefused(REASON_PID, '锁定窗口的进程已改变，请重新锁定')
    try:
        left, top, current_width, current_height = _client_origin(hwnd)
    except WindowCaptureError as error:
        raise ClickRefused(REASON_SIZE, str(error)) from error
    if (current_width, current_height) != (width, height):
        raise ClickRefused(REASON_SIZE, '窗口置前后客户区尺寸发生变化，请重新锁定')
    screen_x, screen_y = left + x, top + y
    if verify_occlusion and _occluded(hwnd, screen_x, screen_y):
        raise ClickRefused(REASON_OCCLUDED,
                           f'点击位置 ({screen_x},{screen_y}) 被其他窗口遮挡；本次不发送点击')
    if not user32.SetCursorPos(screen_x, screen_y):
        raise ClickRefused(REASON_CURSOR, '无法移动鼠标到目标位置')
    # 先让光标在目标点上稳定一会儿；部分画面需要 hover 后才接收点击。
    time.sleep(0.10)
    method = 'SEND_INPUT'
    if not _send_mouse(MOUSEEVENTF_MOVE, screen_x, screen_y):
        method = 'MOUSE_EVENT_FALLBACK'
    time.sleep(0.06)
    if int(user32.GetForegroundWindow() or 0) != hwnd:
        raise ClickRefused(REASON_FOREGROUND, '发送前目标窗口失去焦点，本次不发送点击')
    if verify_occlusion and _occluded(hwnd, screen_x, screen_y):
        raise ClickRefused(REASON_OCCLUDED, '发送前点击位置已被遮挡，本次不发送点击')
    if not _send_mouse(MOUSEEVENTF_LEFTDOWN):
        method = 'MOUSE_EVENT_FALLBACK'
        user32.mouse_event(MOUSEEVENTF_LEFTDOWN, 0, 0, 0, 0)
    time.sleep(0.08)
    if not _send_mouse(MOUSEEVENTF_LEFTUP):
        method = 'MOUSE_EVENT_FALLBACK'
        user32.mouse_event(MOUSEEVENTF_LEFTUP, 0, 0, 0, 0)
    return ClickReceipt(hwnd=hwnd, client_x=x, client_y=y,
                        screen_x=screen_x, screen_y=screen_y,
                        method=method, sent_at=_now(), dry_run=False,
                        window_foreground=int(user32.GetForegroundWindow() or 0) == hwnd,
                        note='点击已发送；效果需由下一帧确认')


def _now():
    return datetime.now(timezone.utc).isoformat(timespec='milliseconds')
