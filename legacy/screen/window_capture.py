from sgs_core.paths import PROJECT_ROOT  # noqa: E402
"""Read-only window discovery and the existing screenshot helper. No input APIs."""
import ctypes
import json
import os
from pathlib import Path
import subprocess

ROOT=PROJECT_ROOT


def game_window(title='三国杀'):
    if os.name!='nt':raise RuntimeError('实时窗口采集需要 Windows；可用导入图片验证离线流程')
    from ctypes import wintypes
    user=ctypes.WinDLL('user32',use_last_error=True)
    user.GetForegroundWindow.restype=wintypes.HWND
    user.GetWindowTextW.argtypes=[wintypes.HWND,wintypes.LPWSTR,ctypes.c_int]
    user.IsWindowVisible.argtypes=[wintypes.HWND];user.IsIconic.argtypes=[wintypes.HWND]
    found=[]
    callback=ctypes.WINFUNCTYPE(wintypes.BOOL,wintypes.HWND,wintypes.LPARAM)
    def collect(handle,_):
        text=ctypes.create_unicode_buffer(512);user.GetWindowTextW(handle,text,len(text))
        if text.value==title and user.IsWindowVisible(handle):
            found.append({'handle':int(handle),'minimized':bool(user.IsIconic(handle))})
        return True
    user.EnumWindows(callback(collect),0)
    if len(found)!=1:raise RuntimeError('未找到唯一的“三国杀”窗口')
    value=found[0]
    if value['minimized']:raise RuntimeError('游戏窗口已最小化')
    if int(user.GetForegroundWindow() or 0)!=value['handle']:
        raise RuntimeError('等待游戏窗口置前；切到查看器时暂停截屏，避免采到遮挡内容')
    return value


class WindowCapture:
    def __init__(self, output):
        self.output=Path(output);self.output.mkdir(parents=True,exist_ok=True);self.child=None;self.sequence=0

    def capture(self):
        window=game_window()
        if self.child is None or self.child.poll() is not None:
            self.child=subprocess.Popen(['powershell','-NoProfile','-ExecutionPolicy','Bypass','-File',
                str(ROOT/'脚本/capture_worker.ps1'),'-OutputDirectory',str(self.output)],
                stdin=subprocess.PIPE,stdout=subprocess.PIPE,stderr=subprocess.DEVNULL,
                text=True,encoding='utf-8',creationflags=getattr(subprocess,'CREATE_NO_WINDOW',0))
        self.sequence+=1
        self.child.stdin.write(json.dumps({'operation':'capture','id':self.sequence,'window_handle':window['handle']})+'\n')
        self.child.stdin.flush();response=json.loads(self.child.stdout.readline())
        if not response.get('ok'):raise RuntimeError(response.get('error','截图失败'))
        if game_window()['handle']!=window['handle']:raise RuntimeError('采集期间窗口变化，本帧不参与识别')
        return Path(response['path'])

    def close(self):
        if self.child and self.child.poll() is None:
            try:self.child.stdin.write('{"operation":"stop"}\n');self.child.stdin.flush();self.child.wait(timeout=3)
            except (OSError,subprocess.TimeoutExpired):self.child.terminate()
