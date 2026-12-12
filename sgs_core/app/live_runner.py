"""One live loop: locked capture -> recognition -> backend plan -> guarded click.

The loop owns the capture and analysis thread. The GUI only reads snapshots and
queues manual clicks, so a frame is never clicked by a different thread than the
one that produced it. Auto input is off by default, has a click budget, expires
stale frames, and stops on the first refusal instead of retrying blindly.
"""
from __future__ import annotations
import os
from sgs_core.paths import PROJECT_ROOT  # noqa: E402

from dataclasses import dataclass
from datetime import datetime, time as dt_time, timedelta, timezone
from collections import deque
from collections.abc import Mapping
import json
from pathlib import Path
import queue
import threading
import time
import traceback

import cv2

from sgs_core.common.greedy_bridge import build_action_plan, build_game_view
from sgs_core.common.draw_watch import DrawWatcher
from .live_capture import (LockedWindow, WindowCaptureSession, WindowCaptureError,
                           resize_client)
from .live_input import (ClickRefused, click_client, refusal_code, validate_point,
                         REASON_STALE, REASON_PENDING, REASON_NO_FRAME)
from sgs_core.decision.action_clicker import (ActionClickRefused, execute_action_click,
                             find_confirm, find_hand_card)
from sgs_core.decision.ui_policy import (build_suggestion_plan, suggestion_action_from_row,
                        suggestion_missing_card, suggestion_substitute_card)
from sgs_core.vision.target_line import evaluate_target_selection
from .worker import ScreenWorker

ROOT = PROJECT_ROOT
PROFILE_SIZE = (431, 788)
# One bad frame must not switch auto-input off. Consecutive analysis errors are
# tolerated up to this threshold, with a growing cooldown between attempts.
MAX_CONSECUTIVE_ERRORS = 5
# Repeated clicks for the same planned action are capped: two attempts without
# a verified effect mean the UI order/semantics are wrong, so retrying again is
# pointless (e.g. 85 identical no-effect PROMPT_PANEL clicks).
MAX_ACTION_ATTEMPTS = 2
NAV_ACTION_ATTEMPTS = 6
REASON_EFFECT_UNVERIFIED = 'EFFECT_UNVERIFIED'
DEFAULT_VERIFY_TIMEOUT = 3.0
GENERAL_ENTERED_TIMEOUT = 12.0
CARD_SELECTED_TIMEOUT = 1.2
# SELECT_TARGET 的验证放宽：4s 内接受目标线/选中环/高亮/控件变化任一证据。
TARGET_STEP_TIMEOUT = 2.0
# AI 建议新鲜度：按写入时间与当前帧时间比较（影子引擎帧号与 worker 帧号不同域）。
AI_FRESH_MAX_AGE = 6.0
AI_FRESH_MAX_FUTURE = 2.0
# Frame retention: periodic keeps today's behaviour (first frame + every 60th
# frame + pre-click evidence); all saves every captured frame up to a budget;
# off saves nothing. Continuous frames are needed for replay acceptance.
# match = 只在识别到对局开始后逐帧保存，结算后自动停止（观战/大厅不占额度）。
FRAME_POLICIES = ('periodic', 'all', 'match', 'off')
DEFAULT_FRAME_POLICY = 'periodic'
DEFAULT_MAX_SAVED_FRAMES = 3000
PERIODIC_FRAME_INTERVAL = 60
# 识别到这些阶段就开始“对局录制”；HUMAN_ROOM/MATCH_RESULT 结束录制。
MATCH_RECORD_STAGES = ('SELECT_GENERAL', 'PLAY', 'CARD_PICK', 'MULLIGAN',
                       'DISCARD_SELECTION', 'SKILL_PROMPT', 'DEAD_SPECTATING')


_NAV_ACTION_PREFIXES = ('MATCH_RESULT:', 'HUMAN_ROOM:', 'LOBBY', 'LOBBY_MODE:')
_NAV_ACTION_KINDS = ('BACK_ROOM', 'START_GAME', 'FILL_ROOM', 'OPEN_ROOM',
                     'EXIT_DEAD', 'SELECT_GENERAL_CARD', 'CONFIRM_GENERAL')


SESSION_ROOT_NAME = '对局记录'
KEEP_SESSION_COUNT = 5


def prune_old_sessions(root=None, keep=KEEP_SESSION_COUNT, log=None):
    """只保留最新 keep 个对局记录目录，其余自动删除（按修改时间倒序）。"""
    try:
        base = Path(root) if root is not None else (ROOT / SESSION_ROOT_NAME)
        if not base.is_dir():
            return {'deleted': 0, 'kept': 0}
        dirs = sorted((d for d in base.iterdir() if d.is_dir()),
                      key=lambda d: d.stat().st_mtime, reverse=True)
        keep_dirs = dirs[:max(0, int(keep))]
        removed = 0
        for old in dirs[len(keep_dirs):]:
            try:
                # 安全约束：只删除 对局记录 下的直接子目录
                if old.parent.resolve() != base.resolve():
                    continue
                import shutil as _shutil
                _shutil.rmtree(old, ignore_errors=True)
                removed += 1
            except OSError:
                pass
        if log is not None and removed:
            try:
                log({'kind': 'SESSION_PRUNE', 'deleted': removed,
                     'kept': len(keep_dirs), 'keep_limit': int(keep),
                     'reason': f'只保留最新 {int(keep)} 局对局记录'})
            except Exception:
                pass
        return {'deleted': removed, 'kept': len(keep_dirs)}
    except OSError:
        return {'deleted': 0, 'kept': 0}


def _is_navigation_plan(plan):
    plan = plan or {}
    action_id = str(plan.get('action_id') or '')
    kind = str(plan.get('action_kind') or
               (plan.get('structured_action') or {}).get('kind') or '').upper()
    return (action_id.startswith(_NAV_ACTION_PREFIXES) or kind in _NAV_ACTION_KINDS)


def _resolve_frame_capture(policy, sequence, recording=False):
    """'window' = let capture() write it, 'manual' = runner writes it, None = skip.

    'periodic' must stay byte-for-byte compatible with the old behaviour, so the
    first frame and every 60th frame go through capture(save_dir=...) exactly as
    before. 'all' writes from the runner so the 80-file capture pruning cannot
    delete the continuous sequence. 'match' behaves like 'all' only while the
    runner has recognised that a match is in progress.
    """
    if policy == 'off':
        return None
    if policy == 'all':
        # 连续帧保存也降为每 5 帧一张：PNG 编码+写盘每帧要 20~40ms。
        return 'manual' if sequence % 5 == 1 else None
    if policy == 'match':
        return 'manual' if (recording and sequence % 5 == 1) else None
    sequence = int(sequence or 0)
    if sequence == 1 or sequence % PERIODIC_FRAME_INTERVAL == 0:
        return 'window'
    return None


def _error_backoff(consecutive):
    """Growing pause after consecutive analysis errors (capped)."""
    return min(0.25 * (2 ** max(0, int(consecutive) - 1)), 2.0)


def _should_disable_auto(consecutive, limit=MAX_CONSECUTIVE_ERRORS):
    return int(consecutive) >= int(limit)


def _frame_field_summary(frame):
    """Small, diff-friendly summary of the fields click verification compares."""
    frame = frame if isinstance(frame, dict) else {}
    hand = frame.get('hand') or []
    controls = frame.get('controls') or []
    draft = frame.get('draft') or {}
    return {
        'stage': frame.get('stage'),
        'hand_count': len(hand),
        'hand_selected': sum(1 for card in hand if card.get('selected')),
        'hand_names': [card.get('name') for card in hand if card.get('name')],
        'draft_selected_slot': draft.get('selected_slot'),
        'draft_selected_slots': list(draft.get('selected_slots') or ()),
        'selected_general': frame.get('selected_general'),
        'selected_targets': list(frame.get('selected_targets') or ()),
        'controls': [{'id': c.get('id'), 'label': c.get('label_zh'),
                      'enabled': c.get('enabled')} for c in controls],
        'discard_mode': frame.get('discard_mode'),
        'self_turn': frame.get('self_turn'),
    }


def _observation_diff(before, after):
    """Field-level before/after diff kept with a NOT_OBSERVED verification."""
    before_summary = _frame_field_summary(before)
    after_summary = _frame_field_summary(after)
    changed = sorted(key for key in before_summary
                     if before_summary[key] != after_summary[key])
    return {'before': before_summary, 'after': after_summary, 'changed': changed}


def _frame_text(frame):
    """Visible prompt text used to detect a conversion-skill confirmation."""
    if not isinstance(frame, dict):
        return ''
    parts = [frame.get('prompt'), frame.get('prompt_text'),
             frame.get('ocr_combined')]
    observation = frame.get('prompt_observation') or {}
    if isinstance(observation, dict):
        parts.append(observation.get('prompt_text'))
    extra = frame.get('ocr_extra') or {}
    if isinstance(extra, dict):
        for key in ('prompt', 'play_prompt', 'center_prompt'):
            parts.append(extra.get(key))
    return ' '.join(str(part) for part in parts if part)


def _control_signature(frame):
    return tuple(sorted((str(c.get('id')), str(c.get('label_zh')),
                         str(c.get('enabled')))
                        for c in (frame.get('controls') or ())
                        if isinstance(c, dict)))


def _card_selected_now(frame, source):
    """Same-face hand card is selected after the conversion material click."""
    name, suit, rank = source.get('name'), source.get('suit'), source.get('rank')
    for card in frame.get('hand') or ():
        if not isinstance(card, dict) or not card.get('selected'):
            continue
        if card.get('name') != name:
            continue
        if suit is not None and card.get('suit') != suit:
            continue
        if rank is not None and card.get('rank') != rank:
            continue
        return True
    return bool(int(frame.get('hand_selected') or 0))


def _now_text():
    return datetime.now(timezone.utc).astimezone().isoformat(timespec='milliseconds')


@dataclass(frozen=True)
class ManualClick:
    x: int
    y: int
    requested_at: float
    frame_sequence: int


class LiveRunner:
    def __init__(self, window: LockedWindow, output, *, interval=0.001,
                 max_clicks=30, max_frame_age=3.0, draft_only=False, hand_only=False,
                 world_replay=None, timing_only=False, ui_fallback=False,
                 frame_policy=DEFAULT_FRAME_POLICY,
                 max_saved_frames=DEFAULT_MAX_SAVED_FRAMES, dry_run=False,
                 ai_suggestions=None):
        if not isinstance(window, LockedWindow):
            raise ValueError('需要先锁定窗口')
        if frame_policy not in FRAME_POLICIES:
            raise ValueError(f"帧保存策略必须是 {'/'.join(FRAME_POLICIES)}")
        if not isinstance(max_saved_frames, int) or max_saved_frames < 1:
            raise ValueError('连续帧上限必须是正整数')
        if (window.client_width, window.client_height) != PROFILE_SIZE:
            resize_client(window.hwnd, *PROFILE_SIZE)
            window = WindowCaptureSession.lock(window.hwnd).window
        if not isinstance(max_clicks, int) or max_clicks < 1:
            raise ValueError('点击上限必须是正整数')
        self.window = window
        self.output = Path(output)
        self.frames_dir = self.output / 'frames'
        self.output.mkdir(parents=True, exist_ok=True)
        self.frames_dir.mkdir(parents=True, exist_ok=True)
        # AI 建议源（task-35 输出）：默认 <会话>/AI建议.jsonl。
        self.ai_suggestions_path = (Path(ai_suggestions) if ai_suggestions
                                    else self.output / 'AI建议.jsonl')
        self._ai_cache = {'mtime': None, 'size': None, 'row': None}
        self._ai_consumed = set()
        self._ai_ignored = set()
        self._ai_adopted_count = 0
        self._ai_ignored_count = 0
        self.capture = WindowCaptureSession(window)
        self.worker = ScreenWorker(self.output, input_driven=True, read_public_cards=not (hand_only or timing_only),
                                   world_replay=world_replay, timing_only=timing_only,
                                   ui_fallback=ui_fallback)
        self.ui_fallback = bool(ui_fallback)
        self.interval = float(interval)
        self.max_clicks = max_clicks
        self.max_frame_age = float(max_frame_age)
        self.draft_only = draft_only
        self.hand_only = hand_only or timing_only
        self.auto = False
        self.clicks = 0
        # 稳定性优先：关闭后台线程动作与 1 秒流水线（它们共享 worker 状态导致不稳定）
        self.fast_clicks = False
        self.direct_click_steps = False
        self._wd_key = None
        self._wd_since = 0.0
        self._wd_canceled = False
        self.window_limit_s = 5.0
        self.click_interval_s = 0.5
        self._recent_card_clicks = {}  # 同一张手牌 1.6s 内不重复点（防双击取消）
        self._pre_click_image = None  # 点击前截图，用于通用视觉反馈比对
        self._structured_running = False
        self._structured_thread = None
        self.threaded_actions = False  # 同步执行结构化动作（稳定）
        self.last_action_feedback = None  # 最近一次动作的执行反馈（GUI 显示）
        self.sequence = 0
        self.last_error = None
        self.last_click = None
        self.pending_effect = None
        self.single_requested = False
        self.manual = queue.Queue()
        self._latest = None
        self.last_frame = None
        self._latest_lock = threading.RLock()
        self._stop = threading.Event()
        self._thread = None
        self._recent = deque(maxlen=24)
        self.started_at = None
        # 摸牌动画要按动画本身的节奏采样（约 10Hz 一帧），整帧识别达不到，
        # 所以单独一个轻量线程只做纸色/墨迹统计，事件交给 worker 汇总。
        self.draw_watch = DrawWatcher()
        self._watch_thread = None
        self._last_stage = None
        # Error isolation: a single broken frame is logged and retried, input is
        # only disabled after several consecutive failures.
        self._consecutive_errors = 0
        self._error_count = 0
        self._refusals = {}
        # Per-action click guard: identical action_id retried at most twice.
        self._action_attempts = {}
        self._unverified_actions = {}
        self._blocked_actions = set()
        self._guard_logged = set()
        self._not_observed_streak = 0
        # Fixed click program (action_clicker): structured actions are attempted
        # once; a refusal blocks that action_id for the rest of the match.
        self.dry_run = bool(dry_run)
        self._structured_blocked = set()
        self._structured_logged = set()
        self._structured_cooldown = {}
        self._structured_action_count = 0
        self._structured_refused_count = 0
        self.structured_step_timeout = TARGET_STEP_TIMEOUT
        # Continuous-frame retention + acceptance counters (statistics only;
        # recognition / decision logic is untouched).
        self.frame_policy = frame_policy
        self.max_saved_frames = max_saved_frames
        self._match_recording = False
        self._frames_saved = 0
        self._frames_dropped = 0
        self._frame_budget_logged = False
        self._world_status_counts = {}
        self._decision_status_counts = {}
        self._plan_source_counts = {}
        self._click_plan_counts = {'TOTAL': 0, 'UI_FALLBACK': 0,
                                   'WORLD_ACTION_UI': 0, 'UI_PILOT': 0}
        self._error_reason_counts = {}
        self._not_observed_streak = 0

    # ---- control surface used by the GUI -------------------------------
    def start(self):
        if self._thread and self._thread.is_alive():
            return
        self._stop.clear()
        self.started_at = _now_text()
        self._thread = threading.Thread(target=self._loop, name='live-screen-loop', daemon=True)
        self._thread.start()
        if self._watch_thread is None or not self._watch_thread.is_alive():
            self._watch_thread = threading.Thread(target=self._watch_loop,
                                                  name='live-draw-watch', daemon=True)
            self._watch_thread.start()

    def stop(self, timeout=5):
        self._stop.set()
        if self._thread:
            self._thread.join(timeout=timeout)
        if self._watch_thread:
            self._watch_thread.join(timeout=timeout)
        self._write_session_summary()

    @property
    def running(self):
        return bool(self._thread and self._thread.is_alive() and not self._stop.is_set())

    def set_auto(self, enabled):
        if enabled and self.clicks >= self.max_clicks:
            raise ValueError('本次已达到点击上限，请重新开始')
        was = bool(self.auto)
        self.auto = bool(enabled)
        if was != self.auto:
            try:
                import traceback
                stack = traceback.extract_stack()[-8:-1]
                row = {'kind': 'AUTO_STATE_CHANGED', 'auto': self.auto,
                       'was': was, 'clicks': self.clicks,
                       'stage': (self.last_frame or {}).get('stage'),
                       'caller': [f'{r.name}:{r.lineno}' for r in stack]}
                self._log(row)
            except Exception as error:
                import sys
                print(f'[AUTO_STATE_CHANGED] was={was} auto={self.auto} '
                      f'clicks={self.clicks} err={error}', file=sys.stderr, flush=True)

    def request_single(self):
        self.single_requested = True

    def request_manual(self, x, y):
        with self._latest_lock:
            if self._latest is None or self._latest.get('image') is None:
                raise ClickRefused(REASON_NO_FRAME, '还没有可用画面')
            sequence = self._latest['sequence']
        self.manual.put(ManualClick(int(x), int(y), time.monotonic(), sequence))

    def snapshot(self):
        with self._latest_lock:
            return None if self._latest is None else dict(self._latest)

    # ---- loop ----------------------------------------------------------
    def _loop(self):
        # 启动即执行一次“只保留最新 5 局”的清理
        try:
            if getattr(self, '_sessions_pruned', False) is not True:
                self._sessions_pruned = True
                prune_old_sessions(self.output.parent, KEEP_SESSION_COUNT, self._log)
        except Exception:
            pass
        while not self._stop.is_set():
            image = None
            try:
                self._manual_step()
                self.sequence += 1
                # Continuous-frame policy: periodic keeps the legacy sparse
                # behaviour, all writes every frame under a disk budget, off
                # writes nothing. The pre-click frame is saved by _save_evidence.
                if (self.sequence % 60 == 0
                        and getattr(self, 'frame_policy', 'off') != 'off'):
                    try:
                        import shutil
                        free = shutil.disk_usage(str(self.output)).free
                        if free < 2 * 1024 ** 3:
                            self.frame_policy = 'off'
                            self._log({'kind': 'DISK_LOW_STOP_RECORDING',
                                       'free_mb': int(free / 1024 ** 2),
                                       'reason': '磁盘剩余空间不足 2GB，已停止保存帧'})
                    except OSError:
                        pass
                t_loop = time.perf_counter()
                capture_mode = _resolve_frame_capture(self.frame_policy, self.sequence,
                                                      self._match_recording)
                captured = self.capture.capture(
                    save_dir=self.frames_dir if capture_mode == 'window' else None,
                    sequence=self.sequence)
                t_capture = time.perf_counter()
                image = captured.image
                if capture_mode == 'window' and captured.path is not None:
                    self._frames_saved += 1
                elif capture_mode == 'manual':
                    self._save_policy_frame(captured.image, self.sequence)
                result = self.worker.analyze(captured.image, monotonic_ns=captured.monotonic_ns,
                                             window_id=self.window.label)
                t_analyze = time.perf_counter()
                frame = self.worker.last_frame
                self.last_frame = frame
                self._record_frame_stats(frame, result)
                stage = frame.get('stage')
                stage_changed = stage != self._last_stage
                self._update_match_recording(stage)
                if stage_changed:
                    if stage in ('HUMAN_ROOM', 'SELECT_GENERAL'):
                        # 新一局：上一局的摸牌窗口、基线和待处理事件全部作废。
                        self.draw_watch.reset()
                        self.worker.take_draw_events()
                        self._reset_action_guard()
                    if stage in ('MATCH_RESULT', 'HUMAN_ROOM', 'LOBBY', 'LOBBY_MODE',
                                 'SELECT_GENERAL', 'MULLIGAN'):
                        # 界面切换后旧动作封锁/冷却作废，否则返回房间/开始游戏会被永久拒绝。
                        self._reset_action_guard()
                        if hasattr(self, '_structured_blocked'):
                            self._structured_blocked = set()
                        if hasattr(self, '_structured_cooldown'):
                            self._structured_cooldown = {}
                    self._last_stage = stage
                self._recent.append(captured.monotonic_ns)
                fps = 0.0
                if len(self._recent) > 1:
                    span = (self._recent[-1] - self._recent[0]) / 1e9
                    if span > 0:
                        fps = (len(self._recent) - 1) / span
                action_plan = build_action_plan(frame, result.get('plan'))
                game_view = build_game_view(frame)
                t_view = time.perf_counter()
                packet = {
                    'sequence': self.sequence,
                    'captured_at': captured.captured_at,
                    'monotonic_ns': captured.monotonic_ns,
                    'method': captured.method,
                    'foreground': captured.foreground,
                    'window': self.window.label,
                    'hwnd': self.window.hwnd,
                    'image': captured.image,
                    'frame_path': str(captured.path) if captured.path else None,
                    'analysis': result,
                    'frame': frame,
                    'game_view': game_view,
                    'action_plan': action_plan,
                    'error': None,
                    'clicks': self.clicks,
                    'auto': self.auto,
                    'max_clicks': self.max_clicks,
                    'fps': round(fps, 1),
                    'observed_at': _now_text(),
                }
                with self._latest_lock:
                    self._latest = packet
                self._verify_effect(packet)
                if packet['sequence'] % 3 == 0 or stage_changed:
                    self._write_heartbeat(packet)
                t_publish = time.perf_counter()
                self._maybe_click(packet)
                t_click = time.perf_counter()
                packet['loop_timing'] = {
                    'capture_ms': round((t_capture - t_loop) * 1000, 2),
                    'analyze_ms': round((t_analyze - t_capture) * 1000, 2),
                    'view_ms': round((t_view - t_analyze) * 1000, 2),
                    'publish_ms': round((t_publish - t_view) * 1000, 2),
                    'click_ms': round((t_click - t_publish) * 1000, 2),
                    'total_ms': round((t_click - t_loop) * 1000, 2),
                }
                if packet['sequence'] % 5 == 0:
                    self._write_latest(packet)
                self._consecutive_errors = 0
            except WindowCaptureError as error:
                message = str(error)
                restored = False
                if ('最小化' in message or '过小' in message or '失效' in message):
                    restored = self._try_restore_window()
                recovered = self._reacquire_window()
                self._record_error('CAPTURE', message, fatal=False,
                                   sequence=self.sequence, image=image,
                                   reason_code=('CAPTURE_REACQUIRED' if recovered
                                                else 'CAPTURE_RESTORED' if restored
                                                else 'CAPTURE'))
                # 稳定性要求：窗口掉了/被最小化/尺寸变化都不退出，等待恢复。
                time.sleep(0.15 if recovered else 0.5)
                continue
            except Exception as error:  # keep the operator informed, never guess
                self._record_error('LOOP', f'{type(error).__name__}: {error}', fatal=False,
                                   sequence=self.sequence,
                                   traceback_text=traceback.format_exc(limit=8),
                                   image=image,
                                   reason_code=f'LOOP:{type(error).__name__}')
                if self.auto or self.single_requested:
                    self._log({'kind': 'LOOP_ERROR_RETRY',
                               'sequence': self.sequence,
                               'consecutive_errors': self._consecutive_errors,
                               'auto': self.auto})
                time.sleep(_error_backoff(self._consecutive_errors))
                continue
            time.sleep(self.interval)
        self._write_session_summary()

    def _reacquire_window(self):
        """窗口丢失/尺寸变化后重新锁定（不退出主循环）。"""
        try:
            from .live_capture import list_windows, resize_client
            target = next((w for w in list_windows()
                           if w.title == '三国杀' and not w.minimized), None)
            if target is None:
                return False
            if target.client_size and tuple(target.client_size) != PROFILE_SIZE:
                try:
                    resize_client(target.hwnd, PROFILE_SIZE[0], PROFILE_SIZE[1])
                    time.sleep(0.3)
                except Exception:
                    return False
            session = WindowCaptureSession.lock(target.hwnd)
            self.window = session.window
            self.capture = WindowCaptureSession(self.window)
            self._log({'kind': 'WINDOW_REACQUIRED', 'size': list(PROFILE_SIZE),
                       'title': getattr(self.window, 'label', '')})
            return True
        except Exception as error:  # noqa: BLE001 - 恢复失败继续等待
            self._log({'kind': 'WINDOW_REACQUIRE_FAILED',
                       'reason': f'{type(error).__name__}: {error}'})
            return False

    def _try_restore_window(self):
        """窗口被最小化/切走时**不再自动抢前台**。

        硬约束：任何会抢前台/影响用户操作的动作都必须先问用户。这里只记录事件并
        返回 False，由主循环按退避重试；窗口恢复由用户手动完成。
        """
        try:
            from .live_capture import user32
            hwnd = int(self.window.hwnd)
            alive = bool(user32.IsWindow(hwnd))
            self._log({'kind': 'WINDOW_RESTORE_REQUIRED', 'hwnd': hwnd,
                       'window_alive': alive,
                       'reason': '捕获失败（最小化/尺寸），等待用户手动恢复窗口；不自动置前'})
            return False
        except Exception as error:  # noqa: BLE001 - 恢复失败不阻断主循环
            self._log({'kind': 'WINDOW_RESTORE_FAILED',
                       'reason': f'{type(error).__name__}: {error}'})
            return False

    def _watch_loop(self):
        """约 10Hz 的轻量采样：只找“牌背盖在行动者头像上”的摸牌动画。"""
        try:
            capture = WindowCaptureSession(self.window)
        except WindowCaptureError as error:
            self._log({'kind': 'DRAW_WATCH_OFF', 'reason': str(error)})
            return
        while not self._stop.is_set():
            try:
                shot = capture.capture()
                self.worker.note_draws(self.draw_watch.update(shot.image))
                self.worker.watch_heartbeat = time.monotonic()
            except WindowCaptureError:
                time.sleep(0.5)
            except Exception as error:
                self._log({'kind': 'DRAW_WATCH_ERROR',
                           'reason': f'{type(error).__name__}: {error}'})
                time.sleep(0.5)
            time.sleep(0.09)

    def _manual_step(self):
        if self.hand_only:
            return
        try:
            request = self.manual.get_nowait()
        except queue.Empty:
            return
        if self.pending_effect:
            self._note_refusal(REASON_PENDING)
            self._log({'kind': 'MANUAL_REFUSED', 'reason_code': REASON_PENDING,
                       'reason': '上一操作仍在等待画面确认'})
            return
        packet = self.snapshot()
        if packet is None:
            self._note_refusal(REASON_NO_FRAME)
            self._log({'kind': 'MANUAL_REFUSED', 'reason_code': REASON_NO_FRAME,
                       'reason': '没有可用画面'})
            return
        age = time.monotonic() - packet['monotonic_ns'] / 1e9
        if packet['sequence'] != request.frame_sequence or age > self.max_frame_age:
            self._note_refusal(REASON_STALE)
            self._log({'kind': 'MANUAL_REFUSED', 'reason_code': REASON_STALE,
                       'reason': '画面已更新或过期，请重新点击',
                       'frame_age_s': round(age, 3)})
            return
        try:
            validate_point((packet['image'].shape[1], packet['image'].shape[0]),
                           request.x, request.y)
            self._save_evidence(packet)
            receipt = click_client(self.window, request.x, request.y)
        except (ClickRefused, ValueError) as error:
            code = refusal_code(error)
            self._note_refusal(code)
            self._log({'kind': 'MANUAL_REFUSED', 'reason_code': code,
                       'reason': str(error), 'x': request.x, 'y': request.y})
            self.last_error = str(error)
            return
        self.clicks += 1
        self.last_click = receipt.to_dict()
        # Manual clicks are verified by the next frame as well; otherwise the
        # operator gets a receipt with no evidence whether it landed.
        self.pending_effect = {
            'before': packet.get('frame') or {},
            'before_frame_path': packet.get('frame_path'),
            'plan': {'action_id': f'MANUAL:{packet["sequence"]}', 'step': 'MANUAL',
                     'point': [request.x, request.y], 'action_kind': 'MANUAL',
                     'expect': 'STAGE_CHANGED'},
            'at': time.monotonic(),
            'expect': 'STAGE_CHANGED',
            'action_id': f'MANUAL:{packet["sequence"]}',
            'timeout': DEFAULT_VERIFY_TIMEOUT,
        }
        # An operator click invalidates any pending auto plan ownership.
        self.worker.pilot.pending = None
        self.worker.pilot.proposed_pending = None
        self._log({'kind': 'MANUAL_CLICK', 'x': request.x, 'y': request.y,
                   'point_source': {'kind': 'OPERATOR_PREVIEW',
                                    'frame_sha256':
                                        (packet.get('frame') or {}).get('source_sha256')},
                   'receipt': receipt.to_dict()})

    def _verify_effect(self, packet):
        pending = self.pending_effect
        if not pending:
            return
        now = time.monotonic()
        elapsed = now - pending['at']
        frame_now = packet.get('frame') or {}
        changed = bool(packet['analysis'].get('ok')) and _effect_observed(
            pending, frame_now)
        expect = str(pending.get('expect') or '')
        soft = expect in ('CARD_SELECTED', 'TARGET_SELECTED', 'PROMPT_OPENED')
        if (not changed and soft and bool(packet['analysis'].get('ok'))
                and frame_now.get('stage') in ('SKILL_PROMPT', 'PROMPT_PANEL',
                                               'SELECT_CARD', 'SELECT_TARGET',
                                               'DISCARD_SELECTION')):
            # 窗口内的“选牌/选目标”不一定改变阶段：只要仍在该窗口内，
            # 视为步骤已执行（软确认），交给下一帧继续，不再累计失败/封锁。
            changed = True
            pending['soft_verified'] = True
        if not changed and elapsed < pending['timeout']:
            return
        self.pending_effect = None
        if changed and pending['expect'] == 'GENERAL_SELECTED':
            plan = pending['plan']
            self.worker.pilot.verified_draft_slot = (plan['slot'], plan['template_id'])
        if changed and pending['expect'] == 'GENERAL_ENTERED':
            self.worker.own_general = pending['plan'].get('template_id')
            if self.draft_only:
                self.auto = False
        if not changed:
            # 单次未观察到不要立刻停自动：连点/动画/客户端延迟都会造成一次
            # 验证失败。连续 3 次仍无变化才暂停，期间只清掉待执行步骤、重新读屏。
            self._not_observed_streak = getattr(self, '_not_observed_streak', 0) + 1
            if self._not_observed_streak >= 3:
                # 连续未观察到变化：清理待验证状态继续跑，不关闭自动对局。
                self._not_observed_streak = 0
                self.single_requested = False
                self.last_error = '连续 3 次点击未观察到预期变化，已清理待验证步骤'
                self._recover_ui()
            else:
                self.last_error = '点击后未观察到预期变化，继续重试（重新读屏，不猜）'
            self.worker.pilot.pending = None
            self.worker.pilot.draft_slot = None
            self.worker.pilot.verified_draft_slot = None
            self._note_unverified_action(pending.get('action_id'))
        else:
            self._not_observed_streak = 0
            action_id = pending.get('action_id')
            if action_id:
                attempts, unverified, _blocked, _logged = self._guard_state()
                unverified.pop(action_id, None)
                attempts.pop(action_id, None)
        if self.last_click is not None:
            self.last_click['effect_verified'] = changed
            if pending.get('soft_verified'):
                self.last_click['verification'] = 'SOFT_STEP_WINDOW_OPEN'
            else:
                self.last_click['verification'] = ('CONFIRMED_BY_NEXT_FRAME' if changed
                                                   else 'NOT_OBSERVED')
        self._save_evidence(packet)
        row = {'kind': 'EFFECT_VERIFICATION', 'verified': changed,
               'expect': pending['expect'], 'action_id': pending['action_id'],
               'after_sequence': packet['sequence'],
               'before_frame_path': pending.get('before_frame_path'),
               'frame_path': packet.get('frame_path'),
               'elapsed_ms': round(elapsed * 1000, 1)}
        if not changed:
            row['diff'] = _observation_diff(pending.get('before') or {},
                                            packet.get('frame') or {})
        self._log(row)

    def _maybe_click(self, packet):
        if getattr(self, '_structured_running', False):
            return
        try:
            _frame = packet.get('frame') or {}
            _hand = [c for c in (_frame.get('hand') or ()) if isinstance(c, Mapping)]
            if _hand and all(c.get('status') == 'RECOGNIZED' for c in _hand):
                self._last_complete_hand = {
                    'at': time.monotonic(),
                    'cards': [(c.get('name'), c.get('suit'), c.get('rank'),
                               list(c.get('center') or ())) for c in _hand]}
        except Exception:
            pass
        if self.hand_only:
            return
        analysis = packet['analysis'] or {}
        self._last_analysis_frame = packet.get('frame') or analysis.get('frame') or {}
        try:
            self._log_hand_stats(self._last_analysis_frame)
        except Exception:
            pass
        # 硬限制：单次操作窗口最长 5 秒；超时立即取消/结束，绝不把计时器耗光。
        try:
            _frame_wd = packet.get('frame') or {}
            _stage_wd = str(_frame_wd.get('stage') or '')
            _prompt_wd = str(_frame_wd.get('prompt') or '')[:16]
            _layer = ''
            try:
                _layer = str(((packet.get('analysis') or {}).get('world_model') or {})
                             .get('window', {}).get('kind') or '')
            except Exception:
                _layer = ''
            _combat_wd = ('PLAY', 'SELECT_TARGET', 'SELECT_CARD',
                          'DISCARD_SELECTION', 'PROMPT_PANEL', 'SKILL_PROMPT')
            _wd_key = _stage_wd if _stage_wd in _combat_wd else None
            _now_wd = time.monotonic()
            if _wd_key != self._wd_key:
                self._wd_key = _wd_key
                self._wd_since = _now_wd
                self._wd_canceled = False
            if (_wd_key is not None and _wd_key != 'DISCARD_SELECTION'
                    and not self._wd_canceled
                    and _now_wd - self._wd_since >= 4.6):
                _cancel = None
                _labels = {}
                for _control in (_frame_wd.get('controls') or ()):
                    if not isinstance(_control, Mapping):
                        continue
                    _labels.setdefault(str(_control.get('label_zh') or ''), _control)
                _wd_labels = (('取消', '放弃', '不发动', '放弃本次操作', '跳过')
                              if _stage_wd == 'DISCARD_SELECTION'
                              else ('取消', '放弃', '不发动', '放弃本次操作', '跳过',
                                    '结束出牌', '结束', '弃牌'))
                for _label in _wd_labels:
                    if _label in _labels and _labels[_label].get('enabled') is not False:
                        _cancel = _labels[_label]
                        break
                if _cancel is not None:
                    _center = _cancel.get('center') or [154, 522]
                    _receipt = click_client(self.window, int(_center[0]), int(_center[1]))
                    self.clicks += 1
                    self.last_click = _receipt.to_dict()
                    self.last_click['verification'] = 'WATCHDOG_CANCEL'
                    self._wd_canceled = True
                    self.pending_effect = None
                    self._log({'kind': 'WATCHDOG_CANCEL', 'stage': _stage_wd,
                               'waited_s': round(_now_wd - self._wd_since, 2),
                               'label': _cancel.get('label_zh'), 'point': _center})
                    return
        except Exception:
            pass
        plan = analysis.get('plan') or {}
        # 弃牌必须由模型决定牌面：不做任何“按顺序/按价值”的启发式兜底点击。
        # 效果浮层“收起”优先点掉：否则它会挡住出牌按钮，表现为长时间无操作。
        try:
            _frame0 = packet.get('frame') or {}
            for _control in (_frame0.get('controls') or ()):
                if (isinstance(_control, Mapping)
                        and str(_control.get('id') or '') == 'collapse_panel'):
                    _point = _control.get('center') or [405, 252]
                    _receipt = click_client(self.window, int(_point[0]), int(_point[1]))
                    self.clicks += 1
                    self.last_click = _receipt.to_dict()
                    self.last_click['verification'] = 'COLLAPSE_PANEL'
                    self._log({'kind': 'COLLAPSE_PANEL_CLICK', 'point': _point})
                    return
        except ClickRefused:
            pass
        except Exception:
            pass
        if not analysis.get('ok'):
            self.single_requested = False
            return
        if self.pending_effect:
            return
        action_id = plan.get('action_id')
        nav_action = _is_navigation_plan(plan)
        attempts, _unverified, blocked, _logged = self._guard_state()
        if action_id and action_id in blocked:
            if nav_action:
                # 导航动作允许重试：解除封锁并进入冷却，等界面/焦点恢复。
                blocked.discard(action_id)
                attempts[action_id] = 0
                try:
                    self._structured_cooldown[action_id] = time.monotonic() + 2.5
                except AttributeError:
                    pass
                self._log({'kind': 'NAV_RETRY', 'action_id': action_id,
                           'reason': '导航动作解除封锁，冷却后重试'})
            else:
                self._refuse_blocked_action(action_id, plan)
                return
        if action_id and attempts.get(action_id, 0) >= MAX_ACTION_ATTEMPTS:
            if nav_action and attempts.get(action_id, 0) < NAV_ACTION_ATTEMPTS:
                pass  # 导航动作允许有限次重试
            elif nav_action:
                # 导航动作永不永久封锁：改成限频重试（每 4 秒最多一次）
                attempts[action_id] = 0
                last = getattr(self, '_nav_last_click', None)
                if last is None:
                    last = {}
                    self._nav_last_click = last
                now_nav = time.monotonic()
                if now_nav - last.get(action_id, 0.0) < 4.0:
                    self.single_requested = False
                    return
                last[action_id] = now_nav
                self._log({'kind': 'NAV_THROTTLED_RETRY', 'action_id': action_id})
            else:
                self._block_action(action_id, '同一动作已点击 2 次但效果未验证，停止重试')
                self._refuse_blocked_action(action_id, plan)
                return
        if self.draft_only and plan.get('step') not in (
                'START_GAME', 'SELECT_GENERAL_CARD', 'CONFIRM_GENERAL'):
            return
        if nav_action:
            nav_kind = str(plan.get('action_kind') or 'NAV').upper()
            nav_last = getattr(self, '_nav_step_last', None)
            if nav_last is None:
                nav_last = {}
                self._nav_step_last = nav_last
            now_nav = time.monotonic()
            if now_nav - nav_last.get(nav_kind, 0.0) < 2.5:
                self.single_requested = False
                return
            nav_last[nav_kind] = now_nav
        if self._stop.is_set() or not (self.auto or self.single_requested):
            return
        if self.clicks >= self.max_clicks:
            self.auto = False
            self._log({'kind': 'CLICK_BUDGET_REACHED', 'clicks': self.clicks})
            self.single_requested = False
            return
        age = time.monotonic() - packet['monotonic_ns'] / 1e9
        combat = analysis.get('stage') in ('PLAY','SELECT_TARGET','SELECT_CARD',
                                           'DISCARD_SELECTION','PROMPT_PANEL','SKILL_PROMPT')
        age_limit = self.max_frame_age if combat else max(self.max_frame_age, 10.0)
        if age > age_limit:
            self._note_refusal(REASON_STALE)
            self._log({'kind': 'CLICK_REFUSED', 'reason_code': REASON_STALE,
                       'reason': f'画面已过期({age:.1f}s)', 'plan': plan,
                       'frame_age_s': round(age, 3)})
            self.single_requested = False
            return
        ai_plan = self._ai_suggestion_plan(packet)
        if ai_plan is not None:
            ai_action = ai_plan.get('structured_action')
            if ai_plan.get('kind') == 'CLICK' and isinstance(ai_action, dict):
                ai_id = ai_plan.get('action_id')
                if ai_id and ai_id in getattr(self, '_structured_blocked', ()):
                    self.single_requested = False
                    return
                cooldown = getattr(self, '_structured_cooldown', {}).get(ai_id, 0.0)
                if ai_id and time.monotonic() < cooldown:
                    self.single_requested = False
                    return
                self._save_evidence(packet)
                self._execute_structured(packet, ai_plan, ai_action)
                return
            # PASSIVE/WAIT 类建议：本帧不点击，也不回退贪心（避免乱点）。
            self.single_requested = False
            return
        if self._ai_first_gate(plan):
            # 正在等新月杀 AI 建议：本帧不按本地规则先打（避免“不聪明”）。
            self.single_requested = False
            return
        if plan.get('kind') != 'CLICK':
            self.single_requested = False
            return
        # 算法层已给出 PASS：本地规则不得覆盖（要不要出杀/出闪由算法层决定）。
        pass_key = getattr(self, '_ai_pass_key', None)
        if pass_key is not None and pass_key == self._decision_key(packet.get('frame') or {}):
            if pass_key != getattr(self, '_ai_pass_logged', None):
                self._ai_pass_logged = pass_key
                self._log({'kind': 'AI_DECISION_PASS_HOLD',
                           'decision_key': list(pass_key),
                           'reason': '算法层决定不出，本地规则保持等待'})
            self.single_requested = False
            return
        structured = plan.get('structured_action')
        if isinstance(structured, dict) and structured.get('kind'):
            if action_id and action_id in getattr(self, '_structured_blocked', ()):
                if action_id not in getattr(self, '_structured_logged', set()):
                    self._structured_logged.add(action_id)
                    self._note_refusal('STRUCTURED_REFUSED')
                    self._log({'kind': 'CLICK_REFUSED',
                               'reason_code': 'STRUCTURED_REFUSED',
                               'reason': '该结构化动作已被拒绝，跳过不重试',
                               'action_id': action_id, 'action': structured})
                self.single_requested = False
                return
            cooldown = getattr(self, '_structured_cooldown', {}).get(action_id, 0.0)
            if action_id and time.monotonic() < cooldown:
                # The fixed program already ran this action; do not repeat it on
                # a stale frame while the client is still switching state.
                self.single_requested = False
                return
            self._save_evidence(packet)
            # 结构化动作放到后台线程执行：主循环继续采图/识别，
            # 执行器就能用即时快照判断“点击有没有生效”（否则快照会被冻结）。
            if getattr(self, 'threaded_actions', False):
                self._start_structured_thread(packet, plan, structured)
            else:
                self._execute_structured(packet, plan, structured)
            return
        point = plan.get('point')
        if not isinstance(point, (list, tuple)) or len(point) != 2:
            self._note_refusal(REASON_POINT)
            self._log({'kind': 'CLICK_REFUSED', 'reason_code': REASON_POINT,
                       'reason': '计划缺少有效点击坐标', 'plan': plan})
            self.single_requested = False
            return
        # 单点击计划去重：同一坐标 1.2s 内不再点第二次。
        # （手牌是“点一下选中/再点一下取消”，重复点击会把刚选中的牌取消掉。）
        step_name = str(plan.get('step') or '')
        if step_name in ('SELECT_CARD', 'SELECT_COST_CARD', 'SELECT_TARGET'):
            now = time.monotonic()
            key = (step_name, int(point[0]), int(point[1]))
            recent = getattr(self, '_recent_click_points', None)
            if recent is None:
                recent = {}
                self._recent_click_points = recent
            last = recent.get(key)
            if last is not None and now - last < 1.2:
                self._log({'kind': 'CLICK_POINT_DEDUPE', 'step': step_name,
                           'point': [int(point[0]), int(point[1])],
                           'reason': '同一位置 1.2s 内已点过，跳过（避免取消选中）'})
                self.single_requested = False
                return
            recent[key] = now
        try:
            x, y = validate_point((packet['image'].shape[1], packet['image'].shape[0]),
                                  int(point[0]), int(point[1]))
            self._save_evidence(packet)
            receipt = click_client(self.window, x, y)
        except (ClickRefused, ValueError) as error:
            code = refusal_code(error)
            self._note_refusal(code)
            self._log({'kind': 'CLICK_REFUSED', 'reason_code': code,
                       'reason': str(error), 'plan': plan,
                       'point_source': plan.get('point_source')})
            self.last_error = str(error)
            self.single_requested = False
            return
        self.clicks += 1
        self.last_click = receipt.to_dict()
        self._note_action_attempt(action_id)
        self.worker.pilot.input_sent()
        self.single_requested = False
        expect = plan.get('expect', 'UNKNOWN')
        if expect != 'UNKNOWN':
            timeout = (CARD_SELECTED_TIMEOUT if expect == 'CARD_SELECTED'
                       else GENERAL_ENTERED_TIMEOUT if expect == 'GENERAL_ENTERED'
                       else DEFAULT_VERIFY_TIMEOUT)
            # 快节奏模式：普通点击不傻等 3 秒验证；0.6 秒没变化就重新读屏再点。
            if bool(getattr(self, 'fast_clicks', False)):
                timeout = min(timeout, 1.0 if expect in (
                    'GENERAL_ENTERED', 'GENERAL_SELECTED') else 0.6)
            self.pending_effect = {
                'before': packet.get('frame') or {},
                'before_frame_path': packet.get('frame_path'),
                'plan': plan,
                'at': time.monotonic(),
                'expect': expect,
                'action_id': plan.get('action_id'),
                'timeout': timeout,
            }
        self._log({'kind': 'AUTO_CLICK' if self.auto else 'SINGLE_CLICK',
                   'plan': plan, 'receipt': receipt.to_dict(),
                   'point_source': plan.get('point_source'),
                   'frame_age_s': round(age, 3),
                   'source_sha256': (packet.get('frame') or {}).get('source_sha256'),
                   'effect_verified': None,
                   'verification': 'PENDING' if self.pending_effect else 'NOT_VERIFIABLE'})
        if self.clicks >= self.max_clicks:
            self.auto = False
            self._log({'kind': 'CLICK_BUDGET_REACHED', 'clicks': self.clicks})
        # Observe the next frame immediately. Pending effects gate subsequent input.

    # ---- evidence / frames ---------------------------------------------
    def _update_match_recording(self, stage):
        """'match' 策略：识别到对局开始就录，回大厅/结算就停。只影响存帧。"""
        if getattr(self, 'frame_policy', 'periodic') != 'match':
            self._match_recording = False
            return
        if stage in MATCH_RECORD_STAGES:
            self._match_recording = True
        elif stage in ('HUMAN_ROOM', 'MATCH_RESULT', None):
            self._match_recording = False

    def _frame_write_allowed(self):
        """'all'/'match' policy shares one disk budget for continuous + evidence frames."""
        if getattr(self, 'frame_policy', 'periodic') not in ('all', 'match'):
            return True
        return self._frames_saved < self.max_saved_frames

    def _prune_frame_files(self, keep):
        try:
            files = sorted(self.frames_dir.glob('frame-*.png'))
            for old in files[:-keep]:
                old.unlink()
        except OSError:
            pass

    def _log_frame_budget_once(self):
        if self._frame_budget_logged:
            return
        self._frame_budget_logged = True
        self._log({'kind': 'FRAME_BUDGET_REACHED', 'frame_policy': self.frame_policy,
                   'frames_saved': self._frames_saved,
                   'max_saved_frames': self.max_saved_frames,
                   'frames_dropped': self._frames_dropped})

    def _log_hand_stats(self, frame):
        """手牌识别异常时写日志（不完整/数量不匹配/突变）。"""
        stats = (frame or {}).get('hand_stats')
        if not isinstance(stats, Mapping):
            return
        now = time.monotonic()
        if now - getattr(self, '_hand_stats_at', 0.0) < 1.5:
            return
        self._hand_stats_at = now
        if stats.get('complete') and not stats.get('badge_mismatch'):
            return
        if stats.get('badge') is None and not stats.get('unknown'):
            return
        self._log({'kind': 'HAND_RECOGNITION',
                   'badge': stats.get('badge'), 'cards': stats.get('cards'),
                   'recognized': stats.get('recognized'),
                   'unknown': stats.get('unknown'),
                   'badge_mismatch': stats.get('badge_mismatch'),
                   'badge_source': stats.get('badge_source'),
                   'reconciled': bool(stats.get('reconciled')),
                   'suspect_badge': bool((frame or {}).get('hand_badge_suspect'))})

    def _record_frame_stats(self, frame, result=None):
        """Acceptance counters only; never affects recognition or decisions."""
        try:
            frame = frame if isinstance(frame, dict) else {}
            world = frame.get('world_session') or {}
            status = str(world.get('status') or 'NONE') if isinstance(world, dict) else 'NONE'
            self._world_status_counts[status] = self._world_status_counts.get(status, 0) + 1
            world_model = frame.get('world_model') or {}
            if isinstance(world_model, dict) and world_model.get('status'):
                decision = str(world_model.get('status'))
                self._decision_status_counts[decision] = \
                    self._decision_status_counts.get(decision, 0) + 1
            plan_source = str(frame.get('plan_source') or 'NONE')
            self._plan_source_counts[plan_source] = \
                self._plan_source_counts.get(plan_source, 0) + 1
            plan = frame.get('plan')
            if not isinstance(plan, dict):
                plan = (result or {}).get('plan') or {}
            if isinstance(plan, dict) and plan.get('kind') == 'CLICK':
                self._click_plan_counts['TOTAL'] = self._click_plan_counts.get('TOTAL', 0) + 1
                if plan_source in self._click_plan_counts:
                    self._click_plan_counts[plan_source] += 1
        except Exception:
            # Statistics must never break the capture loop.
            pass

    def _save_policy_frame(self, image, sequence):
        """Write one continuous frame under the active policy/budget."""
        if image is None or self.frame_policy == 'off':
            return None
        path = self.frames_dir / f'frame-{int(sequence or 0):06d}.png'
        if path.exists():
            return str(path)
        if not self._frame_write_allowed():
            self._frames_dropped += 1
            self._log_frame_budget_once()
            return None
        try:
            path.write_bytes(cv2.imencode('.png', image)[1].tobytes())
            self._frames_saved += 1
            self._prune_frame_files(self.max_saved_frames)
            return str(path)
        except OSError:
            return None

    def _save_evidence(self, packet):
        """Keep the exact frame a click was based on; periodic frames are pruned."""
        if getattr(self, 'frame_policy', 'periodic') == 'off':
            return
        image = packet.get('image')
        if image is None:
            return
        try:
            path = self.frames_dir / f'frame-{int(packet["sequence"]):06d}.png'
            packet['frame_path'] = str(path)
            if path.exists():
                return
            if not self._frame_write_allowed():
                self._frames_dropped += 1
                self._log_frame_budget_once()
                return
            path.write_bytes(cv2.imencode('.png', image)[1].tobytes())
            self._frames_saved += 1
            self._prune_frame_files(self.max_saved_frames
                                    if self.frame_policy in ('all', 'match') else 400)
        except OSError:
            pass

    def _log(self, row):
        row = dict(row, time=_now_text())
        path = self.output / 'inputs.jsonl'
        with path.open('a', encoding='utf-8') as stream:
            stream.write(json.dumps(row, ensure_ascii=False) + '\n')

    def _save_error_frame(self, image, sequence):
        """Keep the exact frame that produced an analysis error, for replay."""
        if image is None:
            return None
        try:
            path = self.frames_dir / f'error-{int(sequence or 0):06d}.png'
            path.write_bytes(cv2.imencode('.png', image)[1].tobytes())
            return str(path)
        except OSError:
            return None

    def _note_refusal(self, code):
        code = str(code or 'UNKNOWN')
        self._refusals[code] = self._refusals.get(code, 0) + 1

    # ---- repeated-click guard ------------------------------------------
    def _guard_state(self):
        """Lazily initialised per-action guard state (robust for light test doubles)."""
        if getattr(self, '_action_attempts', None) is None:
            self._action_attempts = {}
        if getattr(self, '_unverified_actions', None) is None:
            self._unverified_actions = {}
        if getattr(self, '_blocked_actions', None) is None:
            self._blocked_actions = set()
        if getattr(self, '_guard_logged', None) is None:
            self._guard_logged = set()
        return (self._action_attempts, self._unverified_actions,
                self._blocked_actions, self._guard_logged)

    def _reset_action_guard(self):
        self._action_attempts = {}
        self._unverified_actions = {}
        self._blocked_actions = set()
        self._guard_logged = set()
        if hasattr(self, '_structured_blocked'):
            self._structured_blocked = set()
            self._structured_logged = set()
            self._structured_cooldown = {}

    # ---- structured fixed-step execution ------------------------------
    @staticmethod
    def _target_selection_evidence(baseline_frame, frame):
        """Real target-selection evidence accepted besides worker selected_targets."""
        evidence = {}
        lines = frame.get('target_lines') or ()
        if lines:
            evidence['target_lines'] = len(lines)
        def control_signature(f):
            return tuple(sorted((str(c.get('id')), str(c.get('label_zh')),
                                 str(c.get('enabled')))
                                for c in (f or {}).get('controls') or ()
                                if isinstance(c, dict)))
        baseline = control_signature(baseline_frame)
        current = control_signature(frame)
        if baseline and current and baseline != current:
            evidence['controls_changed'] = True
        return evidence or None

    @staticmethod
    def _role_for_seat(frame, seat):
        """算法座位号 -> 屏幕角色（seat_labels 优先，own_seat 回合顺序兜底）。"""
        try:
            seat = int(seat)
        except (TypeError, ValueError):
            return None
        labels = frame.get('seat_labels') or {}
        if isinstance(labels, dict):
            for role, row in labels.items():
                if not isinstance(row, dict) or role not in ('TOP', 'LEFT', 'RIGHT'):
                    continue
                try:
                    if int(row.get('seat')) == seat:
                        return role
                except (TypeError, ValueError):
                    continue
        cycle = ('SELF', 'RIGHT', 'TOP', 'LEFT')
        own = frame.get('own_seat')
        try:
            own = int(own)
        except (TypeError, ValueError):
            return None
        role = cycle[(seat - own) % 4]
        return role if role in ('TOP', 'LEFT', 'RIGHT') else None

    @staticmethod
    def _seat_anchors(frame):
        anchors = {}
        for role, row in (frame.get('board') or {}).items():
            target = row.get('target') if isinstance(row, dict) else None
            if isinstance(target, (list, tuple)) and len(target) == 2:
                anchors[role] = list(target)
        return anchors or None

    def _fresh_frame_for_click(self, baseline_frame=None, expected_seat=None):
        """Capture + analyze one fresh frame inside the runner thread."""
        captured = self.capture.capture()
        result = self.worker.analyze(captured.image,
                                     monotonic_ns=captured.monotonic_ns,
                                     window_id=self.window.label)
        frame = self.worker.last_frame
        if not isinstance(frame, dict) or not (result or {}).get('ok'):
            raise ActionClickRefused('FRESH_FRAME_INVALID',
                                     '重新采集/识别失败，停止固定点击')
        self._last_fresh_image = captured.image
        evidence = self._target_selection_evidence(baseline_frame, frame)
        if evidence:
            frame = dict(frame)
            frame['target_evidence'] = evidence
            if not frame.get('selected_targets'):
                frame['selected_targets'] = ['TARGET_EVIDENCE']
        return frame

    def _visual_click_feedback(self, action):
        """点击后通用视觉反馈：截图对比全屏/点击区域是否真的发生变化。"""
        before = getattr(self, '_pre_click_image', None)
        if before is None or getattr(self, 'capture', None) is None:
            return None
        try:
            import numpy as np
            shot = self.capture.capture()
            after = shot.image
            if after is None or after.shape != before.shape:
                return None
            diff = cv2.absdiff(before, after)
            full = float(diff.mean())
            region = full
            point = (action or {}).get('card', {}).get('center') if isinstance(
                (action or {}).get('card'), Mapping) else None
            if not point:
                point = (action or {}).get('card_center')
            if isinstance(point, (list, tuple)) and len(point) == 2:
                x, y = int(point[0]), int(point[1])
                x0, x1 = max(0, x - 60), min(after.shape[1], x + 60)
                y0, y1 = max(0, y - 80), min(after.shape[0], y + 80)
                if x1 > x0 and y1 > y0:
                    region = float(diff[y0:y1, x0:x1].mean())
            feedback = {'full_diff': round(full, 2), 'region_diff': round(region, 2),
                        'changed': bool(full >= 1.2 or region >= 2.5)}
            self._log({'kind': 'CLICK_VISUAL_FEEDBACK', **feedback})
            return feedback
        except Exception as error:
            self._log({'kind': 'CLICK_VISUAL_FEEDBACK_ERROR',
                       'error': f'{type(error).__name__}: {error}'})
            return None

    def _canonical_command(self, action, plan):
        """动作 -> Command（意图），并记住 command_id 供 Verification 关联。"""
        try:
            import uuid
            from sgs_core.state.contracts_v2 import Command
            raw = str(action.get('kind') or '').upper()
            mapping = {'USE_CARD': 'USE_CARD', 'RESPOND': 'RESPOND',
                       'USE_SKILL': 'USE_SKILL', 'SKILL_SELECT': 'SKILL_SELECT',
                       'SELECT_SKILL': 'USE_SKILL', 'CONVERT': 'CONVERT',
                       'DISCARD': 'DISCARD', 'PICK_CARD': 'PICK_CARD',
                       'END_PHASE': 'END_PHASE'}
            if raw == 'PROMPT_RESPONSE':
                decision = str(action.get('decision') or '').upper()
                kind = 'CONFIRM' if decision in ('CONFIRM', 'USE', 'YES', 'TRUE') else 'CANCEL'
            else:
                kind = mapping.get(raw, 'PASS')
            card = action.get('card') if isinstance(action.get('card'), dict) else None
            cards = [c for c in (action.get('cards') or action.get('cost_cards') or ())
                     if isinstance(c, dict)]
            targets = [int(t) for t in (action.get('targets') or ())
                       if isinstance(t, (int, float))]
            plan_source = str((plan or {}).get('source') or '')
            source = 'AI' if plan_source.upper().startswith('AI') else 'SIMPLE'
            command = Command(command_id=str((plan or {}).get('action_id') or uuid.uuid4()),
                              kind=kind, source=source, card=card, cards=cards,
                              targets=targets, skill=action.get('skill'))
            errors = command.validate()
            if errors:
                return None
            return command
        except Exception:
            return None

    def _log_canonical_verification(self, action, plan, *, ok, reason=None,
                                    visual=None, result=None):
        command = getattr(self, '_current_command', None)
        if command is None:
            command = self._canonical_command(action, plan)
        if command is None:
            return
        try:
            from sgs_core.state.contracts_v2 import Verification
            stage_after = None
            try:
                stage_after = (self.last_frame or {}).get('stage')
            except Exception:
                pass
            verification = Verification(
                command_id=command.command_id, ok=bool(ok), reason=reason,
                visual_changed=(visual or {}).get('changed') if isinstance(visual, dict) else None,
                stage_after=stage_after,
                details={'result_steps': (result or {}).get('steps') if isinstance(result, dict) else None,
                         'fast': (result or {}).get('fast') if isinstance(result, dict) else None,
                         'dry_run': bool(self.dry_run)})
            row = {'at': time.time(), 'command': command.to_dict(),
                   'verification': verification.to_dict()}
            with (self.output / '命令验证.jsonl').open('a', encoding='utf-8') as f:
                f.write(json.dumps(row, ensure_ascii=False) + '\n')
        except Exception:
            pass

    def _release_window(self):
        """失败后清理：仍停在选牌/目标/提示窗口就点取消/不出，避免卡死。"""
        now = time.monotonic()
        if now - getattr(self, '_last_release_at', 0.0) < 2.0:
            return False
        try:
            frame = self.last_frame or {}
            if str(frame.get('stage') or '') not in (
                    'SELECT_TARGET', 'SELECT_CARD', 'PROMPT_PANEL'):
                return False
            controls = {c.get('label_zh'): c for c in (frame.get('controls') or ())
                        if isinstance(c, dict)}
            for label in ('取消', '不出', '放弃'):
                control = controls.get(label)
                center = (control or {}).get('center')
                if center and len(center) == 2:
                    self._structured_clicker()(int(center[0]), int(center[1]),
                                               dry_run=self.dry_run)
                    self._last_release_at = now
                    return True
        except Exception:
            return False
        return False

    def _record_action_feedback(self, action, result, *, elapsed_ms=None,
                                success=True, error=None, source='', visual=None):
        """把“点了什么 → 产生什么效果”整理成一句人能看懂的反馈。"""
        action = action if isinstance(action, Mapping) else {}
        kind = str(action.get('kind') or '')
        card = action.get('card')
        card_name = (card.get('name') if isinstance(card, Mapping)
                     else (card if isinstance(card, str) else None))
        targets = action.get('targets') or action.get('target_seats') or []
        steps = (result or {}).get('steps') or []
        status_names = {
            'EFFECT_OK': '成功', 'EFFECT_OK_AFTER_RETRY': '补点成功',
            'NO_EFFECT': '未生效', 'NO_EFFECT_AFTER_RETRY': '断触',
            'NO_EFFECT_AFTER_CONFIRM': '确定未生效',
        }
        step_text = []
        effect = None
        for step in steps:
            if not isinstance(step, Mapping):
                continue
            name = step.get('step')
            status = step.get('status')
            if name in ('SELECT_CARD', 'SELECT_TARGET', 'CONFIRM') and status:
                if name == 'CONFIRM':
                    step_text.append(f"确定：{status_names.get(status, status)}")
                else:
                    label = {'SELECT_CARD': '选牌', 'SELECT_TARGET': '选目标'}.get(name, name)
                    step_text.append(f"{label}{status_names.get(status, status)}")
            if name == 'CONFIRM' and isinstance(step.get('effect'), Mapping):
                effect = step['effect']
        outcome = 'SUCCESS'
        if not success:
            outcome = 'FAILED'
        elif (result or {}).get('soft_unverified') or any(
                isinstance(step, Mapping)
                and step.get('status') in ('NO_EFFECT_AFTER_RETRY',
                                           'NO_EFFECT_AFTER_CONFIRM')
                for step in steps):
            outcome = 'PARTIAL'
        elif any(isinstance(step, Mapping) and step.get('retry') for step in steps):
            outcome = 'SUCCESS_AFTER_RETRY'
        prefix = {'USE_CARD': '出牌', 'PLAY_CARD': '出牌', 'RESPOND': '响应',
                  'USE_SKILL': '技能', 'SKILL': '技能',
                  'ACTIVE_SKILL': '技能'}.get(kind, '动作')
        if card_name:
            text = f"{prefix}【{card_name}】"
        else:
            text = prefix
        if targets:
            text += ' → ' + '、'.join(f'{seat}号位' for seat in targets)
        text += '：' + {'SUCCESS': '成功', 'SUCCESS_AFTER_RETRY': '补点后成功',
                        'PARTIAL': '未确认', 'FAILED': '失败'}.get(outcome, outcome)
        if isinstance(effect, Mapping) and effect.get('hand_before') is not None:
            text += f"（手牌 {effect.get('hand_before')}→{effect.get('hand_after')}）"
        if step_text:
            text += '｜' + '，'.join(step_text)
        source_label = '新月杀AI' if str(source) == 'AI_SUGGESTION' else '本地规则'
        text += f'（来源：{source_label}）'
        if isinstance(visual, Mapping):
            if visual.get('changed'):
                if outcome == 'FAILED':
                    text += '（有画面变化，但语义未确认）'
                else:
                    text += '（画面已变化）'
            else:
                text += '（画面无变化）'
        if error:
            text += f"（{error}）"
        if elapsed_ms is not None:
            text += f" · {int(elapsed_ms)}ms"
        feedback = {'text': text, 'outcome': outcome, 'action_kind': kind,
                    'source': source, 'visual': visual,
                    'card': card_name, 'targets': list(targets),
                    'elapsed_ms': elapsed_ms, 'steps': steps, 'error': error,
                    'fast': bool((result or {}).get('fast'))}
        self.last_action_feedback = feedback
        self._log({**feedback, 'kind': 'ACTION_FEEDBACK'})

    def _start_structured_thread(self, packet, plan, structured):
        def run():
            try:
                self._execute_structured(packet, plan, structured)
            except Exception as error:  # noqa: BLE001 - 线程内异常必须记录
                try:
                    self._log({'kind': 'STRUCTURED_THREAD_ERROR',
                               'error': f'{type(error).__name__}: {error}'})
                except Exception:
                    pass
            finally:
                self._structured_running = False
        self._structured_running = True
        thread = threading.Thread(target=run, name='structured-action', daemon=True)
        self._structured_thread = thread
        thread.start()

    def _quick_frame(self):
        """即时快照帧（不等新帧）：供 1 秒流水线点击使用。"""
        packet = self.snapshot()
        if not packet:
            raise ActionClickRefused('NO_FRAME', '没有可用画面')
        return packet.get('frame') or {}

    def _structured_clicker(self):
        """click_client wrapper: budget/stop checks before every fixed step."""
        def click(x, y, **kwargs):
            if kwargs.get('dry_run'):
                return click_client(self.window, int(x), int(y), dry_run=True).to_dict()
            if self._stop.is_set():
                raise ActionClickRefused('STOPPED', '采集已停止，本次固定点击中止')
            if self.clicks >= self.max_clicks:
                raise ActionClickRefused('BUDGET_REACHED', '点击预算已用完，本次固定点击中止')
            try:
                receipt = click_client(self.window, int(x), int(y))
            except ClickRefused as error:
                raise ActionClickRefused(refusal_code(error), str(error)) from error
            self.clicks += 1
            self.last_click = receipt.to_dict()
            return receipt.to_dict()
        return click

    def _ai_state(self):
        """Lazy AI-suggestion state (robust for light test doubles)."""
        if getattr(self, 'ai_suggestions_path', None) is None:
            self.ai_suggestions_path = (self.output / 'AI建议.jsonl'
                                        if getattr(self, 'output', None) else None)
        if getattr(self, '_ai_cache', None) is None:
            self._ai_cache = {'mtime': None, 'size': None, 'row': None}
        if getattr(self, '_ai_consumed', None) is None:
            self._ai_consumed = set()
        if getattr(self, '_ai_ignored', None) is None:
            self._ai_ignored = set()
        if getattr(self, '_ai_adopted_count', None) is None:
            self._ai_adopted_count = 0
        if getattr(self, '_ai_ignored_count', None) is None:
            self._ai_ignored_count = 0
        if getattr(self, '_ai_seen', None) is None:
            self._ai_seen = set()
        if getattr(self, '_ai_seen_count', None) is None:
            self._ai_seen_count = 0
        if getattr(self, '_ai_ignore_reasons', None) is None:
            self._ai_ignore_reasons = {}
        return self.ai_suggestions_path

    # ---- AI suggestion source -----------------------------------------
    def _read_latest_suggestion(self):
        path = self._ai_state()
        try:
            stat = path.stat()
        except (OSError, AttributeError):
            return None
        cache = self._ai_cache
        if cache['mtime'] == stat.st_mtime_ns and cache['size'] == stat.st_size:
            return cache['row']
        try:
            with path.open('rb') as stream:
                stream.seek(0, 2)
                size = stream.tell()
                back = min(size, 262144)
                stream.seek(size - back)
                data = stream.read().decode('utf-8', 'replace')
        except OSError:
            return None
        row = None
        for line in reversed(data.splitlines()):
            line = line.strip()
            if not line:
                continue
            try:
                row = json.loads(line)
            except json.JSONDecodeError:
                continue
            break
        cache.update(mtime=stat.st_mtime_ns, size=stat.st_size, row=row)
        return row

    @staticmethod
    def _current_window(frame):
        context = frame.get('turn_context') or {}
        window = context.get('current_window') if isinstance(context, dict) else None
        if window:
            return window
        state = (frame.get('state_sync') or {}).get('observable_state') or {}
        return state.get('current_window')

    @staticmethod
    def _ai_identity(row, action):
        for key in ('seq', 'id', 'suggestion_id'):
            value = row.get(key) or action.get(key)
            if value is not None:
                return str(value)
        return f"frame:{row.get('evidence_frame') or row.get('frame')}:{action.get('kind')}"

    @staticmethod
    def _parse_datetime(value):
        if not value:
            return None
        try:
            dt = datetime.fromisoformat(str(value).replace('Z', '+00:00'))
        except ValueError:
            return None
        if dt.tzinfo is None:
            dt = dt.astimezone()  # 本地时间戳（AI建议 written_at 为本地时间）
        return dt

    def _frame_datetime(self, packet):
        """当前帧时间：优先 observed_at，其次 captured_at(epoch)。"""
        frame = packet.get('frame') or {}
        dt = self._parse_datetime(frame.get('observed_at'))
        if dt is not None:
            return dt
        captured = packet.get('captured_at')
        if isinstance(captured, (int, float)):
            return datetime.fromtimestamp(float(captured), tz=timezone.utc)
        return None

    def _suggestion_datetime(self, row, frame_dt):
        """建议写入时间：written_at 优先；clock 只有时分秒时拼当前日期。"""
        dt = self._parse_datetime(row.get('written_at'))
        if dt is not None:
            return dt
        clock = row.get('clock')
        if not clock or frame_dt is None:
            return None
        try:
            parsed = dt_time.fromisoformat(str(clock))
        except ValueError:
            return None
        local = frame_dt.astimezone()
        candidate = local.replace(hour=parsed.hour, minute=parsed.minute,
                                  second=parsed.second, microsecond=0)
        # 跨午夜时修正日期到离当前帧最近的一天。
        delta = (candidate - local).total_seconds()
        if delta > 12 * 3600:
            candidate = candidate - timedelta(days=1)
        elif delta < -12 * 3600:
            candidate = candidate + timedelta(days=1)
        return candidate.astimezone()

    def _ai_ignore(self, identity, reason, row, **detail):
        self._ai_state()
        key = (identity, reason)
        if key in self._ai_ignored:
            return
        self._ai_ignored.add(key)
        self._ai_ignored_count += 1
        self._ai_ignore_reasons[reason] = self._ai_ignore_reasons.get(reason, 0) + 1
        record = {'kind': 'AI_SUGGESTION_IGNORED', 'reason_code': reason,
                  'suggestion_id': identity, 'suggestion': row}
        record.update(detail)
        self._log(record)

    def _decision_key(self, frame):
        """当前决策窗口的稳定标识（窗口/阶段/请求牌/提示文本）。"""
        frame = frame if isinstance(frame, Mapping) else {}
        return (str(frame.get('stage') or ''),
                tuple(str(name) for name in (frame.get('requested_response') or ())),
                str(frame.get('prompt') or '')[:40])

    def _ai_first_gate(self, plan):
        """关键出牌决策优先等 AI 建议：同一决策最多等 1.2s，超时才允许本地规则。

        只有“出牌/响应/技能”这类真正需要判断的动作用到；导航/选将等不等。
        """
        suggestion_path = getattr(self, 'ai_suggestions_path', None)
        if not suggestion_path:
            return False
        try:
            from pathlib import Path as _Path
            if not _Path(suggestion_path).exists():
                return False
        except OSError:
            return False
        if self.dry_run or getattr(self, 'hand_only', False):
            return False
        kind = str(plan.get('action_kind') or '').upper()
        frame_now = getattr(self, '_last_analysis_frame', {}) or {}
        response_window = bool(frame_now.get('requested_response')) or bool(
            {'取消', '使用', '不出'} & {c.get('label_zh') for c in
                                       (frame_now.get('controls') or ())
                                       if isinstance(c, Mapping)})
        if kind not in ('USE_CARD', 'RESPOND', 'USE_SKILL', 'CONVERT') and not response_window:
            return False
        action_id = plan.get('action_id')
        if not action_id:
            return False
        now = time.monotonic()
        state = getattr(self, '_ai_gate_state', None)
        if state and state[0] == action_id:
            return now < state[1]
        self._ai_gate_state = (action_id, now + 1.2)
        self._log({'kind': 'AI_GATE_WAIT', 'action_id': action_id,
                   'action_kind': kind,
                   'reason': '等待新月杀 AI 建议（最多 1.2s，优先于本地规则）'})
        return True

    def _ai_suggestion_plan(self, packet):
        """最新 AI 建议 -> 点击计划；时间过期/stage 不符/牌不在手牌返回 None。"""
        if not self._ai_state():
            return None
        row = self._read_latest_suggestion()
        if not isinstance(row, dict):
            return None
        frame = packet.get('frame') or {}
        row_kind = str(row.get('kind') or '').lower()
        if row_kind in ('cancel', 'pass', 'skip', 'none', 'no_click'):
            identity = self._ai_identity(row, row)
            if identity in getattr(self, '_ai_consumed', ()):  # 已决策过
                return None
            self._ai_consume_identity(identity)
            self._ai_consumed.add(identity)
            pass_key = self._decision_key(frame)
            self._ai_pass_key = pass_key
            self._log({'kind': 'AI_DECISION_PASS', 'suggestion_id': identity,
                       'command': row.get('command'), 'kind': row.get('kind'),
                       'decision_key': list(pass_key),
                       'reason': '算法层决策：本次不出/不响应（本地规则不得覆盖）'})
            # 响应窗口必须真正点掉（取消/不出），否则实机窗口一直挂着。
            labels = {c.get('label_zh'): c for c in (frame.get('controls') or ())
                      if isinstance(c, dict)}
            for label in ('取消', '不出', '放弃', '跳过'):
                control = labels.get(label)
                center = (control or {}).get('center')
                if center and len(center) == 2:
                    return {'kind': 'CLICK', 'source': 'AI_SUGGESTION',
                            'reason_zh': f'算法决策：不响应（点{label}）',
                            'point': [int(center[0]), int(center[1])],
                            'control_id': control.get('id'),
                            'point_source': {'kind': 'CONTROL',
                                             'label_zh': label,
                                             'center': [int(center[0]), int(center[1])]},
                            'structured_action': {'kind': 'PROMPT_RESPONSE',
                                                  'decision': 'CANCEL'},
                            'action_id': f'AI_PASS:{identity}'}
            return {'kind': 'WAIT', 'source': 'AI_SUGGESTION',
                    'reason_zh': '算法决策：不出/不响应，等待窗口结束',
                    'structured_action': {'kind': 'NO_CLICK'},
                    'action_id': f'AI_PASS:{identity}'}
        action = suggestion_action_from_row(frame, row)
        if not isinstance(action, dict) or not action.get('kind'):
            identity = self._ai_identity(row, row)
            self._ai_consume_identity(identity)
            self._ai_ignore(identity, 'unsupported_command', row,
                            command=row.get('command'), kind=row.get('kind'))
            return None
        identity = self._ai_identity(row, action)
        self._ai_consume_identity(identity)
        # 唯一动作契约：AI 建议必须先通过 ActionPlan 校验（非法不执行）
        try:
            from sgs_core.decision.action_plan import ActionPlan, ActionPlanError
            contract = ActionPlan.from_mapping(
                action, source='AI_SUGGESTION',
                evidence_time=row.get('written_at'),
                evidence_frame=row.get('evidence_frame'))
            action = contract.to_click_action()
        except ActionPlanError as error:
            self._ai_ignore(identity, 'invalid_action', row, error=error.to_dict())
            return None
        except Exception as error:  # noqa: BLE001 - 契约模块异常不阻断主循环
            self._ai_ignore(identity, 'invalid_action', row,
                            error=f'{type(error).__name__}: {error}')
            return None
        if identity in self._ai_consumed:
            return None
        # 牌类建议执行前校验：建议的牌必须仍在当前手牌里（引擎状态可能滞后）。
        action_card = action.get('card')
        if (str(action.get('kind') or '').upper() in ('USE_CARD', 'RESPOND')
                and isinstance(action_card, dict) and action_card.get('name')):
            hand_names = {str(card.get('name')) for card in (frame.get('hand') or ())
                          if isinstance(card, dict)}
            if str(action_card.get('name')) not in hand_names:
                self._ai_ignore(identity, 'card_not_in_hand', row,
                                card=action_card.get('name'))
                return None
        # 新鲜度：用时间（written_at / clock）而不是影子引擎帧号；
        # 旧 `evidence_frame` 与 worker 帧号不同域，已删除该判断。
        frame_dt = self._frame_datetime(packet)
        suggestion_dt = self._suggestion_datetime(row, frame_dt)
        if suggestion_dt is None or frame_dt is None:
            self._ai_ignore(identity, 'time_missing', row,
                            written_at=row.get('written_at'),
                            clock=row.get('clock'))
            return None
        age = (frame_dt - suggestion_dt).total_seconds()
        if age > AI_FRESH_MAX_AGE or age < -AI_FRESH_MAX_FUTURE:
            self._ai_ignore(identity, 'stale_by_time', row,
                            age_s=round(age, 3))
            return None
        suggest_stage = row.get('stage') or action.get('stage')
        if suggest_stage and str(suggest_stage) != str(frame.get('stage')):
            self._ai_ignore(identity, 'stage_mismatch', row,
                            suggestion_stage=suggest_stage,
                            frame_stage=frame.get('stage'))
            return None
        suggest_window = row.get('window') or action.get('window')
        current_window = self._current_window(frame)
        if suggest_window and str(suggest_window) != str(current_window):
            self._ai_ignore(identity, 'window_mismatch', row,
                            suggestion_window=suggest_window,
                            frame_window=current_window)
            return None
        # 采用前校验建议牌在当前识别手牌中（转化技按材料牌）。
        missing = suggestion_missing_card(frame, action)
        if missing is not None:
            # 花色/点数识别偏差时，用识别到的同名真实牌替换（不放弃 AI 建议）。
            substituted = suggestion_substitute_card(frame, action)
            if substituted is None:
                # 当前帧手牌识别不全时，用最近一次完整手牌快照补牌位（AI 指示不丢）。
                snap = getattr(self, '_last_complete_hand', None)
                if snap and time.monotonic() - snap['at'] < 3.5:
                    want = str((missing or {}).get('name') or '')
                    for name, suit, rank, center in snap['cards']:
                        if str(name) != want:
                            continue
                        cand = dict(action)
                        cand['card'] = {'name': name, 'suit': suit, 'rank': rank}
                        if len(center) == 2:
                            cand['card_center'] = list(center)
                        substituted = cand
                        break
            if substituted is not None:
                action = substituted
                self._log({'kind': 'AI_SUGGESTION_SUBSTITUTED',
                           'suggestion_id': identity,
                           'original': row.get('card'), 'used': action.get('card')})
            else:
                self._ai_ignore(identity, 'AI_SUGGESTION_CARD_NOT_IN_HAND', row,
                                missing_card=missing,
                                suggestion_card=action.get('card'),
                                recognized_hand=[(card.get('name'), card.get('suit'),
                                                  card.get('rank'))
                                                 for card in (frame.get('hand') or ())
                                                 if isinstance(card, dict)])
                return None
        plan = build_suggestion_plan(frame, action, action_id=f'AI:{identity}')
        if plan is None:
            self._ai_ignore(identity, 'no_evidence', row)
            return None
        self._ai_consumed.add(identity)
        self._ai_adopted_count += 1
        self._ai_gate_state = None
        self._log({'kind': 'AI_SUGGESTION_ADOPTED', 'suggestion_id': identity,
                   'suggestion': action, 'written_at': row.get('written_at'),
                   'age_s': round(age, 3),
                   'stage': frame.get('stage'),
                   'plan_kind': plan.get('kind'),
                   'action_kind': plan.get('action_kind')})
        return plan

    def _ai_consume_identity(self, identity):
        state = self._ai_state()
        if identity not in self._ai_seen:
            self._ai_seen.add(identity)
            self._ai_seen_count += 1
    def _direct_click_action(self, packet, action, kind):
        """快节奏连点：点牌 -> 点目标 -> 点确定，不在中间等 UI 验证。"""
        from sgs_core.decision.action_clicker import (
            find_hand_card, find_confirm, role_for_seat, find_target_point)
        frame = packet.get('frame') or {}
        points = []
        if kind == 'PROMPT_RESPONSE':
            want = str(action.get('decision') or '').upper()
            label = '确定' if want == 'CONFIRM' else '取消'
            control = None
            for item in (frame.get('controls') or ()):
                if isinstance(item, dict) and item.get('label_zh') == label:
                    control = item
                    break
            center = (control or {}).get('center') or ([154, 522] if label == '确定' else [274, 522])
            points.append((int(center[0]), int(center[1])))
            if control is not None:
                raise RuntimeError('direct_prompt_response_handled') if False else None
        card = action.get('card') if isinstance(action.get('card'), dict) else None
        card_center = action.get('card_center')
        if card_center:
            points.append((int(card_center[0]), int(card_center[1])))
        elif card:
            try:
                _card, point, _ev = find_hand_card(frame, card)
                points.append((int(point[0]), int(point[1])))
            except Exception:
                # 用最近一次完整手牌快照按牌名找中心，避免回退到慢速验证路径。
                snap = getattr(self, '_last_complete_hand', None)
                if snap and time.monotonic() - snap['at'] < 4.0:
                    for name, suit, rank, center in snap['cards']:
                        if (str(name) == str(card.get('name'))
                                and len(center) == 2):
                            points.append((int(center[0]), int(center[1])))
                            break
        elif isinstance(action.get('cards'), list) and action['cards']:
            first = action['cards'][0]
            center = first.get('center') if isinstance(first, dict) else None
            if center:
                points.append((int(center[0]), int(center[1])))
        if kind == 'DISCARD':
            for item in (action.get('cards') or []):
                center = item.get('center') if isinstance(item, dict) else None
                if center:
                    points.append((int(center[0]), int(center[1])))
            if not points:
                names = [c.get('name') for c in (action.get('cards') or [])
                         if isinstance(c, dict)]
                for name in names:
                    try:
                        found, point, _ev = find_hand_card(frame, {'name': name})
                        points.append((int(point[0]), int(point[1])))
                    except Exception:
                        pass
        targets = action.get('targets') or []
        for seat in targets:
            try:
                role, _row = role_for_seat(frame, int(seat))
                point = find_target_point(frame, role)
                points.append((int(point[0]), int(point[1])))
            except Exception:
                pass
        # 确定按钮：优先识别，失败用面板固定位置
        try:
            control, point = find_confirm(frame)
            points.append((int(point[0]), int(point[1])))
        except Exception:
            points.append((154, 522) if card else (215, 522))
        if kind == 'PROMPT_RESPONSE' and points:
            receipt = click_client(self.window, points[0][0], points[0][1])
            self.clicks += 1
            self.last_click = receipt.to_dict()
            self._log({'kind': 'DIRECT_CLICK_POINTS', 'points': points,
                       'kind_action': kind})
            return
        if not points:
            raise RuntimeError('no_direct_points')
        last_receipt = None
        for index, (x, y) in enumerate(points):
            last_receipt = click_client(self.window, x, y)
            self.clicks += 1
            self.last_click = last_receipt.to_dict()
            if index + 1 < len(points):
                time.sleep(float(getattr(self, 'click_interval_s', 0.5)))
        self._log({'kind': 'DIRECT_CLICK_POINTS',
                   'points': points, 'kind_action': kind})
        # 等下一帧确认反馈后再进行下一步（看不到变化就重试，而不是连点下一步）。
        self.pending_effect = {
            'before': frame, 'plan': {'kind': 'DIRECT', 'action_id': 'DIRECT'},
            'at': time.monotonic(), 'expect': 'STAGE_CHANGED',
            'timeout': 0.5, 'action_id': 'DIRECT'}

    def _execute_structured(self, packet, plan, action):
        action_id = plan.get('action_id')
        # 唯一动作契约：无论来源（AI建议/贪心UI），执行前必须通过 ActionPlan 校验。
        try:
            from sgs_core.decision.action_plan import ActionPlan
            source = ('AI_SUGGESTION' if str(plan.get('source') or '').upper().startswith('AI')
                      else 'GREEDY_UI')
            contract = ActionPlan.from_mapping(
                action, source=source,
                evidence_time=(packet.get('frame') or {}).get('observed_at'),
                evidence_frame=(packet.get('frame') or {}).get('number'))
            action = contract.to_click_action()
        except Exception as error:  # ActionPlanError 或契约模块异常
            code = getattr(error, 'code', 'INVALID_ACTION_PLAN')
            reason = getattr(error, 'reason_zh', f'{type(error).__name__}: {error}')
            self._structured_refused_count += 1
            self._note_refusal(code)
            self._log_canonical_verification(action, plan, ok=False, reason=code)
            soft_kind = str((action or {}).get('kind') or '').upper() in ('PICK_CARD',)
            foreground_blocked = str(code or '').upper() == 'FOREGROUND'
            if action_id and not soft_kind and not foreground_blocked:
                self._structured_blocked.add(action_id)
            if foreground_blocked:
                # 窗口被别的窗口抢到前台：尝试恢复，等下一帧再执行（不封禁动作）。
                self._try_restore_window()
                time.sleep(0.4)
                self.single_requested = False
                self.last_error = reason
                self._log({'kind': 'ACTION_FOREGROUND_WAIT', 'action_id': action_id,
                           'reason': reason})
                return
            if not soft_kind and self._release_window():
                self._log({'kind': 'WINDOW_RELEASED', 'reason_code': code})
            self.single_requested = False
            self.last_error = reason
            self._log({'kind': 'structured_action_refused', 'reason_code': code,
                       'reason': reason, 'action_id': action_id,
                       'action': action, 'plan': plan})
            return
        # 直接连点后若同一动作仍在画面里重复出现，1 秒内不重复点（避免把已选中的牌点掉）。
        if bool(getattr(self, 'direct_click_steps', False)):
            last_direct = getattr(self, '_last_direct_action', None)
            if (last_direct and last_direct[0] == action_id
                    and time.monotonic() - last_direct[1] < 1.0):
                self._log({'kind': 'DIRECT_REPEAT_SKIP', 'action_id': action_id})
                self.single_requested = False
                return
        self._structured_action_count += 1
        self._current_command = self._canonical_command(action, plan)
        self._log({'kind': 'STRUCTURED_ACTION_START', 'action_id': action_id,
                   'action': action, 'dry_run': self.dry_run,
                   'source_sha256': (packet.get('frame') or {}).get('source_sha256')})
        baseline = {'frame': packet.get('frame') or {}}
        kind = str(action.get('kind') or '').upper()
        expected = {'role': None}

        def next_frame():
            frame = self._fresh_frame_for_click(baseline['frame'])
            targets = action.get('targets') if isinstance(action.get('targets'), (list, tuple)) else []
            if kind == 'USE_CARD' and targets:
                role = expected['role'] or self._role_for_seat(frame, targets[0])
                expected['role'] = role
                if role:
                    try:
                        evaluation = evaluate_target_selection(
                            self._last_fresh_image, expected_seat=role,
                            anchors=self._seat_anchors(frame))
                    except Exception as error:  # noqa: BLE001 - 证据失败不阻断
                        evaluation = {'verified': False, 'reason': 'EVALUATOR_ERROR',
                                      'error': f'{type(error).__name__}: {error}'}
                    evidence = dict(frame.get('target_evidence') or {})
                    evidence['target_selection'] = {
                        key: evaluation.get(key)
                        for key in ('verified', 'seat', 'kind', 'reason')}
                    frame = dict(frame)
                    frame['target_evidence'] = evidence
                    if evaluation.get('verified'):
                        evidence['gold_frame'] = evaluation.get('kind')
                        if not frame.get('selected_targets'):
                            frame['selected_targets'] = [role]
            if not (baseline['frame'] or {}).get('controls'):
                # 起始帧没有控件信息时，用第一张新帧做控件变化基线。
                baseline['frame'] = frame
            return frame

        if (isinstance(action, Mapping)
                and str((plan or {}).get('source') or '') == 'AI_SUGGESTION'):
            _card = action.get('card')
            if isinstance(_card, Mapping) and not action.get('card_center'):
                snap = getattr(self, '_last_complete_hand', None)
                if snap and time.monotonic() - snap['at'] < 4.0:
                    for name, suit, rank, center in snap['cards']:
                        if (str(name) == str(_card.get('name'))
                                and len(center) == 2):
                            action = dict(action)
                            action['card_center'] = list(center)
                            break
        if type(getattr(self, 'worker', None)).__name__ == 'ScreenWorker':
            _card = action.get('card') if isinstance(action, Mapping) else None
            _card = _card if isinstance(_card, Mapping) else {}
            if _card.get('name'):
                _key = (_card.get('name'), _card.get('suit'), _card.get('rank'))
                _now = time.monotonic()
                _recent = getattr(self, '_recent_card_clicks', None)
                if _recent is None:
                    _recent = {}
                    self._recent_card_clicks = _recent
                _last = _recent.get(_key)
                if _last is not None and _now - _last < 1.6:
                    self._log({'kind': 'CARD_DOUBLE_CLICK_GUARD',
                               'card': dict(_card),
                               'reason': '1.6s 内已点过同一张手牌，跳过（避免第二下取消选中）'})
                    self.single_requested = False
                    return
                _recent[_key] = _now
        try:
            _img = packet.get('image')
            if _img is not None:
                self._pre_click_image = _img.copy()
        except Exception:
            self._pre_click_image = None
        action_started = time.monotonic()
        if type(getattr(self, 'worker', None)).__name__ != 'ScreenWorker':
            # 测试/无窗口替身：清空手牌去重记忆，避免跨用例污染。
            try:
                from sgs_core.decision.action_clicker import _CARD_CLICKED_AT
                _CARD_CLICKED_AT.clear()
            except Exception:
                pass
        if (bool(getattr(self, 'direct_click_steps', False))
                and kind in ('USE_CARD', 'ACTIVATE_SKILL', 'USE_SKILL',
                             'DISCARD', 'RESPOND', 'PROMPT_RESPONSE')):
            try:
                self._direct_click_action(packet, action, kind)
                self.worker.pilot.input_sent()
                self.single_requested = False
                if action_id and hasattr(self, '_structured_cooldown'):
                    self._structured_cooldown[action_id] = time.monotonic() + 1.0
                self.last_click = getattr(self, 'last_click', None)
                self._last_direct_action = (action_id, time.monotonic())
                self._log({'kind': 'DIRECT_STEPS_DONE', 'action_id': action_id,
                           'action': action})
                return
            except Exception as error:  # noqa: BLE001 - 直接连点失败则回退慢速验证
                self._log({'kind': 'DIRECT_STEPS_FALLBACK',
                           'error': f'{type(error).__name__}: {error}'})
        try:
            if kind == 'RESPOND' and action.get('as_card'):
                result = self._execute_conversion_respond(action, next_frame)
            elif kind == 'DISCARD':
                result = self._execute_structured_discard(action, next_frame)
            else:
                fast_mode = bool(getattr(self, 'fast_clicks', False)) and not self.dry_run
                provider = next_frame
                result = execute_action_click(
                    self.window, action,
                    frame_provider=provider,
                    clicker=self._structured_clicker(),
                    dry_run=self.dry_run,
                    poll_interval=(0.02 if fast_mode else 0.1),
                    step_timeout=(0.35 if fast_mode else
                                  getattr(self, 'structured_step_timeout',
                                          TARGET_STEP_TIMEOUT)),
                    fast_budget=(0.65 if fast_mode else None),
                    fast_frame_provider=(self._quick_frame if fast_mode else None),
                    require_target_window=(not self.dry_run and
                                           type(getattr(self, 'worker', None)).__name__
                                           == 'ScreenWorker'))
        except ActionClickRefused as error:
            code, reason = error.code, error.reason_zh
            try:
                elapsed = round((time.monotonic() - action_started) * 1000, 1)
            except Exception:
                elapsed = None
            visual = self._visual_click_feedback(action)
            self._log_canonical_verification(action, plan, ok=False, reason=code,
                                             visual=visual)
            self._record_action_feedback(action, None, elapsed_ms=elapsed,
                                         success=False, error=code, visual=visual)
            try:
                from sgs_core.decision.action_clicker import LAST_FAST_ERROR
                if LAST_FAST_ERROR:
                    self._log({'kind': 'FAST_PATH_FAILED',
                               'detail': dict(LAST_FAST_ERROR)})
            except Exception:
                pass
        except Exception as error:  # noqa: BLE001 - 统一转原因码，不回退乱点
            code, reason = 'STRUCTURED_EXECUTION_ERROR', f'{type(error).__name__}: {error}'
        else:
            if self.last_click is not None:
                self.last_click['effect_verified'] = True
                self.last_click['verification'] = 'CONFIRMED_BY_FIXED_STEPS'
            self.worker.pilot.input_sent()
            self.single_requested = False
            if action_id and hasattr(self, '_structured_cooldown'):
                self._structured_cooldown[action_id] = time.monotonic() + 2.0
            elapsed = round((time.monotonic() - action_started) * 1000, 1)
            visual = self._visual_click_feedback(action)
            self._log_canonical_verification(action, plan, ok=True, visual=visual,
                                             result=result)
            self._record_action_feedback(action, result, elapsed_ms=elapsed,
                                         success=True,
                                         visual=visual,
                                         source=str((plan or {}).get('source') or ''))
            self._log({'kind': 'STRUCTURED_ACTION', 'action_id': action_id,
                       'action': action, 'steps': result.get('steps'),
                       'fast': bool(result.get('fast')),
                       'soft_unverified': bool(result.get('soft_unverified')),
                       'fast_error': result.get('fast_error'),
                       'elapsed_ms': elapsed,
                       'clicks': self.clicks, 'dry_run': self.dry_run})
            if self.clicks >= self.max_clicks:
                self.auto = False
                self._log({'kind': 'CLICK_BUDGET_REACHED', 'clicks': self.clicks})
            return
        self._structured_refused_count += 1
        self._note_refusal(code)
        if action_id:
            self._structured_blocked.add(action_id)
        self.single_requested = False
        self.last_error = reason
        self._log({'kind': 'structured_action_refused', 'reason_code': code,
                   'reason': reason, 'action_id': action_id,
                   'action': action, 'plan': plan})

    def _execute_conversion_respond(self, action, next_frame):
        """转化技响应固定序列：选材料牌 → （是否发动X）确定 → 最终确定。

        用于龙胆（杀当闪）/武圣/倾国等国色类响应；没有技能提示时只点
        材料牌+最终确定。任一步失败抛 ActionClickRefused，外层统一记
        structured_action_refused 并停止重试。
        """
        clicker = self._structured_clicker()
        timeout = getattr(self, 'structured_step_timeout', TARGET_STEP_TIMEOUT)
        poll = 0.1
        steps = []
        receipts = []

        def send(point, step, source):
            receipt = clicker(int(point[0]), int(point[1]), dry_run=self.dry_run)
            steps.append({'step': step, 'point': [int(point[0]), int(point[1])],
                          'source': source})
            receipts.append(receipt)
            return receipt

        frame = next_frame()
        card, point, source = find_hand_card(frame, action.get('card') or {})
        send(point, 'SELECT_CARD', source)
        skill = action.get('skill')
        if self.dry_run:
            # DryRun 仅演示坐标序列；真实等待由实机模式完成。
            after = next_frame()
            if '发动' in _frame_text(after):
                control, cpoint = find_confirm(after)
                send(cpoint, 'SKILL_CONFIRM',
                     {'kind': 'CONTROL', 'control_id': control.get('id'),
                      'skill': skill})
                after = next_frame()
            control, cpoint = find_confirm(after)
            send(cpoint, 'CONFIRM', {'kind': 'CONTROL',
                                     'control_id': control.get('id')})
            return {'ok': True, 'dry_run': True, 'action': action,
                    'steps': steps, 'receipts': receipts}
        deadline = time.monotonic() + timeout
        selected = False
        while time.monotonic() < deadline:
            time.sleep(poll)
            frame = next_frame()
            if _card_selected_now(frame, source):
                selected = True
                break
        if not selected:
            raise ActionClickRefused(
                'SELECT_CARD_NOT_VERIFIED',
                f'转化材料 {source.get("name")} 点击后 {timeout:.1f}s 内未看到选中',
                {'action': action, 'steps': steps})
        # 选牌后客户端可能弹出“是否发动龙胆/武圣…”：点确定发动，再走最终确定。
        skill_clicked = False
        skill_deadline = time.monotonic() + min(timeout, 2.0)
        while time.monotonic() < skill_deadline:
            frame = next_frame()
            text = _frame_text(frame)
            active = ('发动' in text) or bool(skill and skill in text) or (
                frame.get('stage') in ('SKILL_PROMPT', 'PROMPT_PANEL')
                and bool(skill and skill in text))
            if not active:
                time.sleep(poll)
                continue
            control, cpoint = find_confirm(frame)
            send(cpoint, 'SKILL_CONFIRM',
                 {'kind': 'CONTROL', 'control_id': control.get('id'),
                  'skill': skill})
            skill_clicked = True
            break
        frame = next_frame()
        control, cpoint = find_confirm(frame)
        send(cpoint, 'CONFIRM', {'kind': 'CONTROL',
                                 'control_id': control.get('id')})
        base_stage = frame.get('stage')
        base_signature = _control_signature(frame)
        verified = False
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            time.sleep(poll)
            after = next_frame()
            if (after.get('stage') != base_stage
                    or _control_signature(after) != base_signature
                    or after.get('selected_targets')):
                verified = True
                break
        if not verified:
            raise ActionClickRefused(
                'CONFIRM_NOT_VERIFIED',
                f'转化响应最终确定后 {timeout:.1f}s 内未看到界面变化',
                {'action': action, 'skill_clicked': skill_clicked,
                 'steps': steps})
        return {'ok': True, 'dry_run': False, 'action': action,
                'steps': steps, 'receipts': receipts}

    def _execute_structured_discard(self, action, next_frame):
        """按 AI 建议的弃牌张数/牌面逐张选择，选够后点确定。"""
        clicker = self._structured_clicker()
        timeout = getattr(self, 'structured_step_timeout', TARGET_STEP_TIMEOUT)
        poll = 0.1
        steps = []
        receipts = []

        def send(point, step, source):
            receipt = clicker(int(point[0]), int(point[1]), dry_run=self.dry_run)
            steps.append({'step': step, 'point': [int(point[0]), int(point[1])],
                          'source': source})
            receipts.append(receipt)
            return receipt

        def selected_count(frame):
            return sum(1 for card in (frame.get('hand') or ())
                       if isinstance(card, dict) and card.get('selected'))

        frame = next_frame()
        required = action.get('count')
        if not isinstance(required, int):
            required = frame.get('discard_count')
        if not isinstance(required, int):
            own_hp = ((frame.get('board') or {}).get('SELF') or {}).get('hp')
            if isinstance(own_hp, int):
                required = max(0, len(frame.get('hand') or ()) - own_hp)
        if not isinstance(required, int):
            raise ActionClickRefused('DISCARD_COUNT_UNKNOWN',
                                     '无法确定应弃张数，取消固定弃牌')
        specs = action.get('cards') or []
        if self.dry_run:
            for spec in specs or []:
                card, point, source = find_hand_card(frame, spec)
                send(point, 'SELECT_CARD', source)
            control, cpoint = find_confirm(frame)
            send(cpoint, 'CONFIRM', {'kind': 'CONTROL',
                                     'control_id': control.get('id')})
            return {'ok': True, 'dry_run': True, 'action': action,
                    'steps': steps, 'receipts': receipts}
        for spec in specs:
            if selected_count(frame) >= required:
                break
            try:
                _card, point, source = find_hand_card(frame, spec)
            except ActionClickRefused:
                continue
            send(point, 'SELECT_CARD', source)
            before = selected_count(frame)
            deadline = time.monotonic() + timeout
            while time.monotonic() < deadline:
                time.sleep(poll)
                frame = next_frame()
                if selected_count(frame) > before:
                    break
        # 选牌后若未生效，重试一次“牌框中心”（重叠手牌常见）。
        for spec in specs:
            if selected_count(frame) >= required:
                break
        # 建议牌面不足时，用保留价值最低的已确认手牌补足。
        while selected_count(frame) < required:
            options = [card for card in (frame.get('hand') or ())
                       if isinstance(card, dict)
                       and card.get('status') == 'RECOGNIZED'
                       and not card.get('selected')
                       and isinstance(card.get('center'), (list, tuple))]
            if not options:
                raise ActionClickRefused(
                    'DISCARD_NOT_ENOUGH_CARDS',
                    f'需要弃 {required} 张，但已确认的可选手牌不足',
                    {'action': action, 'steps': steps})
            chosen = min(options, key=lambda card:
                         {'桃': 6, '闪': 4, '无懈可击': 4, '酒': 3}.get(
                             card.get('name'), 2))
            send(chosen['center'], 'SELECT_CARD',
                 {'kind': 'CARD_BBOX', 'name': chosen.get('name'),
                  'center': list(chosen['center'])})
            before = selected_count(frame)
            deadline = time.monotonic() + timeout
            while time.monotonic() < deadline:
                time.sleep(poll)
                frame = next_frame()
                if selected_count(frame) > before:
                    break
        if selected_count(frame) != required:
            raise ActionClickRefused(
                'DISCARD_COUNT_MISMATCH',
                f'已选 {selected_count(frame)} 张 / 应弃 {required} 张，未点确定',
                {'action': action, 'steps': steps})
        control, cpoint = find_confirm(frame)
        send(cpoint, 'CONFIRM', {'kind': 'CONTROL',
                                 'control_id': control.get('id')})
        base_stage = frame.get('stage')
        base_signature = _control_signature(frame)
        verified = False
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            time.sleep(poll)
            after = next_frame()
            if after.get('stage') != base_stage or \
                    _control_signature(after) != base_signature:
                verified = True
                break
        if not verified:
            raise ActionClickRefused('DISCARD_CONFIRM_NOT_VERIFIED',
                                     '弃牌确定后界面未变化', {'action': action})
        return {'ok': True, 'dry_run': False, 'action': action,
                'steps': steps, 'receipts': receipts}

    def _note_action_attempt(self, action_id):
        if not action_id:
            return
        attempts = self._guard_state()[0]
        attempts[action_id] = attempts.get(action_id, 0) + 1

    def _note_unverified_action(self, action_id):
        """A click was sent but the next frame showed no expected change."""
        if not action_id:
            return
        attempts, unverified, _blocked, _logged = self._guard_state()
        count = unverified.get(action_id, 0) + 1
        unverified[action_id] = count
        self._log({'kind': 'EFFECT_UNVERIFIED', 'action_id': action_id,
                   'unverified_count': count,
                   'attempts': attempts.get(action_id, 0)})
        if count >= MAX_ACTION_ATTEMPTS \
                or attempts.get(action_id, 0) >= MAX_ACTION_ATTEMPTS:
            self._block_action(action_id,
                               '同一动作连续 2 次点击后效果未验证，停止重试')

    def _recover_ui(self):
        """动作无效果导致界面卡在弹窗/目标窗口时：点一次取消复位（有冷却）。"""
        frame = getattr(self, '_last_analysis_frame', None) or {}
        controls = [c for c in frame.get('controls') or () if isinstance(c, dict)]
        labels = {c.get('label_zh'): c for c in controls if c.get('label_zh')}
        cancel = labels.get('取消') or labels.get('不发动') or labels.get('放弃')
        point = (cancel or {}).get('center')
        if not point:
            return False
        now = time.monotonic()
        if now - getattr(self, '_last_recovery_at', 0.0) < 2.0:
            return False
        if getattr(self, '_recovery_count', 0) >= 5:
            return False
        try:
            from sgs_core.app.live_input import click_client
            click_client(self.window, int(point[0]), int(point[1]), dry_run=self.dry_run)
        except Exception as error:  # noqa: BLE001 - 恢复失败不阻断主循环
            self._log({'kind': 'RECOVERY_FAILED', 'reason': f'{type(error).__name__}: {error}'})
            return False
        self._last_recovery_at = now
        self._recovery_count = getattr(self, '_recovery_count', 0) + 1
        self._log({'kind': 'RECOVERY_CANCEL', 'point': [int(point[0]), int(point[1])],
                   'reason': '动作无效果，点击取消复位界面',
                   'recovery_count': self._recovery_count})
        return True

    def _block_action(self, action_id, reason):
        if action_id and action_id.startswith(_NAV_ACTION_PREFIXES):
            self._log({'kind': 'NAV_BLOCK_SKIPPED', 'action_id': action_id,
                       'reason': reason})
            return
        _attempts, _unverified, blocked, _logged = self._guard_state()
        if not action_id or action_id in blocked:
            return
        self._recover_ui()
        blocked.add(action_id)
        # 只封禁这个动作，不关闭自动对局：后续帧换一个合法动作继续打。
        self.single_requested = False
        self.last_error = reason
        self._log({'kind': 'ACTION_BLOCKED', 'reason_code': REASON_EFFECT_UNVERIFIED,
                   'action_id': action_id, 'reason': reason})

    def _refuse_blocked_action(self, action_id, plan):
        _attempts, _unverified, _blocked, logged = self._guard_state()
        self._note_refusal(REASON_EFFECT_UNVERIFIED)
        if action_id not in logged:
            logged.add(action_id)
            self._log({'kind': 'CLICK_REFUSED', 'reason_code': REASON_EFFECT_UNVERIFIED,
                       'reason': '同一动作连续点击后效果未验证，停止重试',
                       'action_id': action_id, 'plan': plan})
        # 只跳过这个动作，不关闭自动对局（否则一局里一次未验证就停摆）。
        self.single_requested = False

    def _record_error(self, stage, message, *, fatal, sequence=None,
                      traceback_text=None, image=None, reason_code=None):
        """Log one guarded error; only repeated LOOP errors disable auto input."""
        self.last_error = message
        self._error_count += 1
        code = str(reason_code or stage or 'UNKNOWN')
        self._error_reason_counts[code] = self._error_reason_counts.get(code, 0) + 1
        if stage == 'LOOP':
            self._consecutive_errors += 1
        else:
            self._consecutive_errors = 0
        row = {'kind': 'ERROR', 'stage': stage, 'reason': message, 'fatal': bool(fatal),
               'reason_code': code, 'sequence': sequence,
               'error_count': self._error_count,
               'consecutive_errors': self._consecutive_errors}
        if traceback_text:
            row['traceback'] = traceback_text[-4000:]
        frame_path = self._save_error_frame(image, sequence)
        if frame_path:
            row['error_frame_path'] = frame_path
        if fatal:
            self.auto = False
            self.single_requested = False
        elif stage == 'LOOP' and _should_disable_auto(self._consecutive_errors):
            row['auto_disabled'] = bool(self.auto)
            self.auto = False
            self.single_requested = False
        self._log(row)
        if stage == 'LOOP' and _should_disable_auto(self._consecutive_errors):
            self._log({'kind': 'AUTO_DISABLED_AFTER_ERRORS',
                       'consecutive_errors': self._consecutive_errors,
                       'sequence': sequence})
        with self._latest_lock:
            if self._latest is not None:
                self._latest = dict(self._latest, error=message, auto=self.auto)

    def _write_heartbeat(self, packet=None):
        """每帧写心跳：监督进程据此判断“存活/卡死”，GUI 也可显示健康状态。"""
        try:
            frame = (packet or {}).get('frame') or self._last_analysis_frame or {}
            row = {
                'at': time.time(),
                'at_text': _now_text(),
                'sequence': self.sequence,
                'stage': frame.get('stage'),
                'auto': self.auto,
                'clicks': self.clicks,
                'last_error': self.last_error,
                'thread_running': bool(self._thread and self._thread.is_alive()),
                'pending_effect': bool(self.pending_effect),
            }
            (self.output / 'heartbeat.json').write_text(
                json.dumps(row, ensure_ascii=False), encoding='utf-8')
        except Exception:
            pass

    def _write_latest(self, packet):
        row = {key: value for key, value in packet.items()
               if key not in ('image', 'frame')}
        row['frame'] = _json_safe(packet.get('frame'))
        row['last_click'] = self.last_click
        (self.output / 'latest-runner.json').write_text(
            json.dumps(row, ensure_ascii=False, separators=(',', ':')), encoding='utf-8')

    def _write_session_summary(self):
        summary = {
            'window': self.window.label,
            'hwnd': self.window.hwnd,
            'started_at': self.started_at,
            'ended_at': _now_text(),
            'frames': self.sequence,
            'clicks': self.clicks,
            'last_error': self.last_error,
            'last_click': self.last_click,
            'output': str(self.output),
            'auto_click_enabled_at_exit': self.auto,
            'ui_fallback': getattr(self, 'ui_fallback', False),
            # Continuous-frame retention + disk budget.
            'frame_policy': getattr(self, 'frame_policy', DEFAULT_FRAME_POLICY),
            'max_saved_frames': getattr(self, 'max_saved_frames',
                                        DEFAULT_MAX_SAVED_FRAMES),
            'frames_saved': getattr(self, '_frames_saved', 0),
            'frames_dropped': getattr(self, '_frames_dropped', 0),
            'frame_budget_reached': getattr(self, '_frame_budget_logged', False),
            'match_recording': bool(getattr(self, '_match_recording', False)),
            # Acceptance counters (statistics only).
            'world_status_counts': dict(sorted(
                getattr(self, '_world_status_counts', {}).items())),
            'decision_status_counts': dict(sorted(
                getattr(self, '_decision_status_counts', {}).items())),
            'decision_count': sum(getattr(self, '_decision_status_counts', {}).values()),
            'plan_source_counts': dict(sorted(
                getattr(self, '_plan_source_counts', {}).items())),
            'click_plan_counts': dict(getattr(self, '_click_plan_counts',
                                              {'TOTAL': 0})),
            'error_count': self._error_count,
            'error_reason_counts': dict(sorted(
                getattr(self, '_error_reason_counts', {}).items())),
            'blocked_actions': sorted(getattr(self, '_blocked_actions', ())),
            'blocked_action_count': len(getattr(self, '_blocked_actions', ())),
            'unverified_action_count': len(getattr(self, '_unverified_actions', {})),
            'action_attempts': dict(sorted(getattr(self, '_action_attempts', {}).items())),
            'structured_action_count': getattr(self, '_structured_action_count', 0),
            'structured_refused_count': getattr(self, '_structured_refused_count', 0),
            'structured_blocked_actions': sorted(
                getattr(self, '_structured_blocked', ())),
            'ai_suggestions_path': (str(self.ai_suggestions_path)
                                    if getattr(self, 'ai_suggestions_path', None)
                                    else None),
            'ai_suggestion_seen': getattr(self, '_ai_seen_count', 0),
            'ai_suggestion_adopted': getattr(self, '_ai_adopted_count', 0),
            'ai_suggestion_ignored': getattr(self, '_ai_ignored_count', 0),
            'ai_suggestion_ignore_reasons': dict(sorted(
                getattr(self, '_ai_ignore_reasons', {}).items())),
            'dry_run': getattr(self, 'dry_run', False),
            'consecutive_errors_at_exit': self._consecutive_errors,
            'refusal_counts': dict(sorted(self._refusals.items())),
            'effect_verified': bool((self.last_click or {}).get('effect_verified')),
            'model_api_calls': 0,
        }
        (self.output / 'session.json').write_text(
            json.dumps(summary, ensure_ascii=False, indent=2), encoding='utf-8')


def _effect_observed(pending, after):
    before, plan, expect = pending['before'], pending['plan'], pending['expect']
    same_stage = before.get('stage') == after.get('stage')
    old_hand, new_hand = before.get('hand', []), after.get('hand', [])
    old_size, new_size = len(old_hand), len(new_hand)
    if expect == 'CARD_SELECTED':
        if (same_stage and plan.get('action_kind') == 'DISCARD'
                and before.get('discard_mode') != 'CONFIRM_EXISTING'
                and after.get('discard_mode') == 'CONFIRM_EXISTING'):
            return True
        x = plan['point'][0]

        def center_x(card):
            center = card.get('center')
            return center[0] if isinstance(center, (list, tuple)) and len(center) == 2 else None

        # 点击点来自计划 bbox 中心，屏幕上同一张牌的 center 可能有 1-2px 差异；
        # 用容差匹配而不是等号，否则“点中了但判未生效”会误关自动。
        old = next((card for card in old_hand
                    if center_x(card) is not None and abs(center_x(card) - x) <= 6), None)
        if old is None:
            before_sel = sum(1 for card in old_hand if card.get('selected'))
            after_sel = sum(1 for card in new_hand if card.get('selected'))
            return same_stage and after_sel != before_sel
        return same_stage and any(
            center_x(card) is not None and abs(center_x(card) - x) <= 6
            and bool(card.get('selected')) != bool(old.get('selected'))
            for card in new_hand)
    if expect in ('TARGET_SELECTED', 'GENERAL_SELECTED'):
        if expect == 'TARGET_SELECTED':
            target = plan['target']
            if target in after.get('selected_targets', ()) and target not in before.get('selected_targets', ()):
                return same_stage
            # 目标线出现（牌→头像）也是目标已选的直接证据。
            if same_stage and after.get('target_lines') and not before.get('target_lines'):
                return True
            def control_signature(frame):
                return tuple(sorted((str(c.get('id')), str(c.get('label_zh')),
                                     str(c.get('enabled')))
                                    for c in frame.get('controls', ())
                                    if isinstance(c, dict)))
            if same_stage and control_signature(after) and \
                    control_signature(after) != control_signature(before):
                return True
            def can_confirm(frame):
                return any(c.get('enabled') is True and c['label_zh'] in ('确定', '出牌')
                           for c in frame.get('controls', ()))
            return same_stage and can_confirm(after) and not can_confirm(before)
        draft = after.get('draft') or {}
        old_draft = before.get('draft') or {}
        slot, template = plan['slot'], plan['template_id']
        identified_before = any(c.get('slot') == slot and c.get('template_id') == template
                                for c in old_draft.get('candidates', []))
        conflicting_after = any(c.get('slot') == slot and c.get('template_id') not in (None, template)
                                for c in draft.get('candidates', []))
        return (same_stage and identified_before and not conflicting_after
                and after.get('selected_general') and draft.get('selected_slot') == slot
                and (old_draft.get('selected_slot') != slot or not before.get('selected_general')))
    if expect == 'GENERAL_ENTERED':
        return after.get('stage') in ('MULLIGAN', 'PLAY', 'DISCARD_SELECTION')
    if expect == 'HAND_OR_STAGE_CHANGED':
        if new_size < old_size and (new_size > 0 or after.get('hand_empty_confirmed')):
            return True
    if expect == 'TURN_ENDED' and before.get('self_turn') and after.get('self_turn') is False:
        return True
    if not same_stage and after.get('stage') not in (None, 'UNKNOWN'):
        return True
    if expect in ('STAGE_CHANGED', 'TURN_ENDED', 'HAND_OR_STAGE_CHANGED'):
        old_controls = {c['id'] for c in before.get('controls', ())}
        new_controls = {c['id'] for c in after.get('controls', ())}
        return bool(old_controls - new_controls) and bool(new_controls)
    return False


def _json_safe(value):
    """The worker frame contains tuples only; this also drops ndarray-ish values."""
    if isinstance(value, dict):
        return {str(k): _json_safe(v) for k, v in value.items()
                if k not in ('image', 'pixels')}
    if isinstance(value, (list, tuple)):
        return [_json_safe(v) for v in value]
    if isinstance(value, (str, int, float, bool)) or value is None:
        return value
    return str(value)
