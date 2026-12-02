"""稳定性监督器：让“实机识别 + 本地世界模型决策”成为可自愈的一体化服务。

职责：
- 等游戏窗口出现并保证 431x788（识别按此尺寸）；
- 启动/重启 live_app（崩溃、心跳超时、窗口丢失后都会自动拉起）；
- 默认不再启动新月杀影子引擎：决策与世界推进使用本地世界模型
  （需要旧影子引擎做对照时显式设置 SGS_ENGINE=1）；
- 全程写监督日志；磁盘不足时告警。
"""
from __future__ import annotations

import json
import subprocess
import sys
import time
from datetime import datetime
from pathlib import Path

ROOT = Path(r"D:\sgs")
RECORD = ROOT / "对局记录"
LOG = RECORD / "监督日志.txt"
PROFILE = (431, 788)
LIVE_HEARTBEAT_STALE = 12.0   # 秒：心跳超过该值视为卡死
WINDOW_WAIT_LOG_EVERY = 60.0  # 秒：等待窗口时日志频率


def log(msg):
    line = f"{datetime.now().strftime('%H:%M:%S')} {msg}"
    print(line, flush=True)
    try:
        RECORD.mkdir(parents=True, exist_ok=True)
        with LOG.open("a", encoding="utf-8") as f:
            f.write(line + "\n")
    except OSError:
        pass


def _windows():
    sys.path.insert(0, str(ROOT))
    from sgs_core.app.live_capture import list_windows
    return list_windows()


def find_game():
    try:
        for w in _windows():
            if w.title == "三国杀" and not w.minimized:
                return w
    except Exception:
        pass
    return None


def ensure_size(win):
    """识别按 431x788 标定；窗口尺寸不同不再强行 resize（微信会限制尺寸），
    由截图归一化 + 点击坐标缩放兼容任意客户区尺寸。"""
    size = tuple(win.client_size or ())
    if size and size != PROFILE:
        log(f"窗口尺寸 {size}（将按 {PROFILE} 归一化识别、点击坐标反向缩放）")
    return win


def _detached(cmd, env=None):
    flags = getattr(subprocess, "DETACHED_PROCESS", 0) | getattr(
        subprocess, "CREATE_NEW_PROCESS_GROUP", 0)
    out = (ROOT / "临时文件" / "supervisor_child_out.txt").open("a", encoding="utf-8")
    err = (ROOT / "临时文件" / "supervisor_child_err.txt").open("a", encoding="utf-8")
    run_env = None
    if env:
        import os as _os
        run_env = dict(_os.environ)
        run_env.update(env)
    return subprocess.Popen(cmd, cwd=str(ROOT), stdout=out, stderr=err,
                            creationflags=flags, env=run_env)


def _kill(proc):
    if proc is None:
        return
    try:
        if proc.poll() is None:
            subprocess.run(["taskkill", "/PID", str(proc.pid), "/F"],
                           capture_output=True, timeout=15)
    except Exception:
        pass


def _kill_python_matching(patterns):
    script = (
        "Get-CimInstance Win32_Process -Filter \"Name='python.exe'\" | "
        "Where-Object { " + " -or ".join(
            f"$_.CommandLine -match '{p}'" for p in patterns) + " } | "
        "ForEach-Object { Stop-Process -Id $_.ProcessId -Force }")
    try:
        subprocess.run(["pwsh", "-NoProfile", "-Command", script],
                       capture_output=True, timeout=30)
    except Exception:
        pass


def newest_session(after_ts):
    if not RECORD.exists():
        return None
    best = None
    for d in RECORD.iterdir():
        if not d.is_dir():
            continue
        hb = d / "heartbeat.json"
        try:
            mtime = (hb if hb.exists() else d / "latest-runner.json").stat().st_mtime
        except OSError:
            continue
        if mtime < after_ts - 5:
            continue
        if best is None or mtime > best[0]:
            best = (mtime, d)
    return None if best is None else best[1]


def heartbeat_age(session):
    try:
        row = json.loads((session / "heartbeat.json").read_text(encoding="utf-8"))
        return time.time() - float(row.get("at") or 0), row
    except Exception:
        return None, None


def start_live():
    log("启动 live_app")
    return _detached([sys.executable, "-X", "utf8", "-m", "sgs_core.app.live_app",
                      "--save-frames", "match", "--max-saved-frames", "4000",
                      "--ui-fallback", "--auto-start", "--auto-click",
                      "--max-clicks", "400"])


def start_shadow(session):
    log(f"启动 shadow: {session.name}")
    return _detached([sys.executable, "-X", "utf8", r"ltk引擎\shadow_match.py",
                      "--live", str(session), "--from-start",
                      "--max-seconds", "3600", "--hold-seconds", "0.2",
                      "--out-dir", str(session)],
                     env={"SGS_ALGORITHM": "1"})


def _kill_node_engine():
    """清掉可能残留的新月杀 node 服务：本地世界模型模式不需要它。"""
    script = (
        "Get-CimInstance Win32_Process -Filter \"Name='node.exe'\" | "
        "Where-Object { $_.CommandLine -match 'ltk_service|shadow_match' } | "
        "ForEach-Object { Stop-Process -Id $_.ProcessId -Force }")
    for shell in ("pwsh", "powershell"):
        try:
            subprocess.run([shell, "-NoProfile", "-Command", script],
                           capture_output=True, timeout=30)
            return
        except Exception:
            continue


def disk_free_gb():
    try:
        import shutil
        return shutil.disk_usage(str(ROOT)).free / 1024 ** 3
    except Exception:
        return 999.0


def main(max_hours=8.0):
    import os
    os.environ.setdefault('SGS_SIMPLE', '1')  # 默认稳定小核心；完整策略用 SGS_SIMPLE=0
    # 决策权在算法层：默认本地世界模型，不再启动新月杀影子引擎。
    # 需要旧影子引擎做对照时显式设置 SGS_ENGINE=1。
    engine_enabled = os.environ.get('SGS_ENGINE', '0') != '0'
    engine_off_logged = False
    log(f"===== 监督器启动（简单模式={os.environ.get('SGS_SIMPLE')}，"
        f"引擎={'开' if engine_enabled else '关'}）=====")
    _kill_python_matching(["live_app", "shadow_match", "watch_start", "run_with_ai"])
    _kill_node_engine()
    deadline = time.time() + max_hours * 3600
    live_proc = None
    shadow_proc = None
    session = None
    last_wait_log = 0.0
    disk_warned = 0.0
    while time.time() < deadline:
        win = find_game()
        if win is None:
            if live_proc is not None or shadow_proc is not None:
                log("游戏窗口消失：停止子进程并等待窗口恢复")
                _kill(live_proc)
                _kill(shadow_proc)
                live_proc = shadow_proc = None
                session = None
            if time.time() - last_wait_log > WINDOW_WAIT_LOG_EVERY:
                last_wait_log = time.time()
                log("等待三国杀窗口…")
            time.sleep(2)
            continue
        win = ensure_size(win)
        # live_app 存活检查
        live_dead = live_proc is None or live_proc.poll() is not None
        hb_age = None
        if session is not None:
            hb_age, _ = heartbeat_age(session)
        stalled = hb_age is not None and hb_age > LIVE_HEARTBEAT_STALE
        if live_dead or stalled:
            if stalled:
                log(f"live_app 心跳超时（{hb_age:.1f}s）：重启")
                _kill(live_proc)
            elif live_proc is not None:
                # 快速退出（窗口关闭/抢焦点失败）→ 退避，避免刷出大量空会话。
                quick_exit = (time.time() - getattr(sys.modules[__name__],
                                                   '_live_started_at', 0.0)) < 25.0
                if quick_exit:
                    log("live_app 启动后快速退出：退避 10s 再试")
                    _kill(shadow_proc)
                    shadow_proc = None
                    session = None
                    time.sleep(10)
                    continue
                log("live_app 已退出：重启")
            _kill(shadow_proc)
            shadow_proc = None
            session = None
            started = time.time()
            live_proc = start_live()
            sys.modules[__name__]._live_started_at = time.time()
            for _ in range(40):
                time.sleep(1.5)
                session = newest_session(started)
                if session is not None:
                    break
            if session is None:
                log("等不到实机会话，重试")
                _kill(live_proc)
                live_proc = None
                time.sleep(2)
                continue
            log(f"实机会话就绪: {session.name}")
            if engine_enabled:
                shadow_proc = start_shadow(session)
            else:
                shadow_proc = None
        else:
            latest = newest_session(time.time() - 30)
            if latest is not None and session is not None and latest != session:
                log(f"检测到新会话 {latest.name}：对齐")
                _kill(shadow_proc)
                shadow_proc = None
                session = latest
                if engine_enabled:
                    shadow_proc = start_shadow(session)
            elif session is not None and shadow_proc is not None \
                    and shadow_proc.poll() is None:
                # 只有“对局进行中 + 长时间无输出”才重启影子；大厅/选将/结算等待时
                # 影子本来就没有输出，不能反复重启（会连累 node 服务不停重启）。
                stage = None
                try:
                    hb = (session / "heartbeat.json").read_text(encoding="utf-8")
                    stage = json.loads(hb).get("stage")
                except Exception:
                    pass
                combat = stage in ('PLAY', 'DISCARD_SELECTION', 'SELECT_TARGET',
                                   'SELECT_CARD', 'PROMPT_PANEL', 'SKILL_PROMPT',
                                   'CARD_PICK', 'DEAD_SPECTATING')
                newest = 0.0
                for name in ("AI建议.jsonl", "模拟引擎日志.txt"):
                    try:
                        newest = max(newest, (session / name).stat().st_mtime)
                    except OSError:
                        pass
                last_restart = getattr(sys.modules[__name__], '_last_shadow_restart', 0.0)
                now = time.time()
                if (engine_enabled and combat and now - last_restart > 120.0
                        and now - newest > 60.0):
                    log(f"对局中影子输出停滞 >60s（{stage}）：重启影子对齐")
                    _kill(shadow_proc)
                    shadow_proc = start_shadow(session)
                    sys.modules[__name__]._last_shadow_restart = now
            elif engine_enabled and (shadow_proc is None
                                     or shadow_proc.poll() is not None):
                # 重启退避：影子刚启动就退出时，120s 内不再反复拉起（避免 node 刷屏）。
                last_try = getattr(sys.modules[__name__], '_shadow_attempt_at', 0.0)
                if time.time() - last_try > 120.0:
                    log("shadow 未运行：按当前会话启动")
                    shadow_proc = start_shadow(session) if session else None
                    sys.modules[__name__]._shadow_attempt_at = time.time()
        if time.time() - disk_warned > 600:
            free = disk_free_gb()
            if free < 2.0:
                disk_warned = time.time()
                log(f"警告：磁盘剩余 {free:.2f}GB，低于 2GB 将停止录帧")
        time.sleep(2)
    log("===== 监督器到时退出 =====")
    _kill(live_proc)
    _kill(shadow_proc)


if __name__ == "__main__":
    hours = 8.0
    if len(sys.argv) > 2 and sys.argv[1] == "--max-hours":
        try:
            hours = float(sys.argv[2])
        except ValueError:
            pass
    main(hours)
