from sgs_core.paths import PROJECT_ROOT  # noqa: E402
import os
"""Persistent offline screen-analysis worker. All input is PNG/JSON, no UI input."""
from datetime import datetime,timezone
import hashlib
import json
import re
from pathlib import Path
import sys
import threading
import time
from functools import lru_cache

import cv2
import numpy as np

from 决策引擎.offline_guard import no_network
from sgs_core.common.cards import (read_hand, atlas, rank_atlas,
                                    is_equipped_preview,
                                    recognize_card_name_ocr)
from sgs_core.vision.board import read_board
from sgs_core.vision.portrait_names import PortraitReader, read_self_name
from sgs_core.vision.portrait_status import PortraitStatusReader, read_judgment_panel, read_conversion_prompt
from sgs_core.vision.recognition import recognize,load_profile
from sgs_core.vision.local_ocr import recognize_regions,INTERFACE_REGIONS,EXTRA_REGIONS,preload as preload_ocr
from sgs_core.common.state_sync import ScreenStateSync
from sgs_core.common.turn_context import SCREEN_PLAYERS, read_turn_context
from sgs_core.decision.ui_policy import UiPilot
from sgs_core.common.template_backend import TemplateBackend
from sgs_core.common.public_cards import PublicCardReader
from sgs_core.common.subrequest import build_subrequest
from sgs_core.common.console_match import MatchTimeline
from sgs_core.common.live_draft import read_draft, draft_fingerprint
from sgs_core.common.pipeline_contracts import Frame, Observation, to_dict
from sgs_core.state.stable_state import StableState
from sgs_core.common.stable_events import StableEventAssembler
from sgs_core.state.world_session import WorldSession
from sgs_core.state.card_flow import CardFlowLedger
from sgs_core.common.card_inventory import build as build_card_inventory
from sgs_core.state.situation import ROLE_PID, PHASE_ZH, SituationLog
from sgs_core.state.binding_audit import BindingAudit
from sgs_core.vision.target_line import read_target_lines
from sgs_core.vision.target_line import read_target_rings
from sgs_core.vision.target_line import read_target_signals
from sgs_core.vision.target_line_temporal import TemporalTargetLineDetector
from sgs_core.vision.header_info import read_deck_count
try:  # constraint layer is optional: never let its absence break capture
    from sgs_core.state.world_constraints import evaluate as evaluate_constraints
    from sgs_core.state.world_constraints import compact as compact_constraints
except Exception:  # pragma: no cover - import guard
    evaluate_constraints=None
    compact_constraints=None

ROOT=PROJECT_ROOT
PROFILE=ROOT/'屏幕桥接/profiles/wechat_431/profile.json'

# 每帧最多刷新一个“慢速读屏”（默认关闭；打开后把偶发的 1–2s 长帧摊平）。
SLOW_READ_BUDGET=os.environ.get('SGS_SLOW_READ_BUDGET')=='1'
# “没有缓存条目”的哨兵：与“缓存了一个 None”区分开。
_SLOW_MISSING=object()
# 已停用的异步全窗 OCR 方案用过这个阈值；保留仅为对照实验（当前同步路径不使用）。
UI_TEXT_CLICK_MAX_AGE_MS=float(os.environ.get('SGS_UI_TEXT_CLICK_MAX_AGE_MS') or 1200)


@lru_cache(maxsize=1)
def ruleset_version():
    try:
        from 世界模型.rule_capabilities import RuleCapabilities
        return RuleCapabilities().ruleset_version
    except Exception:
        return 'wechat_2v2/unavailable'


def stable_player_values(snapshot,pid):
    """Confirmed facts only; unconfirmed fields stay None for the legacy sync."""
    fields=snapshot.slots[pid].fields
    def value(name):
        fact=fields[name]
        return to_dict(fact.value) if fact.status=='CONFIRMED' else None
    return {'hp':value('hp'),'max_hp':value('max_hp'),'team':value('faction'),
            'alive':value('alive'),'general_id':value('general'),'general_name':None,
            'equipment':value('equipment'),'judge_zone':value('judge_zone'),
            'armor':value('armor'),'marks':value('marks'),'hand_count':value('hand_count')}


def controls_from_templates(gray, match):
    profile,templates=load_profile(PROFILE);controls=[]
    for spec in profile['templates']:
        if spec['role']!='button':continue
        template=templates[spec['id']];x1,y1,x2,y2=spec['search_rect']
        scores=match(gray[y1:y2,x1:x2],template)
        _,score,_,point=cv2.minMaxLoc(scores)
        if score>=spec.get('threshold',.94):
            controls.append({'id':spec['id'],'label_zh':spec['label_zh'],
                             'center':[round(x1+point[0]+template.shape[1]/2),round(y1+point[1]+template.shape[0]/2)],
                             'score':round(float(score),4)})
    # 结算界面有两种返回按钮样式；宽版模板归一化成 return_room，下游统一处理。
    if (any(c['id']=='return_room_wide' for c in controls)
            and not any(c['id']=='return_room' for c in controls)):
        wide=next(c for c in controls if c['id']=='return_room_wide')
        controls.append({'id':'return_room','label_zh':'返回房间',
                         'center':list(wide['center']),'score':wide['score'],
                         'source':'RETURN_ROOM_WIDE'})
    return controls


SKILL_CLICK_LABELS = ('确定', '确认', '发动', '使用')
SKILL_NON_CLICK_TYPES = ('PASSIVE_MODIFIER', 'LOCKED')


def skill_window_gate(frame):
    """「是否发动【X】」提示的放行判定（纯函数，便于单测）。

    只有同时满足以下条件才放行（返回 {'skill','timing_event','player'}）：
    * 画面读到技能提示名；
    * 该名字在「模型先天的时机期望」∩ 画面证据 里（闭集匹配）；
    * 该技能的发动类型不是被动/锁定（那些自动发动，不能点）；
    * 画面上有可用的确定/发动按钮。
    """
    frame = frame if isinstance(frame, dict) else {}
    prompt = frame.get('skill_prompt') or {}
    name = str(prompt.get('name') or '') if isinstance(prompt, dict) else ''
    if not name:
        return None
    evidence = frame.get('skill_evidence') or {}
    matched = [row for row in (evidence.get('matched') or ())
               if isinstance(row, dict) and str(row.get('skill') or '') == name]
    if not matched:
        return None
    row = matched[0]
    if row.get('feasible') is False:
        return None
    if str(row.get('activation_type') or '').upper() in SKILL_NON_CLICK_TYPES:
        return None
    labels = {str(control.get('label_zh') or '')
              for control in (frame.get('controls') or ())
              if isinstance(control, dict) and control.get('enabled') is not False}
    if not (labels & set(SKILL_CLICK_LABELS)):
        return None
    return {'skill': name,
            'timing_event': row.get('timing_event'),
            'player': row.get('player'),
            'source': row.get('source')}


class ScreenWorker:
    def __init__(self,output, *, input_driven=False, read_public_cards=True, world_replay=None, timing_only=False,
                 ui_fallback=False):
        self.output=Path(output);self.output.mkdir(parents=True,exist_ok=True)
        self.timing_only=timing_only
        self.input_driven=input_driven
        # Explicit opt-in: when the formal world is not ready yet, fall back to
        # the UI-intent pilot so in-match clicks can be exercised and verified.
        # Default off: an unready world must not silently drive input.
        self.ui_fallback=bool(ui_fallback)
        self.pilot=UiPilot(input_driven=input_driven);self.own_max_hp=None;self.ocr_cache={};self.frame_number=0
        self.event_log=None;self._world_state=None;self._event_row_cursor=0
        self.sync=ScreenStateSync('wechat-human-pilot-'+datetime.now().strftime('%Y%m%d_%H%M%S'),'P3')
        self.ruleset=ruleset_version()
        self.stable=StableState(session_id=self.sync.match_id,ruleset_version=self.ruleset,own_seat='P3')
        self.events=StableEventAssembler(self.sync.match_id,own_seat='P3')
        self.world_session=WorldSession(self.sync.match_id,ruleset_version=self.ruleset,own_seat='P3')
        # 世界镜像+决策放到后台线程：每帧全量对齐/搜索要 100~300ms，
        # 不能阻塞截图-识别-点击主循环（帧率优先）。
        self._ws_lock=threading.Lock()
        # 预热重资源（字形模板 / OCR 引擎）：避免第一张难牌在实战中触发 5~10s 的初始化。
        try:
            def _warm_assets():
                try:
                    from sgs_core.common.cards import atlas, rank_atlas
                    atlas(); rank_atlas()
                except Exception:
                    pass
                try:
                    from sgs_core.vision import rapid_text
                    rapid_text.available()
                except Exception:
                    pass
            threading.Thread(target=_warm_assets,daemon=True).start()
        except Exception:
            pass
        self._ws_result_lock=threading.Lock()
        self._ws_thread=None
        self._ws_payload=None
        self._ws_report=None
        self._ws_decision=None
        self._ws_error=None
        self.card_flow=CardFlowLedger()
        self.situation=SituationLog()
        # 高频摸牌动画检测线程送来的事件；每帧分析时取走，交给局面叙述。
        self.pending_draws=[]
        self._draw_lock=threading.Lock()
        # 采样线程的心跳；只有它确实在跑，才不用手牌数字兜底对手摸牌。
        self.watch_heartbeat=0.0
        # 逐条日志由程序在实机运行时自行写出：每个会话目录一份，新对局清空重写。
        self.log_path=self.output/'逐条日志.txt'
        # 合并版：把“更正”补丁并入被更正行（目标回填等），供阅读/算法直接消费。
        self.merged_log_path=self.output/'逐条日志_合并版.txt'
        # 实时子请求映射：日志行号 → 该帧可喂给模拟器的操作输入（选牌/响应/技能支付/按钮）。
        self.subrequest_live_path=self.output/'子请求_live.jsonl'
        self._live_line_count=0
        # 技能事件实时流（CONFIRMED）：供影子引擎“识别确认→引擎执行”
        self.skill_live_path=self.output/'技能_live.jsonl'
        self._skill_live_seen=set()
        # 合并版历史（跨 situation.reset 保留，避免中途重置把前半局日志吞掉）
        self._merged_entries=[]
        self._merged_seen=set()
        self._log_seq=0
        try:
            self.log_path.write_text('',encoding='utf-8')
        except OSError:
            pass
        self._stable_clock_ns=0
        self._prev_stable_snapshot=None
        self.constraint_report=None
        self.bank_revision=None;self.last_frame=None
        self.general_seen_at=0.0
        self.draft_cache=None
        self.template_mode="CPU"
        self.template_backend=TemplateBackend()
        self.public_reader=PublicCardReader() if read_public_cards else None
        self.timeline=MatchTimeline()
        self.binding_audit=BindingAudit()
        self.target_line_detector=TemporalTargetLineDetector(warmup=4)
        self._target_detector_stage=None
        self.previous_stage=None
        self.own_seat=None
        self.own_general=None
        self.portrait_reader=PortraitReader()
        self.self_name_at=0.0
        self.self_name_tries=0
        self.portrait_status=PortraitStatusReader()
        self.turn_memory={'role':None,'at':0.0,'phase':None,'phase_role':None,'phase_at':0.0}
        self.history_cursor=0
        self.bank_revision=self._profile_revision()
        atlas();rank_atlas();preload_ocr()

    def _profile_revision(self):
        return tuple((PROFILE.parent/name).stat().st_mtime_ns for name in ('glyphs.npz','ranks.npz','suits.npz'))

    def note_draws(self,events):
        """摸牌动画线程回调：缓存事件，下一次整帧分析时一起处理。"""
        if not events:
            return
        with self._draw_lock:
            self.pending_draws.extend(events)
            self.pending_draws=self.pending_draws[-32:]

    def take_draw_events(self):
        with self._draw_lock:
            events=self.pending_draws
            self.pending_draws=[]
        return events

    def _stabilize_turn(self,context,stage,responding=False):
        """Bridge one-frame banner/border dropouts without inventing a turn."""
        if stage in ('HUMAN_ROOM','SELECT_GENERAL','MATCH_RESULT') or responding:
            self.turn_memory.update(role=None,phase=None,phase_role=None)
            if responding:
                context.update(turn_seat_role=None,current_turn_player=None,
                               current_phase=None,evidence=None)
            return context
        now=time.monotonic()
        role=context.get('turn_seat_role')
        phase=context.get('current_phase')
        if role:
            self.turn_memory.update(role=role,at=now)
        elif self.turn_memory['role'] and now-self.turn_memory['at']<=1.5:
            role=self.turn_memory['role']
            context.update(turn_seat_role=role,
                           current_turn_player=SCREEN_PLAYERS.get(role),
                           evidence='HELD_ACTIVE_BORDER')
        if phase:
            self.turn_memory.update(phase=phase,phase_role=role,phase_at=now)
        elif (role and role==self.turn_memory['phase_role'] and
              self.turn_memory['phase'] and now-self.turn_memory['phase_at']<=3.0):
            context['current_phase']=self.turn_memory['phase']
            if context.get('evidence') in (None,'HELD_ACTIVE_BORDER'):
                context['evidence']='HELD_PHASE'
        return context

    def _update_canonical(self, frame):
        """识别帧 -> WorldState + 事件流（唯一真相源的落地入口）。"""
        from sgs_core.state.reconciler import reconciled
        from sgs_core.state.event_log import EventLog
        from sgs_core.state.contracts_v2 import EVENT_KINDS

        if self.event_log is None:
            try:
                self.event_log = EventLog(self.output)
            except OSError:
                self.event_log = None
        state, changes = reconciled(frame, self._world_state)
        self._world_state = state
        frame['world_state_v2'] = state.to_dict()
        frame['world_state_changes'] = changes
        if self.event_log is None:
            return
        rows = ((frame.get('situation') or {}).get('rows') or ())
        if not hasattr(self, '_event_seen_keys'):
            self._event_seen_keys = set()
        own_seat = frame.get('own_seat')
        offsets = {'SELF': 0, 'RIGHT': 1, 'TOP': 2, 'LEFT': 3}

        def role_to_seat(role):
            if isinstance(role, int):
                return role if 1 <= role <= 8 else None
            offset = offsets.get(str(role or '').upper())
            if offset is not None and isinstance(own_seat, int):
                return (own_seat - 1 + offset) % 4 + 1
            return None

        kind_map = {'TURN': 'turn_start', 'PHASE': 'phase', 'PLAY': 'use_card',
                    'CARD': 'use_card', 'SKILL': 'skill', 'JUDGE': 'judge',
                    'DAMAGE': 'damage', 'HEAL': 'heal', 'DISCARD': 'discard',
                    'DEATH': 'death', 'EQUIP': 'equip'}
        hint_map = (('回合结束', 'turn_end'), ('回合开始', 'turn_start'),
                    ('准备阶段', 'phase'), ('判定阶段', 'phase'), ('摸牌阶段', 'draw'),
                    ('出牌阶段', 'phase'), ('弃牌阶段', 'phase'), ('结束阶段', 'phase'),
                    ('使用【', 'use_card'), ('打出【', 'respond'), ('弃置', 'discard'),
                    ('发动技能', 'skill'), ('发动【', 'skill'), ('判定', 'judge'),
                    ('受到', 'damage'), ('回复', 'heal'), ('阵亡', 'death'),
                    ('装备', 'equip'), ('获得', 'gain_hand'))
        for row in rows:
            if not isinstance(row, dict):
                continue
            key = (row.get('match'), row.get('revision'), row.get('sequence'))
            if key in self._event_seen_keys:
                continue
            self._event_seen_keys.add(key)
            text = str(row.get('text') or '')
            kind = kind_map.get(str(row.get('kind') or '').upper())
            if kind is None:
                kind = 'other'
                for hint, mapped in hint_map:
                    if hint in text:
                        kind = mapped
                        break
            if kind == 'turn_start' and '回合结束' in text:
                kind = 'turn_end'
            seat = role_to_seat(row.get('seat'))
            target_seat = role_to_seat(row.get('target'))
            targets = (target_seat,) if target_seat else ()
            card = row.get('card')
            if isinstance(card, str):
                card = {'name': card}
            elif not isinstance(card, dict):
                card = None
            try:
                seq = self.event_log.propose(
                    kind, seat=seat, target_seats=targets, card=card,
                    skill=(row.get('face') if isinstance(row.get('face'), str) else None),
                    evidence={'frame': frame.get('number'),
                              'situation_seq': row.get('sequence'),
                              'evidence_frame': row.get('evidence_frame'),
                              'text': text[:120]},
                    confidence=0.9 if kind in ('turn_start', 'turn_end', 'phase') else 0.8)
                self.event_log.confirm(seq, {'evidence_frame': row.get('evidence_frame')})
            except Exception:
                continue
        if len(self._event_seen_keys) > 4000:
            self._event_seen_keys = set(list(self._event_seen_keys)[-2000:])
        if int(frame.get('number') or 0) % 50 == 0:
            try:
                self.event_log.checkpoint(state)
            except OSError:
                pass
        try:
            frame['engine_ack_seq'] = self.event_log.last_ack()
        except Exception:
            pass

    def _maybe_start_rapid_scan(self, image, interval=1.5):
        """后台线程跑 RapidOCR（全窗口），避免阻塞分析主路径。"""
        try:
            from sgs_core.vision import rapid_text
            if not rapid_text.available():
                return
        except Exception:
            return
        import threading
        now = time.monotonic()
        if now - getattr(self, '_rapid_started_at', 0.0) < interval:
            return
        thread = getattr(self, '_rapid_thread', None)
        if thread is not None and thread.is_alive():
            return
        self._rapid_started_at = now
        img = image.copy()

        def run():
            try:
                rows = rapid_text.read_texts(img)
                self._rapid_result = {'at': time.monotonic(), 'rows': rows}
            except Exception:
                pass

        self._rapid_thread = threading.Thread(target=run, daemon=True)
        self._rapid_thread.start()

    def _rapid_rows(self, max_age=4.0):
        res = getattr(self, '_rapid_result', None)
        if not res:
            return []
        if time.monotonic() - res.get('at', 0.0) > max_age:
            return []
        return list(res.get('rows') or ())

    def _ocr_texts(self, image, gray, regions):
        keys = {}
        # 文本解析类区域保持精确哈希（提示文字/张数变化必须立即反映）；
        # 按钮/身份类区域用粗量化+下采样哈希，动画背景不再每帧让缓存失效。
        exact_regions = {'prompt', 'play_prompt', 'center_prompt', 'center_title',
                         'death_prompt', 'mode_list', 'room_list', 'room_title',
                         'lobby_bar', 'return_room_btn', 'room_start_btn'}
        for name, spec in regions.items():
            x1, y1, x2, y2 = spec['rect']
            patch = gray[y1:y2, x1:x2]
            if name in exact_regions:
                coarse = (patch // 8).tobytes()
            else:
                coarse = (patch[::2, ::2] // 24).tobytes()
            keys[name] = (name, hashlib.sha256(coarse).digest())
        missing = {name: regions[name] for name, key in keys.items() if key not in self.ocr_cache}
        if missing:
            recognized = recognize_regions(image, missing)
            self.ocr_cache.update((keys[name], row['compact_text'])
                                  for name, row in recognized.items())
        texts = {name: self.ocr_cache[key] for name, key in keys.items()}
        while len(self.ocr_cache)>256:
            self.ocr_cache.pop(next(iter(self.ocr_cache)))
        return texts

    def _stable_frame(self,image,frame,monotonic_ns,window_id):
        live=bool(window_id)
        clock=int(monotonic_ns) if monotonic_ns is not None else time.monotonic_ns()
        clock=max(clock,self._stable_clock_ns+1)
        self._stable_clock_ns=clock
        height,width=image.shape[:2]
        return Frame(session_id=self.sync.match_id,
                     frame_id=f'{self.sync.match_id}:{frame["number"]}',
                     source='LIVE' if live else 'TEST',layout_version='wechat_431',
                     image_ref=frame.get('source_sha256') or frame['observed_at'],
                     width=width,height=height,
                     capture_monotonic_ns=clock if live else None,
                     pts_ns=None if live else clock,
                     window_id=window_id if live else None)

    def _apply_inferred_equipment(self, frame):
        """Clue-based equipment for display only: a publicly played mount,
        weapon or armor is in that slot even when the small status badge is
        not template-matched. Screen-confirmed rows always win."""
        inferred = (frame.get('situation') or {}).get('equipment') or {}
        if inferred:
            frame['situation_equipment'] = inferred

    def _observe_binding_audit(self, frame):
        """每帧喂一次绑定/阶段完整性审计（只读摘要，不改变决策）。"""
        situation = frame.get('situation') or {}
        timing = dict(situation.get('timing') or {})
        world = self.world_session.world
        phase_obj = situation.get('phase')
        if not timing.get('current_phase'):
            if isinstance(phase_obj, dict) and phase_obj.get('code'):
                timing['current_phase'] = phase_obj['code']
            elif isinstance(phase_obj, str):
                timing['current_phase'] = phase_obj
        if timing.get('actor_seat') is None and situation.get('actor'):
            timing['actor_seat'] = self.world_session._seat_number_of_world_player(
                self.world_session.seat_map.get(situation['actor']))
        if timing.get('actor_seat') is None and world is not None:
            context_turn = (getattr(self.world_session.snapshot, 'context', None)
                            or {}).get('turn') or {}
            value = context_turn.get('value') if isinstance(context_turn, dict) else None
            if isinstance(value, int):
                timing['actor_seat'] = value
            elif isinstance(value, str):
                timing['actor_seat'] = \
                    self.world_session._seat_number_of_world_player(value)
        if timing.get('round') is None and isinstance(situation.get('round'), int):
            timing['round'] = situation['round']
        # situation 没有时机时，用世界快照上下文兜底；用“行动者切换”切分回合。
        if not timing.get('current_phase') and world is not None:
            context = getattr(self.world_session.snapshot, 'context', None) or {}
            phase_fact = context.get('phase') or {}
            turn_fact = context.get('turn') or {}
            if phase_fact.get('status') == 'CONFIRMED':
                timing['current_phase'] = phase_fact.get('value')
            if isinstance(turn_fact.get('value'), int):
                timing['actor_seat'] = turn_fact.get('value')
        audit_actor = timing.get('actor_seat')
        if audit_actor is None and timing.get('current_turn_player'):
            audit_actor = self.world_session._seat_number_of_world_player(
                timing['current_turn_player'])
        if not hasattr(self, '_audit_turn_id'):
            self._audit_turn_id = 0
            self._audit_last_actor = None
        if audit_actor is not None and audit_actor != self._audit_last_actor:
            self._audit_turn_id += 1
            self._audit_last_actor = audit_actor
        if isinstance(timing.get('round'), int) and audit_actor is not None:
            timing['audit_turn'] = f"{timing['round']}:{audit_actor}"
        else:
            timing['audit_turn'] = getattr(self, '_audit_turn_id', None)
        constraints = getattr(self, 'constraint_report', None) or {}
        reconcile = frame.get('reconcile_issues') or ()
        reconcile_pending = sum(
            1 for issue in reconcile
            if str((issue or {}).get('status')) == 'RECONCILE_PENDING')
        shadow = os.environ.get('SGS_ENGINE', '0') not in ('0', '', None)
        engine_phases = ()
        engine_info = getattr(self.world_session, 'engine_phase_info', None)
        engine_previous = ()
        if engine_info and (audit_actor is None
                            or engine_info.get('actor') == audit_actor):
            engine_phases = tuple(engine_info.get('phases') or ())
            previous = engine_info.get('previous') or {}
            engine_previous = tuple(previous.get('phases') or ())
        frame['engine_phase_info'] = engine_info
        self.binding_audit.observe(
            turn=timing.get('audit_turn'), phase=timing.get('current_phase'),
            actor=audit_actor, engine_phases=engine_phases,
            engine_previous=engine_previous,
            world_bound=world is not None,
            constraints_ok=constraints.get('status') != 'CONFLICT',
            stage=frame.get('stage'),
            target_hints=len(frame.get('target_hints') or ()),
            reconcile_pending=reconcile_pending,
            shadow=shadow,
            reason=(frame.get('world_session') or {}).get('reason') or '')
        frame['binding_audit'] = self.binding_audit.snapshot()

    def _ocr_prompt_async(self, image, gray, regions):
        """提示/按钮区域 OCR 放后台线程：这些区域每帧同步读要 200~500ms。

        返回上一次完成的识别结果（最多滞后 1~2 帧）；首次先同步读一次做引导。
        """
        import threading
        state = getattr(self, '_prompt_ocr_state', None)
        if state is None:
            state = {'thread': None, 'result': {}, 'at': 0.0}
            self._prompt_ocr_state = state
        thread = state.get('thread')
        fresh = time.monotonic() - float(state.get('at') or 0.0)
        if thread is not None and thread.is_alive():
            return dict(state.get('result') or {})
        if state.get('result') and fresh < 0.20:
            return dict(state['result'])
        if not state.get('result'):
            # 引导帧：同步一次，保证第一帧就有提示
            result = self._ocr_texts(image, gray, regions)
            state['result'] = dict(result)
            state['at'] = time.monotonic()
            return result
        img = image.copy()
        gr = gray.copy()
        regs = dict(regions)

        def run():
            try:
                state['result'] = dict(self._ocr_texts(img, gr, regs))
                state['at'] = time.monotonic()
            except Exception:
                pass

        thread = threading.Thread(target=run, daemon=True)
        state['thread'] = thread
        thread.start()
        return dict(state['result'])

    def _ui_text_scan_async(self, image, max_age=2.0):
        """【已停用，勿接线】全窗口 UI 文本扫描（后台线程）。

        停用原因（实机证据）：把全窗 OCR 挪到后台线程后，同一路径 `world_prep`
        从中位 196ms 跳到 1227–1904ms。WinRT OCR 每个调用都走 `asyncio.run`
        （新建/销毁 Proactor 事件循环），多线程并发调用会互相阻塞。
        现主循环已回退为同步调用（见 `analyze()` 里的 ui_full 分支）。
        保留本方法仅供对照/实验，重新启用前必须先在实机上做 CPU 单线程 vs 并发 A/B。
        """
        state = getattr(self, '_ui_text_scan_state', None)
        if state is None:
            state = {'thread': None, 'result': None, 'at': 0.0, 'started_at': 0.0}
            self._ui_text_scan_state = state
        thread = state.get('thread')
        busy = thread is not None and thread.is_alive()
        if not busy:
            snapshot = image.copy()
            state['started_at'] = time.monotonic()

            def run():
                try:
                    full = recognize_regions(
                        snapshot, {'ui_full': {'rect': [0, 0, 431, 788]}})
                    state['result'] = full.get('ui_full') or {}
                    state['at'] = time.monotonic()
                except Exception as error:
                    state['error'] = f'{type(error).__name__}: {error}'

            thread = threading.Thread(target=run, daemon=True)
            state['thread'] = thread
            thread.start()
        result = state.get('result')
        if result is None:
            return None
        age = time.monotonic() - float(state.get('at') or 0.0)
        if age > max_age:
            return None
        # 记录这次结果的产生时间：调用方据此决定“这些坐标还能不能当按钮点”。
        self._ui_text_scan_at_used = float(state.get('at') or 0.0)
        return result

    def _target_scan_loop(self):
        """【已停用，勿接线】常驻线程：只处理“最新一帧”，检测慢了就丢中间帧。

        停用原因同 `_ui_text_scan_async`：并发线程 + 后台 OCR 在实机上让同一条
        `world_prep` 路径从 196ms 退化到 1227–1904ms。指向线检测已回退为主线程
        同步调用（保留“只算 rings”的优化）。
        """
        while True:
            with self._target_lock:
                payload = self._target_pending
                self._target_pending = None
            if payload is None:
                time.sleep(0.004)
                continue
            image, stage = payload
            try:
                # UNKNOWN 只是“这一帧没认出阶段”，不是场景切换：不要因此清掉时序背景，
                # 否则 UNKNOWN↔PLAY 抖动会让背景差分每帧重置、永远检测不出指向线。
                key = None if stage in (None, 'UNKNOWN') else stage
                if key is not None and self._target_last_stage != key:
                    self.target_line_detector.reset()
                    self._target_last_stage = key
                lines = self.target_line_detector.detect(image)
                rings = read_target_rings(image)
                with self._target_result_lock:
                    self._target_result = {'lines': list(lines or ()),
                                           'rings': list(rings or ()),
                                           'at': time.monotonic(), 'stage': stage}
            except Exception as error:
                self._target_error = f'{type(error).__name__}: {error}'

    def _ensure_target_thread(self):
        if getattr(self, '_target_thread', None) is not None and self._target_thread.is_alive():
            return
        self._target_lock = threading.Lock()
        self._target_result_lock = threading.Lock()
        self._target_pending = None
        self._target_result = None
        self._target_last_stage = None
        self._target_error = None
        self._target_thread = threading.Thread(target=self._target_scan_loop, daemon=True)
        self._target_thread.start()

    def _target_signals_async(self, image, stage_key, max_age=0.5):
        """【已停用，勿接线】指向线/头像描边的后台版本（见 `_target_scan_loop` 的说明）。"""
        self._ensure_target_thread()
        with self._target_lock:
            self._target_pending = (image.copy(), stage_key)
        with self._target_result_lock:
            result = self._target_result
        if not isinstance(result, dict):
            return {'lines': [], 'rings': []}
        if result.get('stage') != stage_key:
            return {'lines': [], 'rings': []}
        if time.monotonic() - float(result.get('at') or 0.0) > max_age:
            return {'lines': [], 'rings': []}
        return {'lines': list(result.get('lines') or ()),
                'rings': list(result.get('rings') or ())}

    def _slow_read(self, key, interval, fn, *, now=None):
        """按间隔缓存“变化很慢”的读屏结果。

        默认行为：到点即刷新（多个慢速读屏可能撞在同一帧——实机出现过
        单帧 1.2–1.9s）。打开 ``SGS_SLOW_READ_BUDGET=1`` 后，每帧最多刷新
        一个慢速读屏，其余先用上一次的值（这些事实变化慢，晚几百毫秒无妨），
        从而把一次性的长帧摊平。两种模式都**只会返回真实读到的值**，不会编造。
        """
        if not hasattr(self, '_slow_cache'):
            self._slow_cache = {}
        if now is None:
            now = time.monotonic()
        entry = self._slow_cache.get(key, _SLOW_MISSING)
        if entry is not _SLOW_MISSING:
            stamp, value = entry
            if now - stamp < interval:
                return value
            if (SLOW_READ_BUDGET
                    and getattr(self, '_slow_budget_frame', None) == self.frame_number):
                return value
        # 没有条目、或条目已过期：真的读一次。注意“读到 None”也是一种结果，
        # 会被缓存下来；否则 read_judgment_panel 这类常返回 None 的慢读会每帧重跑。
        value = fn()
        self._slow_cache[key] = (now, value)
        self._slow_budget_frame = self.frame_number
        return value

    def _deck_count_async(self, image):
        """后台线程读牌堆数字：单次 OCR 约 0.2~0.6s，不能阻塞帧循环。"""
        state = getattr(self, '_deck_ocr_state', None)
        if state is None:
            state = {'thread': None, 'result': None, 'started_at': 0.0}
            self._deck_ocr_state = state
        thread = state.get('thread')
        if thread is not None and thread.is_alive():
            return state.get('result')
        if time.monotonic() - float(state.get('started_at') or 0.0) < 1.5:
            return state.get('result')
        state['started_at'] = time.monotonic()
        snapshot = image.copy()

        def run():
            try:
                from sgs_core.vision.header_info import read_deck_count
                state['result'] = read_deck_count(snapshot, cache_seconds=0)
            except Exception:
                state['result'] = state.get('result')

        thread = threading.Thread(target=run, daemon=True)
        state['thread'] = thread
        thread.start()
        return state.get('result')

    def _hand_ocr_async(self, image, cards):
        """手牌牌名 OCR 兜底（后台线程、每帧最多补一张）。

        模板/时序投票失败的单张牌逐个异步识别；结果在后续帧应用，
        避免单张 0.5~2s 的 OCR 把帧率拖到 1fps。
        """
        state = getattr(self, '_hand_ocr_state', None)
        if state is None:
            state = {'thread': None, 'result': {}, 'attempted': {}}
            self._hand_ocr_state = state
        # 应用已完成的结果
        for slot, name in list(state['result'].items()):
            for card in cards:
                key = (int(card.get('left') or 0) // 3,
                       int(card.get('top') or 0) // 6)
                if key != slot:
                    continue
                if card.get('status') != 'RECOGNIZED':
                    card.update({'name': name, 'status': 'RECOGNIZED',
                                 'identity_status': 'NAME_OCR',
                                 'name_source': 'CARD_NAME_OCR'})
                elif card.get('raised'):
                    # 选中/抬起牌的牌面可能被高亮边框干扰，模板会把“杀”读成“雷杀”；
                    # OCR 结果必须仍在该花色+点数的牌库候选里才允许覆盖。
                    try:
                        from sgs_core.common.cards import catalogue
                        prior = catalogue().get((card.get('suit'), card.get('rank')), ())
                    except Exception:
                        prior = ()
                    if (not prior or name in prior) and card.get('name') != name:
                        card.update({'name': name, 'identity_status': 'NAME_OCR_RAISED',
                                     'name_source': 'CARD_NAME_OCR'})
            state['result'].pop(slot, None)
        thread = state.get('thread')
        if thread is not None and thread.is_alive():
            return
        now = time.monotonic()
        target = None
        for card in cards:
            if card.get('status') == 'RECOGNIZED':
                # 抬起的选中牌：模板可能读错牌名，允许 OCR 复核一次
                if not card.get('raised') or card.get('identity_status') == 'NAME_OCR_RAISED':
                    continue
                try:
                    from sgs_core.common.cards import catalogue
                    prior = catalogue().get((card.get('suit'), card.get('rank')), ())
                except Exception:
                    prior = ()
                if len(prior) <= 1:
                    continue
            key = (int(card.get('left') or 0) // 3,
                   int(card.get('top') or 0) // 6)
            last = float(state['attempted'].get(key) or 0.0)
            if now - last < 1.5:
                continue
            state['attempted'][key] = now
            target = (key, dict(card))
            break
        if target is None:
            return
        snapshot = image.copy()

        def run():
            try:
                from sgs_core.common.cards import recognize_card_name_ocr
                name = recognize_card_name_ocr(snapshot, target[1])
            except Exception:
                name = None
            if name:
                state['result'][target[0]] = name

        thread = threading.Thread(target=run, daemon=True)
        state['thread'] = thread
        thread.start()

    def _portrait_name_ocr_async(self, image, roles):
        """对手竖排名牌 OCR 兜底（后台线程，避免拖慢帧循环）。

        只在模板库/常规识别没给出身份的角色上调用；OCR 结果只提供唯一
        匹配的武将名，重复帧/未完成时返回 None。
        """
        state = getattr(self, '_portrait_ocr_state', None)
        if state is None:
            state = {'thread': None, 'result': None, 'started_at': 0.0,
                     'roles': ()}
            self._portrait_ocr_state = state
        if state.get('result'):
            result = state['result']
            state['result'] = None
            return result
        thread = state.get('thread')
        if thread is not None and thread.is_alive():
            return None
        if time.monotonic() - float(state.get('started_at') or 0.0) < 2.0:
            return None
        state['started_at'] = time.monotonic()
        state['roles'] = tuple(roles)
        snapshot = image.copy()

        def run():
            try:
                from sgs_core.vision.portrait_names import read_portrait_name_ocr
                state['result'] = read_portrait_name_ocr(snapshot,
                                                         state['roles'])
            except Exception:
                state['result'] = None

        thread = threading.Thread(target=run, daemon=True)
        state['thread'] = thread
        thread.start()
        return None

    def _harvest_self_template(self, image, name):
        """自己武将经 OCR 确认后，把 SELF 名牌条采集进模板库（失败回滚）。

        只处理“已知名字”的 SELF 竖条；入库后立即用 PortraitReader 回读校验，
        不一致就删除该模板，避免污染模板库造成误识别。
        """
        if not name:
            return None
        harvested = getattr(self, '_harvested_templates', None)
        if harvested is None:
            harvested = set()
            self._harvested_templates = harvested
        if name in harvested:
            return None
        harvested.add(name)
        try:
            from sgs_core.vision.portrait_names import (
                _strips, append_template, extract_self_strip, remove_template)
            if name in _strips():
                return None
            extracted = extract_self_strip(image)
            if not extracted:
                return None
            append_template(name, extracted['strip'])
            check = self.portrait_reader.read(image, ['SELF'])
            found = (check.get('SELF') or {}).get('general_name')
            if found != name:
                remove_template(name)
                return {'name': name, 'saved': False,
                        'reason': f'回读={found!r}'}
            return {'name': name, 'saved': True}
        except Exception as error:
            return {'name': name, 'saved': False,
                    'reason': f'{type(error).__name__}: {error}'}

    def _self_general_ocr_async(self, image):
        """后台线程跑 SELF 名牌 OCR：识别慢时也绝不阻塞帧循环/心跳。"""
        state = getattr(self, '_self_ocr_state', None)
        if state is None:
            state = {'thread': None, 'result': None, 'started_at': 0.0}
            self._self_ocr_state = state
        if state.get('result'):
            return state['result']
        thread = state.get('thread')
        if thread is not None and thread.is_alive():
            return None
        if time.monotonic() - float(state.get('started_at') or 0.0) < 3.0:
            return None
        state['started_at'] = time.monotonic()
        snapshot = image.copy()

        def run():
            try:
                from sgs_core.vision.seat_labels import read_self_general_ocr
                state['result'] = read_self_general_ocr(snapshot, prefer='rapid')
            except Exception:
                state['result'] = None

        thread = threading.Thread(target=run, daemon=True)
        state['thread'] = thread
        thread.start()
        return None

    def _seat_anchor_map(self, frame):
        """角色座位号 → 屏幕头像锚点（用于指向线端点归属）。

        任意 1–4 号位都可作为主位：seat 从 seat_labels 取；缺失时按 own_seat
        与屏幕相对位置换算，不写死固定角色。
        """
        anchors = {}
        offsets = {'SELF': 0, 'RIGHT': 1, 'TOP': 2, 'LEFT': 3}
        labels = frame.get('seat_labels') or {}
        own = frame.get('own_seat') or getattr(
            self.world_session, 'own_seat_number', None)
        for role, row in (frame.get('board') or {}).items():
            if not isinstance(row, dict):
                continue
            target = row.get('target')
            if not target:
                continue
            seat = None
            label = labels.get(role) if isinstance(labels, dict) else None
            if isinstance(label, dict) and label.get('seat'):
                try:
                    seat = int(label['seat'])
                except (TypeError, ValueError):
                    seat = None
            if seat is None and own and role in offsets:
                seat = (int(own) - 1 + offsets[role]) % 4 + 1
            if seat is not None:
                anchors[int(seat)] = tuple(target)
        return anchors

    def _seat_names(self):
        """选将/开局已确认的武将名，按屏幕座位给出，供日志在头像名字
        短暂读不到时兜底。世界会话里是 P1..P4 键，这里换回屏幕座位。"""
        pid_role = {pid: role for role, pid in ROLE_PID.items()}
        names = {}
        for pid, template in (self.world_session.generals or {}).items():
            role = pid_role.get(pid)
            if not role or not template:
                continue
            name = str(template).split('/')[-1].strip()
            if name:
                names[role] = name
        return names

    def _render_log_line(self, row):
        """单行渲染：时间 + [轮次·阶段] + 文本（补丁行加“更正：”前缀）。"""
        text = row.get('text') or ''
        if row.get('correction'):
            # 补丁行沿用被更正行的时间/轮次，文件里显式标“更正”，
            # 避免读者把它当成新的独立事件。
            text = '更正：' + text
        if row.get('kind') == 'TURN':
            text = re.sub(r'^第\d+轮 · ', '', text)
        prefix = []
        if row.get('round'):
            prefix.append(f"第{row['round']}轮")
        phase = PHASE_ZH.get(row.get('phase'))
        if phase:
            prefix.append(phase)
        tag = f"[{'·'.join(prefix)}] " if prefix else ''
        clock = row.get('time') or datetime.now().strftime('%H:%M:%S')
        return f"{clock} {tag}{text}"

    def _write_merged_log(self, rows):
        """把补丁行并入原行并重写“合并版”日志（跨 situation.reset 保留历史）。

        situation 在中途重置时 rows 会从头开始；若每次都只用当前 rows 重写，
        前半局日志会被吞掉（145022 第1-4轮丢失）。这里用持久条目表，只追加。
        """
        try:
            index = {(e['match'], e['seq']): e for e in self._merged_entries}
            for row in rows:
                seq = row.get('sequence') or 0
                if not seq:
                    continue
                match = row.get('match') or 0
                key = (match, seq)
                if row.get('supersedes'):
                    target = (match, row.get('supersedes'))
                    hit = index.get(target)
                    if hit is not None:
                        hit['row'] = dict(row)
                        hit['row']['correction'] = False
                    continue
                if key in self._merged_seen:
                    continue
                self._merged_seen.add(key)
                entry = {'match': match, 'seq': seq, 'row': dict(row)}
                self._merged_entries.append(entry)
                index[key] = entry
            merged = [self._render_log_line(dict(e['row'])) for e in self._merged_entries]
            self.merged_log_path.write_text(
                '\n'.join(merged) + ('\n' if merged else ''), encoding='utf-8')
        except Exception as error:
            try:
                self.merged_log_path.write_text(f"# 合并失败：{error}\n", encoding='utf-8')
            except OSError:
                pass

    def _reset_match_state(self):
        """新对局：清空全部识别/世界/日志状态，避免上一局武将残留导致身份冲突。"""
        self._identity_seat = {}
        self._hand_votes = {}
        self._hand_slot_cache = {}
        self._skill_live_seen = set()
        try:
            self.skill_live_path.write_text('', encoding='utf-8')
        except OSError:
            pass
        self.timeline.reset()
        self.stable.reset()
        self.events.reset()
        self.world_session.reset()
        self.card_flow.reset()
        self.situation.reset()
        self._prev_stable_snapshot = None
        self.constraint_report = None
        self.own_seat = None
        self.own_general = None
        self.self_name_at = 0.0
        self.self_name_tries = 0
        self._self_ocr_state = {'thread': None, 'result': None,
                                'started_at': 0.0}
        self._harvested_templates = set()
        self._portrait_ocr_state = None
        self._deck_ocr_state = {'thread': None, 'result': None,
                                'started_at': 0.0}
        self._hand_ocr_state = {'thread': None, 'result': {},
                                'attempted': {}}
        self._prompt_ocr_state = {'thread': None, 'result': {},
                                  'at': 0.0}

    def _maybe_reset_new_match(self, frame):
        """人机连续多局：画面上≥3个座位武将已确认且与已建世界武将全不相同 → 视为新对局。"""
        try:
            world = getattr(self.world_session, 'world', None)
            if world is None:
                return False
            screen = {}
            for role, row in (frame.get('board') or {}).items():
                template = (row or {}).get('general_id') or (row or {}).get('general_name')
                if template:
                    screen[role] = template
            if len(screen) < 3:
                return False
            world_ids = dict(getattr(self.world_session, 'generals', {}) or {})
            common = [role for role in screen if role in world_ids and world_ids[role]]
            if not common:
                return False
            if any(screen[role].split('/')[-1] == str(world_ids[role]).split('/')[-1]
                   for role in common):
                return False
            self._reset_match_state()
            frame['new_match_reset'] = {'screen': screen, 'previous_world': world_ids}
            return True
        except Exception as error:  # noqa: BLE001
            frame['new_match_reset_error'] = f'{type(error).__name__}: {error}'
            return False

    def _write_live_skills(self, frame):
        """把 CONFIRMED 技能事件写进 技能_live.jsonl（去重；带座位号）。"""
        events = frame.get('skill_events') or []
        if not events:
            return
        rows = []
        own = getattr(self, 'own_seat', None) or getattr(self.world_session, 'own_seat_number', None)
        cycle = ('SELF', 'RIGHT', 'TOP', 'LEFT')
        # 座位兜底：own_seat 未识别时用 situation 已推出的座次环（默认 SELF=1 锚点）
        seat_numbers = {}
        try:
            seat_numbers = dict(getattr(self.situation, 'seat_numbers', {}) or {})
        except Exception:
            seat_numbers = {}
        for ev in events:
            if (ev.get('status') or '').upper() != 'CONFIRMED':
                continue
            key = ev.get('sequence')
            if key is None:
                key = (frame.get('number'), ev.get('event'), ev.get('skill'), ev.get('actor'))
            if key in self._skill_live_seen:
                continue
            self._skill_live_seen.add(key)
            actor = ev.get('actor')
            seat = None
            if actor in cycle and own:
                seat = (int(own) - 1 + cycle.index(actor)) % 4 + 1
            elif actor in seat_numbers:
                try:
                    seat = int(seat_numbers[actor])
                except (TypeError, ValueError):
                    seat = None
            rows.append({'frame': frame.get('number'), 'seat': seat, 'event': ev})
        if not rows:
            return
        try:
            with self.skill_live_path.open('a', encoding='utf-8') as f:
                f.write('\n'.join(json.dumps(r, ensure_ascii=False) for r in rows) + '\n')
        except OSError:
            pass

    def _append_situation_log(self, situation, frame=None):
        """把局面叙述逐条追加到会话目录的日志文件。

        日志只在程序实机运行时由叙述结果产生，不回放、不补写：
        发现叙述序号回退（新对局/重开）就清空文件重新计数，
        其余只追加尚未写过的新行，保证每条只出现一次。
        同时把“行号 → 当前帧可喂引擎的操作输入”写进 子请求_live.jsonl，
        供实时影子引擎在窗口对不上时喂入（不猜、不 AI）。
        """
        rows = (situation or {}).get('rows') or []
        if not rows:
            return
        if (rows[-1].get('sequence') or 0) < self._log_seq:
            self._log_seq = 0
            self._live_line_count = 0
            self._merged_entries = []
            self._merged_seen = set()
            self.log_path.write_text('', encoding='utf-8')
            try:
                self.subrequest_live_path.write_text('', encoding='utf-8')
            except OSError:
                pass
        fresh = [row for row in rows if (row.get('sequence') or 0) > self._log_seq]
        if not fresh:
            return
        lines = []
        for row in fresh:
            self._log_seq = max(self._log_seq, row.get('sequence') or 0)
            lines.append(self._render_log_line(row))
        with self.log_path.open('a', encoding='utf-8') as file:
            file.write('\n'.join(lines) + '\n')
        # 行号 → 子请求输入映射（第 N 行对应第 N 个日志行，与 shadow 的 seq=N*1000 对齐）
        sub = (frame or {}).get('subrequest') or {}
        package = sub.get('input')
        if package:
            entries = []
            for row in fresh:
                self._live_line_count += 1
                entries.append({'line': self._live_line_count,
                                'kind': sub.get('kind'),
                                'input': package,
                                'frame': (frame or {}).get('number'),
                                'tentative': bool(package.get('tentative'))})
            if entries:
                try:
                    with self.subrequest_live_path.open('a', encoding='utf-8') as file:
                        file.write('\n'.join(json.dumps(e, ensure_ascii=False) for e in entries) + '\n')
                except OSError:
                    pass
        else:
            self._live_line_count += len(fresh)
        # 合并版每次按完整 rows 重写：更正行（如目标回填）并入原行，便于直接阅读。
        self._write_merged_log(rows)

    def _stable_observations(self,frame,stable_frame):
        rows=[]
        height,width=stable_frame.height,stable_frame.width
        for role,player in frame.get('board',{}).items():
            pid=SCREEN_PLAYERS.get(role)
            if pid is None:
                continue
            fields={}
            for key in ('hp','max_hp','armor','hand_count','equipment','judge_zone','marks'):
                if player.get(key) is not None:
                    fields[key]=player[key]
            if player.get('general_id'):
                fields['general_id']=player['general_id']
            elif pid=='P3' and self.own_general:
                fields['general_id']=self.own_general
            if player.get('team') is not None:
                fields['team']=player['team']
            elif player.get('relationship') in ('SELF','ALLY'):
                fields['team']=0
            elif player.get('relationship')=='ENEMY':
                fields['team']=1
            if player.get('alive') is False:
                fields['alive']=False
            elif player.get('hp') is not None:
                fields['alive']=True
            if pid=='P3' and (frame.get('flow_hand_complete') or frame.get('hand_complete')):
                source=(frame.get('flow_hand') if frame.get('flow_hand_complete')
                        else frame.get('hand') or ())
                fields['hand']=[{'name':card['name'],'suit':card['suit'],'rank':card['rank']}
                                for card in source if card.get('name')
                                and card.get('suit') and card.get('rank') is not None]
            world=self.world_session.world
            if ('max_hp' not in fields and world is not None
                    and pid in getattr(world,'players',{})):
                try:
                    fields['max_hp']=int(world.players[pid].max_hp)
                except (TypeError, ValueError, AttributeError):
                    pass
            if not fields:
                continue
            rows.append(Observation(session_id=stable_frame.session_id,
                frame_id=stable_frame.frame_id,observation_id=f'{stable_frame.frame_id}:{pid}',
                region=pid,object_type='PLAYER',bbox=(0,0,width,height),
                status='CONFIRMED',method='SCREEN_READER',
                visible_fields={'player_id':pid,'fields':fields}))
        context=frame.get('turn_context') or {}
        timing={name:context.get(key) for name,key in
                (('turn','current_turn_player'),('phase','current_phase'),('window','current_window'))
                if context.get(key) is not None}
        if timing:
            rows.append(Observation(session_id=stable_frame.session_id,
                frame_id=stable_frame.frame_id,observation_id=f'{stable_frame.frame_id}:context',
                region='TABLE',object_type='CONTEXT',bbox=(0,0,width,height),
                status='CONFIRMED',method='SCREEN_READER',visible_fields=timing))
        return rows

    def _world_session_loop(self):
        while True:
            with self._ws_lock:
                payload=self._ws_payload
                self._ws_payload=None
            if payload is None:
                time.sleep(0.004)
                continue
            try:
                report=self.world_session.update(
                    payload['snapshot'],payload['events'],
                    own_seat=payload['own_seat'],flow=self.card_flow,
                    constraints=payload['constraints'],
                    seat_numbers=payload['seat_numbers'],
                    hand_complete=payload.get('hand_complete',True),
                    hand_count=payload.get('hand_count'))
                try:
                    decision=self.world_session.decide(
                        hand_complete=bool(payload.get('hand_complete')))
                except Exception as error:
                    decision={'status':'DECISION_ERROR',
                              'reason':f'{type(error).__name__}: {error}'}
                with self._ws_result_lock:
                    self._ws_report=report
                    self._ws_decision=decision
            except Exception as error:
                with self._ws_result_lock:
                    self._ws_error=f'{type(error).__name__}: {error}'

    def _ensure_world_thread(self):
        if getattr(self,'_ws_thread',None) is not None and self._ws_thread.is_alive():
            return
        self._ws_thread=threading.Thread(target=self._world_session_loop,daemon=True)
        self._ws_thread.start()

    @staticmethod
    def _snapshot_digest(snapshot, events):
        """只对“已确认事实值/状态”做摘要；动画、计时文字变化不触发世界重建。"""
        parts=[]
        slots=getattr(snapshot,'slots',None) or {}
        for seat in sorted(slots):
            slot=slots[seat]
            for name,fact in sorted((getattr(slot,'fields',None) or {}).items()):
                parts.append((seat,name,str(getattr(fact,'status',None)),
                              repr(getattr(fact,'value',None))))
        for event in events or ():
            parts.append(('event',event.rule_event_id,event.event_type))
        try:
            return hash(repr(parts))
        except Exception:
            return None

    def analyze(self,source,*,monotonic_ns=None,window_id=None):
        started=time.perf_counter()
        self._live_async = bool(window_id)
        _timing={}
        _last=[started]
        def mark(name):
            now=time.perf_counter()
            _timing[name]=round((now-_last[0])*1000,1)
            _last[0]=now
        motion_draws=self.take_draw_events()
        if isinstance(source,(str,Path)):
            data=Path(source).read_bytes()
            image=cv2.imdecode(np.frombuffer(data,np.uint8),cv2.IMREAD_COLOR)
        else:
            image=source
        revision=self._profile_revision()
        if self.bank_revision!=revision:
            atlas.cache_clear();rank_atlas.cache_clear();self.bank_revision=revision
            if self.public_reader is not None:
                self.public_reader.reset()
        if image is None or image.shape[:2]!=(788,431):
            return {'ok':False,'plan':{'kind':'WAIT','reason_zh':'窗口尺寸改变或图像无效，停止输入'}}
        gray=cv2.cvtColor(image,cv2.COLOR_BGR2GRAY)
        # 帧率优化：与上一帧几乎相同且上一帧是 WAIT 时，直接复用分析结果。
        # （只复用 WAIT；CLICK 计划必须重新读屏，避免重复点击。）
        fast_frame = None
        prev_fast = getattr(self, '_fast_prev', None)
        if prev_fast is not None and getattr(self, '_fast_reuse', 0) < 6:
            small = cv2.resize(gray, (108, 197), interpolation=cv2.INTER_AREA)
            diff = float(np.mean(np.abs(small.astype(np.int16) - prev_fast['small'])))
            prev_plan = (prev_fast['frame'].get('plan') or {})
            if diff < 2.0 and prev_plan.get('kind') == 'WAIT':
                fast_frame = prev_fast['frame']
        if fast_frame is not None:
            import copy as _copy
            frame = _copy.deepcopy(fast_frame)
            self.frame_number += 1
            frame['number'] = self.frame_number
            frame['observed_at'] = datetime.now(timezone.utc).isoformat()
            frame['source_sha256'] = hashlib.sha256(
                np.ascontiguousarray(gray).tobytes()).hexdigest()
            frame['analysis_ms'] = 8.0
            frame['fast_reuse'] = True
            self._fast_reuse = getattr(self, '_fast_reuse', 0) + 1
            self.last_frame = frame
            observations = (self.output / 'observations.jsonl')
            with observations.open('a', encoding='utf-8') as file:
                file.write(json.dumps(frame, ensure_ascii=False) + '\n')
            return {'ok': True, 'stage': frame.get('stage'),
                    'source': frame.get('source'), 'observed_at': frame.get('observed_at'),
                    'frame': frame, 'plan': frame.get('plan') or {}}
        self._fast_reuse = 0
        self.template_backend.select(self.template_mode)
        match=self.template_backend.match
        frame=recognize(image,PROFILE,match=match);frame['controls']=controls_from_templates(gray,match)
        mark('recognize')
        frame['template_backend']=self.template_backend.report()
        if any(control['id']=='return_room' for control in frame['controls']):
            frame['stage']='MATCH_RESULT';frame['stage_zh']='对局结算'
        # 阶段惯性：对局中偶发 UNKNOWN（动画/过渡帧）沿用上一帧战斗阶段，
        # 避免决策层整段空转（UNKNOWN 会只等待、不执行任何动作）。
        if frame.get('stage') == 'UNKNOWN':
            prev_stage = getattr(self, '_last_combat_stage', None)
            prev_at = getattr(self, '_last_combat_stage_at', 0.0)
            has_evidence = bool(frame.get('hand') or frame.get('controls')
                                or frame.get('prompt') or frame.get('board'))
            if (prev_stage and has_evidence
                    and time.monotonic() - prev_at < 1.5):
                frame['stage'] = prev_stage
                frame['stage_zh'] = (frame.get('stage_zh') or '界面未识别') + '（沿用上一帧）'
                frame['stage_inertia'] = True
        if frame.get('stage') in ('PLAY', 'DISCARD_SELECTION', 'PROMPT_PANEL',
                                  'SELECT_TARGET', 'SELECT_CARD', 'SKILL_PROMPT',
                                  'CARD_PICK'):
            self._last_combat_stage = frame['stage']
            self._last_combat_stage_at = time.monotonic()
        frame['hand']=[];frame['board']={};frame['hand_complete']=False
        frame['own_hand_count_badge']=None
        frame['equipped_previews']=[]
        self.frame_number+=1;frame['number']=self.frame_number
        frame['draw_motion']=(motion_draws
                              if time.monotonic()-self.watch_heartbeat<=3.0
                              else None)
        combat=frame['stage'] in ('MULLIGAN','DISCARD_SELECTION','DEAD_SPECTATING')
        # Only the bottom hand panel can establish a combat observation. A room
        # or result screen never becomes a hand because an image has dark edges.
        if frame['stage'] not in ('HUMAN_ROOM','MATCH_RESULT'):
            frame['board']=read_board(image)
            mark('board')
            visible_seats=sum(row['relationship'] in ('ALLY','ENEMY')
                              for row in frame['board'].values())
            badge=frame['board']['SELF']['hand_count'] if visible_seats>=2 else None
            badge_source='BOARD_BADGE' if badge is not None else None
            if badge is None:
                # 徽标时序投票：近 2s 内至少 2 帧读到同一张数 → 用该数（来源显式）
                try:
                    now_badge=time.monotonic()
                    votes_badge=getattr(self,'_badge_votes',None)
                    if votes_badge is None:
                        votes_badge=self._badge_votes=[]
                    votes_badge[:]=[item for item in votes_badge if now_badge-item[0]<=2.0]
                    if votes_badge:
                        counts={}
                        for _,value in votes_badge:
                            counts[value]=counts.get(value,0)+1
                        voted,tally=max(counts.items(),key=lambda item:item[1])
                        if tally>=2:
                            badge=voted;badge_source='BADGE_VOTED'
                except Exception:
                    pass
            if badge is None:
                try:
                    expected=self.card_flow.hand_view().get('hand_expected')
                except Exception:
                    expected=None
                if isinstance(expected,int) and expected>=0:
                    badge=expected
                    badge_source='CARD_FLOW_EXPECTED'
                    try:
                        from sgs_core.vision.board import read_own_hand_count_hint
                        hinted=read_own_hand_count_hint(image, hint=expected)
                        if isinstance(hinted,int) and hinted==expected:
                            badge_source='BADGE_TEMPLATE_HINT'
                    except Exception:
                        pass
            # 手牌数抖动保护：单帧突变（>2）先不采信，等下一帧复核。
            if isinstance(badge, int):
                raw_badge = badge
                recent_badges = getattr(self, '_recent_badges', None)
                if recent_badges is None:
                    recent_badges = self._recent_badges = []
                now_badge = time.monotonic()
                recent_badges[:] = [item for item in recent_badges
                                    if now_badge - item[0] <= 2.0]
                if recent_badges:
                    last_value = recent_badges[-1][1]
                    if abs(raw_badge - last_value) > 2 and badge_source == 'BOARD_BADGE':
                        frame['hand_badge_suspect'] = True
                        badge = last_value
                        badge_source = 'BADGE_SMOOTHED'
                # 记录的是**原始**读数：若记录平滑后的值，真实变化会被永久压回。
                recent_badges.append((now_badge, raw_badge))
            frame['own_hand_count_badge']=badge
            frame['own_hand_count_badge_source']=badge_source
            if badge_source=='BOARD_BADGE' and isinstance(badge,int):
                try:
                    votes_badge=getattr(self,'_badge_votes',None)
                    if votes_badge is None:
                        votes_badge=self._badge_votes=[]
                    votes_badge.append((time.monotonic(),badge))
                except Exception:
                    pass
            cards=read_hand(image,PROFILE,expected_count=badge)
            # 房间/大厅底部的大按钮有时会被模板匹配成“宽 80+ 的牌”：
            # 手牌实际宽度约 28~60px、行高在 661 以下；不合几何的先丢弃。
            cards=[card for card in cards
                   if 28 <= int(card.get('visible_width') or 0) <= 62
                   and int(card.get('top') or 0) >= 661]
            frame['equipped_previews']=[dict(card,zone='EQUIPPED_PREVIEW') for card in cards
                                       if is_equipped_preview(gray,card)]
            preview_positions={card['left'] for card in frame['equipped_previews']}
            cards=[card for card in cards if card['left'] not in preview_positions]
            # 时序投票：同一牌位最近 2s 内 ≥3 帧一致读到的牌面，用于补当前帧的 UNREAD 槽。
            # 仅用“已确认读法”的重复观测，不做跨牌位猜测。
            now_vote = time.monotonic()
            votes = getattr(self, '_hand_votes', None)
            if votes is None:
                votes = self._hand_votes = {}
            for card in cards:
                key = (int(card.get('left') or 0) // 3, int(card.get('top') or 0) // 6)
                slot = votes.setdefault(key, [])
                slot[:] = [item for item in slot if now_vote - item[0] <= 2.0]
                if card.get('status') == 'RECOGNIZED' and card.get('name'):
                    slot.append((now_vote, (card.get('name'), card.get('suit'), card.get('rank'))))
            for card in cards:
                if card.get('status') == 'RECOGNIZED':
                    continue
                key = (int(card.get('left') or 0) // 3, int(card.get('top') or 0) // 6)
                recent = [face for _, face in votes.get(key) or []]
                if len(recent) < 3:
                    continue
                counts = {}
                for face in recent:
                    counts[face] = counts.get(face, 0) + 1
                face, count = max(counts.items(), key=lambda item: item[1])
                if count >= 3 and count / len(recent) >= 0.8:
                    card.update({'name': face[0], 'suit': face[1], 'rank': face[2],
                                 'status': 'RECOGNIZED',
                                 'identity_status': 'TEMPORAL_VOTE',
                                 'temporal_vote': count})
            # 模板/时序投票都失败的单张手牌：后台 OCR 兜底（每帧最多一张）。
            try:
                self._hand_ocr_async(image, cards)
            except Exception:
                pass
            # 同步 OCR 若在实战中触发模型初始化会卡住 5~10 秒；手牌不完整时
            # 交给安全取消/结束出牌（绝不耗计时器），不在主循环里同步跑 OCR。
            # 手牌槽像素缓存：模板/OCR 某帧抖动失败时，沿用同一槽位未变化牌面的
            # 上次识别结果（响应窗口需要手牌完整，不能被单帧抖动卡住）。
            try:
                for card in cards:
                    key=(int(card.get('left') or 0)//3, int(card.get('top') or 0)//6)
                    digest=self._hand_crop_digest(gray, card)
                    if card.get('status')=='RECOGNIZED' and card.get('name'):
                        self._hand_slot_cache[key]=(digest, card.get('name'),
                                                    card.get('suit'), card.get('rank'))
                        continue
                    cached=self._hand_slot_cache.get(key)
                    if (cached and cached[0] is not None and digest == cached[0]
                            and cached[1] and card.get('status')!='RECOGNIZED'):
                        card.update({'name':cached[1],'suit':cached[2],'rank':cached[3],
                                     'status':'RECOGNIZED','identity_status':'PIXEL_CACHE'})
            except Exception:
                pass
            # 徽标漏读时：整排手牌全部识别且位置等距连续，就把“可见张数”当手牌数
            # （2v2 手牌区所有牌都横向可见；等距可排除漏检/重叠的残片）。
            try:
                if (badge is None and cards
                        and all(card.get('status') == 'RECOGNIZED' and card.get('name')
                                for card in cards)):
                    lefts=sorted(int(card.get('left') or 0) for card in cards)
                    gaps=[lefts[i+1]-lefts[i] for i in range(len(lefts)-1)]
                    contiguous=(len(gaps)==0
                                or (min(gaps)>=25 and max(gaps)-min(gaps)<=8))
                    if contiguous and lefts[0] <= 30:
                        badge=len(cards);badge_source='CARDS_ROW_INFERRED'
                        frame['own_hand_count_badge']=badge
                        frame['own_hand_count_badge_source']=badge_source
            except Exception:
                pass
            # 手牌行几何自洽（从最左开始、间距规则）且连续 3 帧张数稳定时，
            # 以“可见牌数”为准：实机徽标模板会偶发把 4 读成 5、6 读成 5。
            # 全可见布局（pitch>=55）立即采信；重叠布局要求多帧稳定后采信。
            try:
                stable_override=False
                if (isinstance(badge,int) and cards and len(cards)>=2
                        and all(card.get('status')=='RECOGNIZED' and card.get('name')
                                for card in cards)):
                    lefts=sorted(int(card.get('left') or 0) for card in cards)
                    gaps=[lefts[i+1]-lefts[i] for i in range(len(lefts)-1)]
                    regular=(bool(gaps) and lefts[0]<=20
                             and 25<=min(gaps)<=110
                             and max(gaps)-min(gaps)<=8)
                    state=getattr(self,'_hand_row_stable',None)
                    if regular and state and state.get('count')==len(cards):
                        state['frames']+=1
                    else:
                        state={'count':len(cards),'frames':1}
                    self._hand_row_stable=state
                    if not regular:
                        self._hand_row_stable=None
                    if regular and badge!=len(cards):
                        # 用牌流期望张数做第三方裁决：与可见张数一致才敢覆盖徽标；
                        # 期望缺失时只信“全可见”布局；重叠布局没有期望就继续等。
                        expected_cards=None
                        try:
                            expected_cards=self.card_flow.hand_view().get('hand_expected')
                        except Exception:
                            expected_cards=None
                        agree=(isinstance(expected_cards,int)
                               and expected_cards==len(cards))
                        fully_visible=(min(gaps)>=55)
                        if agree:
                            stable_override=True
                        elif isinstance(expected_cards,int) and expected_cards!=len(cards):
                            # 全可见布局的物理证据优先于可能过期的牌流期望
                            stable_override=fully_visible
                        else:
                            stable_override=(fully_visible or state['frames']>=6)
                        if stable_override:
                            old_badge=badge
                            badge=len(cards);badge_source='CARDS_ROW_AUTHORITATIVE'
                            frame['own_hand_count_badge']=badge
                            frame['own_hand_count_badge_source']=badge_source
                            # 同步修正 board 手牌数：世界镜像按 board 数补“未知手牌”，
                            # 徽标读大时会永久多出一张 masked 牌，导致决策永远等手牌。
                            try:
                                frame.setdefault('board', {}).setdefault('SELF', {})[
                                    'hand_count'] = badge
                            except Exception:
                                pass
                            frame['hand_badge_overridden']={'old':old_badge,'new':badge,
                                                            'frames':state['frames'],
                                                            'pitch':int(min(gaps))}
                if not cards:
                    self._hand_row_stable=None
            except Exception:
                pass
            if cards:
                combat=True;frame['hand']=cards
                recognized = sum(1 for card in cards if card.get('status') == 'RECOGNIZED')
                frame['hand_stats'] = {
                    'badge': badge,
                    'cards': len(cards),
                    'recognized': recognized,
                    'unknown': len(cards) - recognized,
                    'complete': bool(frame.get('hand_complete')),
                }
                try:
                    from sgs_core.vision.board import hand_complete_fields
                    frame.update(hand_complete_fields(cards, badge,
                                                      frame.get('prompt_request')))
                except Exception as error:
                    frame['hand_complete']=(badge in (None,len(cards)) and
                                            all(card['status']=='RECOGNIZED' for card in cards))
                    frame['hand_complete_error']=f'{type(error).__name__}: {error}'
                if frame.get('hand_stats') is not None:
                    frame['hand_stats']['complete'] = bool(frame.get('hand_complete'))
                    frame['hand_stats']['badge_mismatch'] = (
                        isinstance(badge, int) and badge != len(cards))
                    frame['hand_stats']['badge_source'] = badge_source
                # 手牌数量对账：卡牌张数在 0.6s/8 帧内稳定且全部识别，
                # 但 badge 与之不符 → 说明 badge 读错了，采用卡牌张数。
                if cards and isinstance(badge, int):
                    model = getattr(self, '_hand_count_reconcile', None)
                    now_r = time.monotonic()
                    if model is not None and model.get('count') == len(cards):
                        model['frames'] = model.get('frames', 0) + 1
                    else:
                        model = {'count': len(cards), 'since': now_r, 'frames': 1}
                    self._hand_count_reconcile = model
                    if (len(cards) > badge and model['frames'] >= 8
                            and now_r - model['since'] >= 0.6
                            and all(c.get('status') == 'RECOGNIZED' for c in cards)):
                        frame['hand_count_reconciled'] = {'badge': badge,
                                                          'cards': len(cards)}
                        badge = len(cards)
                        badge_source = 'CARDS_RECONCILED'
                        frame['own_hand_count_badge'] = badge
                        frame['own_hand_count_badge_source'] = badge_source
                        frame['hand_complete'] = True
                        frame['hand_complete_source'] = 'CARDS_RECONCILED'
                        if frame.get('hand_stats') is not None:
                            frame['hand_stats']['badge'] = badge
                            frame['hand_stats']['badge_mismatch'] = False
                            frame['hand_stats']['complete'] = True
                            frame['hand_stats']['badge_source'] = badge_source
                            frame['hand_stats']['reconciled'] = True
                hsv=cv2.cvtColor(image,cv2.COLOR_BGR2HSV)
                for card in cards:
                    x,y=card['left'],card['top']
                    # Selected cards get a bright cyan 3-4px border. Read only the
                    # top border band, not the card artwork (blue art caused false hits).
                    patch=hsv[y+2:y+8,x+3:x+38]
                    glow=int(np.sum((patch[:,:,0]>=85)&(patch[:,:,0]<=115)&
                                    (patch[:,:,1]>90)&(patch[:,:,2]>165)))
                    gold=hsv[max(0,y-5):y+5,x+4:x+24]
                    gold_border=np.sum((gold[:,:,0]>=12)&(gold[:,:,0]<=37)&
                                       (gold[:,:,1]>90)&(gold[:,:,2]>190),axis=1)
                    card['selected']=bool(card.get('raised') or glow>=18 or
                                          (y<660 and np.any(gold_border>=15)))
                    card['selected_glow_pixels']=glow
                    body = hsv[max(0, y + 10):y + 70, x + 5:x + 40]
                    if body.size:
                        card['_brightness'] = float(np.median(body[:, :, 2]))
                # 可用牌 = 亮度接近最亮的那批；明显被压暗的是当前不可用的牌。
                brightness = [card.get('_brightness') for card in cards
                              if card.get('_brightness') is not None]
                if brightness:
                    top = max(brightness)
                    for card in cards:
                        value = card.pop('_brightness', None)
                        if value is None:
                            card['playable'] = None
                        else:
                            card['playable'] = bool(value >= max(60.0, top * 0.72))
                    frame['hand_playable_count'] = sum(
                        1 for card in cards if card.get('playable') is True)
                    frame['hand_disabled_count'] = sum(
                        1 for card in cards if card.get('playable') is False)
        mark('hand')
        recent_combat = (time.monotonic()
                         - getattr(self, '_last_combat_stage_at', 0.0)) < 2.5
        try:
            _ws_state = getattr(self.world_session, 'status', None)
            # 只有“真正在局内”（世界 READY/PARTIAL/DESYNC 且有手牌或刚打完）才跳过整屏 UI 扫描；
            # 选将/房间/大厅仍是 WAITING_IDENTITY/UNBOUND，必须走完整扫描才能识别“我的武将/确定”。
            in_match_ctx = (recent_combat
                            or (_ws_state in ('READY', 'PARTIAL', 'DESYNC')
                                and bool(frame.get('hand'))))
        except Exception:
            in_match_ctx = recent_combat
        if combat and frame['stage']!='MULLIGAN':
            prompt_like = (
                frame['stage'] in ('UNKNOWN', 'DEAD_SPECTATING', 'PLAY',
                                   'SELECT_TARGET', 'SELECT_CARD',
                                   'PROMPT_PANEL', 'SKILL_PROMPT',
                                   'DISCARD_SELECTION')
                or not frame['controls'])
            if prompt_like and (frame['hand'] or frame['stage'] != 'UNKNOWN'):
                # 战斗中的提示/响应窗口只需要读提示与按钮附近区域；
                # 之前每帧读 20+ 个区域会把帧率压到 ~1fps。
                interface_keys = ('prompt', 'left_button', 'right_button')
                extra_keys = ('center_prompt', 'play_prompt',
                              'play_left_button', 'play_right_button',
                              'play_left_button_dark', 'play_right_button_dark',
                              'death_prompt')
                regions = {key: value for key, value in INTERFACE_REGIONS.items()
                           if key in interface_keys}
                regions.update({key: value for key, value in EXTRA_REGIONS.items()
                                if key in extra_keys})
            elif prompt_like and (recent_combat or in_match_ctx):
                # 刚打完一手牌或者在局内、画面切到 UNKNOWN 的过渡帧：只读提示/按钮小区域，
                # 不再跑整屏大厅/房间 OCR（否则单帧 100~200ms，帧率掉到个位数）。
                interface_keys = ('prompt',)
                extra_keys = ('play_prompt', 'center_prompt',
                              'play_left_button', 'play_right_button',
                              'play_left_button_dark', 'play_right_button_dark',
                              'death_prompt')
                regions = {key: value for key, value in INTERFACE_REGIONS.items()
                           if key in interface_keys}
                regions.update({key: value for key, value in EXTRA_REGIONS.items()
                                if key in extra_keys})
                frame['fast_combat_ocr'] = True
            elif prompt_like:
                regions={key:value for key,value in INTERFACE_REGIONS.items() if key!='own_seat'}
                regions.update(EXTRA_REGIONS)
            else:
                regions={key:value for key,value in INTERFACE_REGIONS.items() if key!='own_seat'}
                regions['play_prompt']=EXTRA_REGIONS['play_prompt']
                # 出牌/结束按钮是灰字，white_text 过滤会读不到；用灰度区域补读
                regions['play_left_button']=EXTRA_REGIONS['play_left_button']
                regions['play_right_button']=EXTRA_REGIONS['play_right_button']
            if ((getattr(self, '_live_async', False)
                 or os.environ.get('SGS_ASYNC_PROMPT') == '1')
                    and frame['stage'] not in ('MULLIGAN',)):
                texts=self._ocr_prompt_async(image,gray,regions)
            else:
                texts=self._ocr_texts(image,gray,regions)
            frame['ocr']=texts;frame['prompt']=texts.get('prompt','')
            # 效果/历史浮层（如火攻展示牌面板）右上角有“收起”：不点掉会挡住出牌按钮，
            # 画面会一直停在 UNKNOWN，看起来像“不操作”。
            try:
                _now_panel = time.monotonic()
                if (frame.get('hand') and _now_panel - getattr(self, '_collapse_ocr_at', 0.0) > 0.4):
                    self._collapse_ocr_at = _now_panel
                    from sgs_core.vision.local_ocr import recognize_regions
                    rows = recognize_regions(image, {'panel_collapse': {'rect': [360, 220, 431, 290]}})
                    text = str((rows.get('panel_collapse') or {}).get('compact_text') or '')
                    if '收起' in text:
                        if not any(c.get('id') == 'collapse_panel' for c in frame['controls']):
                            frame['controls'].append({
                                'id': 'collapse_panel', 'label_zh': '收起',
                                'center': [405, 252], 'source': 'COLLAPSE_OCR'})
                        frame['panel_overlay'] = True
            except Exception:
                pass
            if not frame.get('prompt'):
                # 响应/技能提示常写在“出牌提示”区域，而不是通用 prompt 区域；
                # 不回填就会把“请出1张杀/是否发动X”当成无提示 → 操作窗口丢证据。
                for key in ('play_prompt','center_prompt','prompt'):
                    value=str(texts.get(key) or '').strip()
                    if value:
                        frame['prompt']=value
                        frame['prompt_source']='PLAY_PROMPT_REGION'
                        break
            frame['_ocr_fresh']=True
            mark('combat_ocr')
            # 提示文字读不到时，用 RapidOCR 只读“提示/对话框区域”（同步、小图，耗时可接受），
            # 这样“是否发动X/请打出X/展示一张”等关键提示不会因为本机 OCR 失败而 WAIT。
            if (os.environ.get('SGS_RAPID_PROMPT') == '1'
                    and not frame.get('prompt') and frame['stage'] in (
                    'UNKNOWN', 'PLAY', 'PROMPT_PANEL', 'SKILL_PROMPT', 'SELECT_CARD',
                    'SELECT_TARGET', 'CARD_PICK', 'DISCARD_SELECTION')
                    and time.monotonic() - getattr(self, '_rapid_prompt_at', 0.0) > 0.8):
                self._rapid_prompt_at = time.monotonic()
                try:
                    from sgs_core.vision import rapid_text
                    if rapid_text.available():
                        crop = image[96:566, 36:400]
                        rows = rapid_text.read_texts(crop)
                        joined = ' '.join(str(row.get('text') or '') for row in rows)
                        keys = ('是否', '发动', '使用', '打出', '展示', '选择', '弃置',
                                '获得', '确定', '响应', '无懈', '濒死', '求桃', '火攻')
                        parts = [str(row.get('text') or '') for row in rows
                                 if any(key in str(row.get('text') or '') for key in keys)]
                        if parts:
                            frame['prompt'] = ' '.join(parts)
                            frame['prompt_source'] = 'RAPID_REGION'
                        frame['ui_texts_rapid_region'] = len(rows)
                except Exception as error:
                    frame['rapid_region_error'] = f'{type(error).__name__}: {error}'
            frame['ocr_extra']=texts;frame['ocr_combined']=True
            mark('ocr_ui')
            for key,point in [('left_button',[157,517]),('right_button',[272,517])]:
                text=texts.get(key,'')
                if text in ('出牌','结束','结束出牌','弃牌','确定','取消','不发动') and not any(c['label_zh']==text for c in frame['controls']):
                    frame['controls'].append({'id':key,'label_zh':text,'center':point,'source':'LOCAL_WINDOWS_OCR'})
            compact=frame['prompt'] or frame.get('ui_text_joined') or ''
            if '点击确定弃牌' in compact:
                frame['stage']='DISCARD_SELECTION';frame['discard_mode']='CONFIRM_EXISTING'
            discard=re.search(r'弃牌([0-9]+)张',compact)
            if discard:frame['discard_count']=int(discard.group(1));frame['stage']='DISCARD_SELECTION'
            if 'discard_count' not in frame and '请弃牌' in compact and frame.get('hand_complete'):
                own_hp=frame.get('board',{}).get('SELF',{}).get('hp')
                if isinstance(own_hp,int):
                    frame['discard_count']=max(0,len(frame['hand'])-own_hp)
                    frame['discard_count_source']='HAND_MINUS_SELF_HP'
                    frame['stage']='DISCARD_SELECTION'
            if '无懈' in compact:
                # 敌方锦囊/技能生效前的无懈可击窗口
                frame['requested_response']=['无懈可击']
                frame['response_kind']='NULLIFICATION'
            self._apply_window_evidence(frame)

            # 弃牌/选牌/换牌阶段不是响应窗口：清掉响应类判定（防止误发动龙胆等转化技）。
            if frame['stage'] in ('DISCARD_SELECTION', 'CARD_PICK', 'MULLIGAN'):
                frame.pop('requested_response', None)
                frame.pop('suit_choices', None)
                frame.pop('reveal_request', None)
                frame.pop('fire_attack_discard', None)
                frame.pop('rescue', None)
                frame.pop('response_kind', None)
            # 花色选择窗口（周瑜反间等技能让我们选花色）：识别四个花色按钮位置。
            suit_choices = []
            can_respond = frame['stage'] not in ('DISCARD_SELECTION', 'CARD_PICK', 'MULLIGAN')
            for item in (frame.get('ui_texts') or ()) if can_respond else ():
                if not isinstance(item, dict):
                    continue
                text = str(item.get('text') or '').strip()
                for suit in ('黑桃', '红桃', '梅花', '方块'):
                    if text == suit or (text.startswith(suit) and len(text) <= 4):
                        center = item.get('center')
                        if isinstance(center, (list, tuple)) and len(center) == 2:
                            suit_choices.append({'suit': suit,
                                                 'center': [int(center[0]), int(center[1])]})
                        break
            if suit_choices:
                # 去重（同一花色可能多行）
                seen_suits = set()
                unique = []
                for row in suit_choices:
                    if row['suit'] in seen_suits:
                        continue
                    seen_suits.add(row['suit'])
                    unique.append(row)
                frame['suit_choices'] = unique
            # 火攻：对方展示牌后，我们选一张手牌展示；或我们被要求弃同花色的牌。
            if can_respond and '火攻' in compact:
                if '展示' in compact or '亮出' in compact:
                    frame['reveal_request'] = True
                if '弃置' in compact or '同花色' in compact:
                    frame['fire_attack_discard'] = True
            elif can_respond and '展示' in compact and ('手牌' in compact or '一张牌' in compact):
                frame['reveal_request'] = True
            if any(word in compact for word in ('请出','打出','打H','打州','响应')) or '无懈' in compact:
                requested=[name for name in ('闪','杀','桃','酒','无懈可击') if name in compact]
                if '杀' in requested:requested=['杀','火杀','雷杀']
                if requested:frame['requested_response']=requested
            # 牌/技能结算窗口（别人对所有人/我们结算时）：按牌名映射需要的响应牌。
            window_controls={c.get('label_zh') for c in frame['controls']
                             if isinstance(c,dict)}
            response_window=bool({'取消','使用','不出','确定'} & window_controls)
            if response_window:
                if '南蛮入侵' in compact:
                    frame['requested_response']=['杀','火杀','雷杀']
                elif '万箭齐发' in compact:
                    frame['requested_response']=['闪']
                elif '决斗' in compact:
                    frame['requested_response']=['杀','火杀','雷杀']
                if '无懈' in compact:
                    frame['requested_response']=['无懈可击']
                    frame['response_kind']='NULLIFICATION'
                if any(word in compact for word in ('濒死','求桃','生命危急','救援','需要桃','需要【桃】')):
                    frame['requested_response']=['桃']
                    frame['rescue']=True
        if (frame['stage'] in ('UNKNOWN','DEAD_SPECTATING','SELECT_TARGET',
                               'SELECT_CARD','PROMPT_PANEL','SKILL_PROMPT',
                               'LOBBY')
                or not frame['controls']):
            if frame.get('_ocr_fresh'):
                texts=frame.get('ocr') or {}
            else:
                if not frame.get('hand') and not frame.get('controls'):
                    # 大厅/结算等非战斗帧：只读必要区域，避免动画背景让 OCR 缓存
                    # 全部失效（每帧 3–6 秒延迟会导致点击被判过期）。
                    minimal=('lobby_bar','room_start_btn','return_room_btn','mode_list',
                             'mode_list_bottom','room_title','room_list','death_prompt')
                    regions={key:EXTRA_REGIONS[key] for key in minimal if key in EXTRA_REGIONS}
                    regions['prompt']=INTERFACE_REGIONS['prompt']
                else:
                    # 战斗提示窗口：只读提示/按钮附近；之前读全部 20 个区域
                    # 是 analyze 400~570ms 的最大来源。
                    interface_keys=('prompt','left_button','right_button')
                    extra_keys=('center_prompt','play_prompt','play_left_button',
                                'play_right_button','play_left_button_dark',
                                'play_right_button_dark','death_prompt')
                    regions={key:value for key,value in INTERFACE_REGIONS.items()
                             if key in interface_keys}
                    regions.update({key:value for key,value in EXTRA_REGIONS.items()
                                    if key in extra_keys})
                now_fb=time.monotonic()
                cached_fb=getattr(self,'_fallback_ocr_texts',None)
                if (frame.get('hand') and not frame['controls'] and cached_fb
                        and now_fb-getattr(self,'_fallback_ocr_at',0.0)<0.20):
                    texts=dict(cached_fb)
                else:
                    texts=self._ocr_texts(image,gray,regions)
                    self._fallback_ocr_texts=dict(texts)
                    self._fallback_ocr_at=now_fb
            if not frame.get('prompt'):
                for key in ('play_prompt','center_prompt','prompt'):
                    value=str(texts.get(key) or '').strip()
                    if value:
                        frame['prompt']=value
                        frame['prompt_source']='PLAY_PROMPT_REGION'
                        break
            frame['ocr_extra']=texts;joined=''.join(texts.values())
            # 非战斗帧（例如手牌没读出来/动画帧）也要从提示文字提取“响应窗口”
            # 证据：否则“请出1张杀/决斗/濒死求桃”会被当成无提示。
            self._apply_window_evidence(frame)
            def ensure(cid,label,center):
                if not any(c['id']==cid for c in frame['controls']):
                    frame['controls'].append({'id':cid,'label_zh':label,'center':center,'source':'LOCAL_OCR_FALLBACK'})
            death_text=str(texts.get('death_prompt') or '')
            rescue_text_now=str(joined)
            death_hint=death_text or rescue_text_now
            genuinely_dead=(any(word in death_hint for word in
                                ('您已阵亡','阵亡后退出游戏','阵亡后可退出','按左上角退出按钮'))
                            and not any(word in rescue_text_now
                                        for word in ('生命危急','需要桃','需要【桃】','求桃','濒死')))
            if genuinely_dead:
                frame['stage']='DEAD_SPECTATING';frame['stage_zh']='阵亡观战'
            elif '空空如也' in joined or '返回房间' in joined:
                frame['stage']='MATCH_RESULT';frame['stage_zh']='对局结算'
            mode_text=' '.join(str(texts.get(key) or '') for key in
                               ('mode_list','mode_list_bottom'))
            if any(word in mode_text for word in ('自建赛', '八人军争', '五人身份')):
                frame['stage']='LOBBY_MODE';frame['stage_zh']='好友房模式选择'
                # 只打 2V2：不再生成“五人身份”入口，避免误进 5 人房。
                if '2V2' in mode_text and not any(c.get('id')=='mode_card_2v2' for c in frame['controls']):
                    center=[215,700]
                    try:
                        from sgs_core.vision.rapid_text import read_texts
                        crop=image[600:788,0:431]
                        for row in read_texts(crop):
                            if '2V2' in str(row.get('text') or ''):
                                cx,cy=row.get('center') or (215,100)
                                center=[int(cx),int(cy)+600]
                                break
                    except Exception:
                        pass
                    frame['controls'].append({'id':'mode_card_2v2','label_zh':'好友房2V2',
                                              'center':center,'source':'MODE_CARD'})
                elif not any(c.get('id')=='mode_card_2v2' for c in frame['controls']):
                    # 2V2 卡在列表最底部、标题可能读不到：固定点底部可见卡面，
                    # 进错房间有 room_mode_wrong 守卫，不会填 5 人房。
                    frame['controls'].append({'id':'mode_card_2v2','label_zh':'好友房2V2',
                                              'center':[215,730],
                                              'source':'MODE_CARD_BOTTOM_FALLBACK'})
            lobby_text=str(texts.get('lobby_bar') or '')
            room_hint=('好友房' in lobby_text or '好友房' in joined)
            if (room_hint and '开始游戏' not in joined
                    and frame.get('stage') in ('UNKNOWN', 'HUMAN_ROOM')):
                frame['stage']='LOBBY';frame['stage_zh']='游戏大厅'
                if not any(c.get('id')=='open_friend_room' for c in frame['controls']):
                    frame['controls'].append({'id':'open_friend_room','label_zh':'好友房',
                                              'center':[52,597],'source':'LOBBY_TEXT_SCAN'})
            # 大厅兜底：金色“好友房”字体本机 OCR 读不到，但异步 UI OCR 能读到
            # 排位/斗地主/活动场等大厅标签；此时按大厅处理并给固定“好友房”入口。
            lobby_joined=str(frame.get('ui_text_joined') or '')
            lobby_markers=('排位','斗地主','活动场','演武','身份场')
            ws_status=getattr(self.world_session,'status',None)
            if (frame.get('stage') in ('UNKNOWN', 'LOBBY')
                    and not frame.get('hand') and not frame['controls']
                    and ws_status in (None,'UNBOUND','WAITING_IDENTITY')
                    and '开始游戏' not in lobby_joined
                    and any(word in lobby_joined for word in lobby_markers)):
                frame['stage']='LOBBY';frame['stage_zh']='游戏大厅'
                frame['stage_source']='LOBBY_UI_TEXT'
                frame['controls'].append({'id':'open_friend_room','label_zh':'好友房',
                                          'center':[52,597],'source':'LOBBY_UI_SCAN'})
            start_text=str(texts.get('room_start_btn') or '')
            death_text=str(texts.get('death_prompt') or '')
            death_screen=('您已阵亡' in death_text or '阵亡后退出游戏' in death_text)
            if death_screen:
                frame['stage']='DEAD_SPECTATING';frame['stage_zh']='阵亡观战'
            elif '开始游戏' in start_text or ('开始' in start_text and '游戏' in start_text
                                               and '阵亡' not in start_text):
                frame['stage']='HUMAN_ROOM';frame['stage_zh']='好友房'
                if not any(c.get('id')=='human_start' for c in frame['controls']):
                    frame['controls'].append({'id':'human_start','label_zh':'开始游戏',
                                              'center':[214,711],'source':'LOCAL_OCR_FALLBACK'})
                room_list=str(texts.get('room_list') or '')
                title=str(texts.get('room_title') or '')
                wrong_mode=bool(title) and '2V2' not in title and any(
                    word in title for word in ('身份', '军争', '自建',
                                               '五人', '八人'))
                frame['room_title_text']=title
                frame['room_mode_wrong']=wrong_mode
                if wrong_mode:
                    if not any(c.get('id')=='leave_room' for c in frame['controls']):
                        frame['controls'].append({'id':'leave_room','label_zh':'返回模式选择',
                                                  'center':[20,62],'source':'ROOM_BACK_GUESS'})
                # 只支持 2V2：未读到明确 5 人/八人标题时按 4 人房处理。
                required = 5 if any(word in title for word in
                                    ('五人', '八人', '身份', '军争')) else 4
                # 标题读不到 = 房间模式未知：不允许自动填满/开局（否则可能开进 5 人房）。
                frame['room_mode_unknown'] = not bool(title)
                # 就位人数 = “准备”字样数量 + 房主/自己（OCR 可能把 已/准 读成 己/淮）
                filled=len(re.findall(r'[备俻]', room_list))
                if re.search(r'房主|自己', room_list):
                    filled+=1
                filled=min(filled,required)
                frame['room_slots_filled']=filled
                frame['room_slots_required']=required
                # OCR 偶尔少数一人：缺 2 人以上才继续填，否则直接开。
                if filled<required and not any(c.get('id')=='fill_room' for c in frame['controls']):
                    frame['controls'].append({'id':'fill_room','label_zh':'一键填满',
                                              'center':[50,648],'source':'ROOM_FILL_BUTTON'})

            room_text=str(texts.get('return_room_btn') or '')
            continue_control=next((c for c in frame['controls']
                                   if c.get('id')=='ui_继续' or c.get('label_zh')=='继续'),None)
            if (frame['stage']=='UNKNOWN' and continue_control is not None
                    and not frame.get('hand')):
                frame['stage']='MATCH_RESULT';frame['stage_zh']='对局结算'
                frame['stage_source']='CONTINUE_BUTTON'
            if '回' in room_text and any(ch in room_text for ch in ('房','间','同','厉','历','冋','向','问')):
                frame['stage']='MATCH_RESULT';frame['stage_zh']='对局结算'
                if not any(c.get('id')=='return_room' for c in frame['controls']):
                    frame['controls'].append({'id':'return_room','label_zh':'返回房间',
                                              'center':[215,741],'source':'LOCAL_OCR_FALLBACK'})
            elif ('请选择你的武将' in joined or '请选择下方一名武将' in joined
                  or '请选择你的武将' in str(getattr(self,'_ui_joined_cache',''))
                  or ('我的武将' in str(getattr(self,'_ui_joined_cache',''))
                      and '队友武将' in str(getattr(self,'_ui_joined_cache','')))):
                frame['stage']='SELECT_GENERAL';frame['stage_zh']='请选择武将'
                frame['stage_source']='GENERAL_SELECT_TEXT'
                if not any(c.get('id')=='general_confirm' for c in frame['controls']):
                    frame['controls'].append({'id':'general_confirm','label_zh':'确定',
                                              'center':[215,747],
                                              'source':'GENERAL_CONFIRM_FALLBACK'})
            elif '当前该你在选牌' in joined:
                frame['stage']='CARD_PICK';frame['stage_zh']='请选择明牌'
            elif '五谷丰登' in texts.get('center_title',''):
                frame['stage']='CARD_PICK';frame['stage_zh']='五谷丰登选牌'
            elif '点击确定弃牌' in joined:
                frame['stage']='DISCARD_SELECTION';frame['stage_zh']='弃牌确认'
                frame['discard_mode']='CONFIRM_EXISTING'
            elif ('请选择' in joined and '目' in joined) or '请选择杀的目标' in joined:
                frame['stage']='SELECT_TARGET';frame['stage_zh']='选择目标'
            elif '结束出牌' in joined or '当前应当你出牌了' in joined:
                frame['stage']='PLAY';frame['stage_zh']='出牌阶段'
            elif '火攻' in texts.get('center_title',''):
                frame['stage']='SKILL_PROMPT';frame['stage_zh']='火攻确认'
            elif '是否更换手牌' in joined or '保留手牌' in joined:
                frame['stage']='MULLIGAN';frame['stage_zh']='换牌'
                if not any(c['id']=='keep_hand' for c in frame['controls']):
                    frame['controls'].append({'id':'keep_hand','label_zh':'保留手牌','center':[272,517],'source':'PANEL_BUTTON_FALLBACK'})
                if not any(c['id']=='change_hand' for c in frame['controls']):
                    frame['controls'].append({'id':'change_hand','label_zh':'更换手牌','center':[157,517],'source':'PANEL_BUTTON_FALLBACK'})
            # 技能询问（是否发动/使用）：即使模板判成 PLAY，也按提示窗口处理。
            # 识别层偶尔没建 skill_prompt：从提示文字里提取技能名兜底。
            sp = frame.get('skill_prompt') if isinstance(frame.get('skill_prompt'), dict) else {}
            question = str(frame.get('prompt') or '')
            if any(word in question for word in ('是否发动', '是否使用', '是否弃置', '是否跳过')):
                name = ''
                match = (re.search(r'是否发动【?([\u4e00-\u9fa5]{2,4})', question)
                         or re.search(r'是否使用【?([\u4e00-\u9fa5]{2,4})', question))
                if match:
                    name = match.group(1)
                if name and not sp.get('name'):
                    frame['skill_prompt'] = {'name': name, 'actor': 'SELF',
                                             'status': 'CONFIRMED', 'phase': 'PROMPT',
                                             'text': question,
                                             'source': 'PROMPT_TEXT'}
                frame['stage']='SKILL_PROMPT';frame['stage_zh']='技能询问'
                frame['stage_source']='SKILL_PROMPT_TEXT'
            mark('stage_rules')
            if frame['stage']=='PLAY':
                for key, point in [('play_left_button',[156,522]),('play_right_button',[273,522])]:
                    label=texts.get(key+'_dark') or texts.get(key)
                    if label in ('确定','出牌','结束','结束出牌','取消'):
                        if not any(control['label_zh']==label for control in frame['controls']):
                            ensure(key,label,point)
        # 按钮宽区域兜底：灰字/位置漂移时按 OCR 词框中心落点（不依赖固定坐标）
        mark('ocr')
        needed_stages = ('PLAY', 'PROMPT_PANEL', 'SKILL_PROMPT', 'SELECT_TARGET',
                         'SELECT_CARD', 'DISCARD_SELECTION')
        have_labels = {c.get('label_zh') for c in frame['controls']}
        if frame['stage'] in needed_stages and not ({'确定', '出牌', '结束', '结束出牌'} & have_labels):
            try:
                wide = recognize_regions(image, {'play_buttons_wide': {'rect': [60, 486, 380, 552]}})
                row = wide.get('play_buttons_wide') or {}
                for line in row.get('lines') or ():
                    for word in line.get('words') or ():
                        text = str(word.get('text') or '').strip()
                        if text not in ('确定', '取消', '出牌', '结束', '结束出牌', '弃牌', '不发动'):
                            continue
                        if any(c.get('label_zh') == text for c in frame['controls']):
                            continue
                        cx = int(round(word.get('x', 0) + word.get('width', 0) / 2))
                        cy = int(round(word.get('y', 0) + word.get('height', 0) / 2))
                        frame['controls'].append({'id': 'ocr_wide_' + str(len(frame['controls'])),
                                                  'label_zh': text, 'center': [cx, cy],
                                                  'source': 'LOCAL_OCR_WIDE'})
            except Exception as error:
                frame['controls_wide_error'] = f'{type(error).__name__}: {error}'
        # 技能询问/提示窗口的“确定/取消”如果 OCR 仍读不到，用面板固定位置兜底
        # （与裸衣等已验证的面板按钮位置一致：确定 [154,522]、取消 [274,522]）。
        question_now = str(frame.get('prompt') or '')
        skill_question = any(word in question_now for word in
                             ('是否发动', '是否使用', '是否弃置', '是否跳过'))
        skill_flow = bool(frame.get('skill_prompt') or frame.get('skill_window')
                          or skill_question
                          or frame['stage'] in ('SKILL_PROMPT', 'PROMPT_PANEL'))
        if skill_flow:
            if skill_question and frame['stage'] in ('PLAY', 'UNKNOWN'):
                frame['stage'] = 'SKILL_PROMPT'
                frame['stage_zh'] = '技能询问'
                frame['stage_source'] = 'SKILL_PROMPT_TEXT'
            if not frame.get('skill_prompt') and skill_question:
                match = (re.search(r'是否发动【?([\u4e00-\u9fa5]{2,4})', question_now)
                         or re.search(r'是否使用【?([\u4e00-\u9fa5]{2,4})', question_now)
                         or re.search(r'是否弃置【?([\u4e00-\u9fa5]{2,4})', question_now))
                if match:
                    frame['skill_prompt'] = {'name': match.group(1), 'actor': 'SELF',
                                             'status': 'CONFIRMED', 'phase': 'PROMPT',
                                             'text': question_now,
                                             'source': 'PROMPT_TEXT'}
            labels_now = {c.get('label_zh') for c in frame['controls']
                          if isinstance(c, dict)}
            if '确定' not in labels_now:
                frame['controls'].append({'id': 'panel_confirm', 'label_zh': '确定',
                                          'center': [154, 522],
                                          'source': 'PANEL_BUTTON_FALLBACK'})
            if '取消' not in labels_now:
                frame['controls'].append({'id': 'panel_cancel', 'label_zh': '取消',
                                          'center': [274, 522],
                                          'source': 'PANEL_BUTTON_FALLBACK'})
        # 通用 UI 元件扫描：优先用 RapidOCR（GitHub 开源、中文 UI 文本更全），
        # 读不到时退回本机 Windows OCR。输出文字+位置，供“哪里能点/点了什么”使用。
        promptish = frame['stage'] in ('PLAY', 'UNKNOWN', 'SELECT_TARGET', 'SELECT_CARD',
                                       'PROMPT_PANEL', 'SKILL_PROMPT', 'CARD_PICK',
                                       'DISCARD_SELECTION')
        # 帧率优先：战斗帧（有手牌）里 UI 扫描只做低频兜底；
        # 大厅/房间没有手牌时才需要较快的 UI 扫描来发现入口。
        scan_interval = (2.0 if frame.get('hand') else
                         (0.8 if promptish else 1.5))
        combat_stage = frame['stage'] in (
            'PLAY', 'SELECT_TARGET', 'SELECT_CARD', 'SKILL_PROMPT',
            'PROMPT_PANEL', 'DISCARD_SELECTION', 'CARD_PICK', 'MULLIGAN',
            'DEAD_SPECTATING')
        recent_combat_ui = (time.monotonic()
                            - getattr(self, '_last_combat_stage_at', 0.0)) < 2.5
        if (frame['stage'] not in ('HUMAN_ROOM', 'MATCH_RESULT', 'SELECT_GENERAL')
                and not frame.get('hand') and not recent_combat_ui
                and (now_slow := time.monotonic()) - getattr(self, '_ui_scan_at', 0.0) > scan_interval):
            self._ui_scan_at = now_slow
            try:
                items = []
                source = None
                # 稳定性优先：全窗口 RapidOCR 异步扫描默认关闭（可在环境变量
                # SGS_RAPID_FULL=1 时开启）。提示区域识别仍按需同步执行。
                rapid_rows = []
                if os.environ.get('SGS_RAPID_FULL') == '1':
                    self._maybe_start_rapid_scan(image)
                    rapid_rows = self._rapid_rows()
                if rapid_rows:
                    for row in rapid_rows:
                        text = str(row.get('text') or '').replace(' ', '')
                        if not text:
                            continue
                        items.append({'text': text,
                                      'center': list(row.get('center') or ()),
                                      'bbox': list(row.get('bbox') or ()),
                                      'score': row.get('score'),
                                      'source': 'RAPID_OCR'})
                    source = 'RAPID_OCR'
                if not items:
                    # 同步执行。曾把这段挪到后台线程，实机同一路径从 196ms 跳到
                    # 1227–1904ms（WinRT OCR 每调用一次 asyncio.run，多线程并发时互相阻塞），
                    # 已回退：宁可单线程慢，也不并发。
                    full = recognize_regions(image, {'ui_full': {'rect': [0, 0, 431, 788]}})
                    row = full.get('ui_full') or {}
                    for line in row.get('lines') or ():
                        words = [dict(word) for word in (line.get('words') or ())
                                 if str(word.get('text') or '').strip()]
                        if not words:
                            continue
                        text = ''.join(str(word.get('text') or '').strip()
                                       for word in words).replace(' ', '')
                        if not text:
                            continue
                        xs = [float(w.get('x', 0)) for w in words]
                        ys = [float(w.get('y', 0)) for w in words]
                        xe = [float(w.get('x', 0)) + float(w.get('width', 0)) for w in words]
                        ye = [float(w.get('y', 0)) + float(w.get('height', 0)) for w in words]
                        bbox = [int(min(xs)), int(min(ys)), int(max(xe)), int(max(ye))]
                        items.append({'text': text,
                                      'center': [(bbox[0] + bbox[2]) // 2,
                                                 (bbox[1] + bbox[3]) // 2],
                                      'bbox': bbox,
                                      'source': 'LOCAL_OCR'})
                    source = 'LOCAL_OCR'
                frame['ui_texts'] = items
                frame['ui_text_source'] = source
                # 短文字（≤4 字）= 通用“可点候选”：按钮/选项/花色/技能名等。
                frame['ui_clickables'] = [
                    {'text': item['text'], 'center': list(item['center']),
                     'bbox': list(item['bbox'])}
                    for item in items
                    if 0 < len(item['text']) <= 4 and len(item.get('center') or ()) == 2]
                frame['ui_text_joined'] = ' '.join(
                    str(item.get('text') or '') for item in items)
                label_words = ('确定', '确认', '取消', '不发动', '发动', '使用', '出牌',
                               '结束出牌', '结束', '弃牌', '放弃', '跳过', '继续',
                               '返回', '退出', '开始游戏', '一键填满')
                for item in items:
                    # 只接受“短文字”（按钮/选项）；长句是聊天/叙事，不能当按钮点。
                    if len(item['text']) > 5:
                        continue
                    for label in label_words:
                        if label in item['text'] and not any(
                                c.get('label_zh') == label for c in frame['controls']):
                            frame['controls'].append({'id': 'ui_' + label, 'label_zh': label,
                                                      'center': list(item['center']),
                                                      'bbox': list(item['bbox']),
                                                      'source': 'UI_TEXT_SCAN'})
            except Exception as error:
                frame['ui_scan_error'] = f'{type(error).__name__}: {error}'
        mark('ui_scan')
        self._ui_joined_cache=str(frame.get('ui_text_joined') or '')
        # UI 扫描是低频的：扫描跳过的帧复用上一次的文字结果，否则大厅/房间
        # 判定会在两次扫描之间丢证据（表现出“识别飘/卡 UNKNOWN”）。
        if frame.get('ui_texts'):
            self._ui_texts_cache=frame['ui_texts']
        elif getattr(self,'_ui_texts_cache',None):
            frame['ui_texts']=self._ui_texts_cache
            frame['ui_text_joined']=' '.join(
                str(item.get('text') or '') for item in self._ui_texts_cache)
            frame['ui_text_source']=frame.get('ui_text_source') or 'CACHED'
        # UI 扫描在阶段分类之后才跑：大厅的金色“好友房”本机 OCR 读不到，
        # 但这里能读到排位/斗地主/活动场，于是在这里补一次大厅判定。
        ui_joined=str(frame.get('ui_text_joined') or '')
        # 活动/奖励页优先判为 EVENT_PAGE：活动文案里会出现“斗地主”“前往”等字样，
        # 不能让它被大厅兜底规则误判成 LOBBY 后狂点“好友房”。
        if (frame.get('stage') in ('UNKNOWN', 'LOBBY') and not frame.get('hand')
                and any(word in ui_joined for word in
                        ('七日迎新', '累计消耗', '宝盒', '活动奖励'))):
            frame['stage']='EVENT_PAGE';frame['stage_zh']='活动页面'
            frame['stage_source']='EVENT_PAGE_GUARD_UI'
            frame['controls']=[]
        ws_status_ui=getattr(self.world_session,'status',None)
        if (frame.get('stage') in ('UNKNOWN','LOBBY')
                and not frame.get('hand') and not frame['controls']
                and ws_status_ui in (None,'UNBOUND','WAITING_IDENTITY')
                and '开始游戏' not in ui_joined
                and any(word in ui_joined for word in ('排位','斗地主','活动场','演武','身份场'))):
            frame['stage']='LOBBY';frame['stage_zh']='游戏大厅'
            frame['stage_source']='LOBBY_UI_SCAN_AFTER'
            frame['controls'].append({'id':'open_friend_room','label_zh':'好友房',
                                      'center':[52,597],'source':'LOBBY_UI_SCAN_AFTER'})
        if (frame.get('stage')=='UNKNOWN' and not frame.get('hand')
                and any(word in str(frame.get('ui_text_joined') or '')
                        for word in ('七日迎新','累计消耗','前往','活动奖励'))):
            # 活动/奖励页面：不自动乱点，等用户手动返回大厅/房间。
            frame['stage']='EVENT_PAGE';frame['stage_zh']='活动页面'
            frame['stage_source']='EVENT_PAGE_GUARD'
        if frame.get('stage')=='UNKNOWN' and not frame.get('hand'):
            cont_ui=next((c for c in frame['controls']
                          if c.get('id')=='ui_继续' or c.get('label_zh')=='继续'),None)
            if cont_ui is not None:
                frame['stage']='MATCH_RESULT';frame['stage_zh']='对局结算'
                frame['stage_source']='CONTINUE_UI_SCAN'
        hsv_all=cv2.cvtColor(image,cv2.COLOR_BGR2HSV)
        now=time.monotonic()
        patch=hsv_all[734:761,156:275]
        general_confirm=bool(np.mean(
            (patch[:,:,0]>=12)&(patch[:,:,0]<=37)&(patch[:,:,1]>=45)&(patch[:,:,2]>=105))>0.45)
        if frame['stage']=='SELECT_GENERAL':
            self.general_seen_at=now
        elif (frame['stage']=='UNKNOWN' and not frame['hand'] and not frame['controls']
              and general_confirm and now-self.general_seen_at<4):
            frame['stage']='SELECT_GENERAL';frame['stage_zh']='请选择武将'
            frame['stage_source']='RECENT_GENERAL_SELECTION'
        if frame['stage']=='SELECT_GENERAL':
            frame['selected_general']=general_confirm
            fingerprint=draft_fingerprint(image)
            if self.draft_cache is None or self.draft_cache[0]!=fingerprint:
                self.draft_cache=(fingerprint,read_draft(image))
            frame['draft']=self.draft_cache[1]
        else:
            self.draft_cache=None
        nav_controls = {'open_friend_room', 'open_friend_room_text',
                        'open_friend_room_fixed', 'mode_card_2v2',
                        'mode_card_5p', 'human_start', 'return_room',
                        'fill_room', 'leave_room'}
        clickable_when_ocr = {'play_left_button','play_right_button',
                              'left_button','right_button','panel_confirm',
                              'panel_cancel','general_confirm'}
        for control in frame['controls']:
            if control.get('id') in clickable_when_ocr:
                control['enabled']=True
        for control in frame['controls']:
            if control.get('id') in clickable_when_ocr:
                # OCR 已确认这些按钮文字存在，后续亮度阈值不能把它们改回不可用
                # （灰色“结束出牌”曾被误判成 disabled，导致出牌阶段一直 WAIT）。
                continue
            if control.get('id') in nav_controls:
                # 大厅/房间导航按钮在亮色背景上，不能用战斗控件的亮度阈值判定；
                # OCR 已确认文字存在即视为可点击。
                control['enabled'] = True
                continue
            center = control.get('center')
            if not isinstance(center, (list, tuple)) or len(center) != 2:
                continue
            x, y = int(center[0]), int(center[1])
            patch = hsv_all[max(0, y - 10):y + 10, max(0, x - 34):x + 34]
            if not patch.size:
                continue
            threshold = 145 if control['label_zh'] in ('确定', '出牌') else 138
            control['enabled'] = bool(np.median(patch[:, :, 2]) >= threshold)
        # 目标选中环（青色描边）在目标选择窗口也会出现：所有战斗阶段都检测，
        # 否则“点目标后选不中”的验证永远失败（用牌指不了目标）。
        if frame['stage'] in ('PLAY','SELECT_TARGET','SELECT_CARD','PROMPT_PANEL','SKILL_PROMPT'):
            selectable = []
            for role, (x, y) in {'TOP': (165, 110), 'LEFT': (21, 308),
                                 'RIGHT': (309, 308)}.items():
                edge = hsv_all[y-4:y+5, x+8:x+85]
                cyan = (edge[:,:,0]>=86)&(edge[:,:,0]<=112)&(edge[:,:,1]>100)&(edge[:,:,2]>190)
                if np.any(np.sum(cyan, axis=1) >= 48):
                    frame.setdefault('selected_targets', []).append(role)
                # 可选目标：头像外圈出现明亮描边（白/金）
                ring = hsv_all[max(0, y-55):y+55, max(0, x-10):x+100]
                if ring.size:
                    bright = np.sum((ring[:, :, 2] >= 225) & (ring[:, :, 1] <= 70))
                    if bright >= 40:
                        selectable.append(role)
            if selectable:
                frame['selectable_targets'] = selectable
        # 濒死救援窗口：这是必须抢救的画面，不能当成普通“是否/提示”面板取消。
        rescue_text=(frame.get('ocr_extra',{}).get('play_prompt','')+' '
                     +frame.get('prompt','')+' '
                     +((frame.get('ocr_extra') or {}).get('center_prompt') or '')
                     +((frame.get('ocr_extra') or {}).get('center_title') or ''))
        rescue_prompt=any(word in rescue_text for word in
                          ('濒死','生命危急','求桃','需要桃','需要【桃】','使用桃','使用【桃】','救援'))
        if rescue_prompt and any(c.get('label_zh')=='取消' for c in frame['controls']):
            frame['rescue']=True
        if not frame.get('requested_response') and (
                frame['stage'] in ('UNKNOWN','PLAY','PROMPT_PANEL','SKILL_PROMPT')
                or frame.get('rescue')):
            rescue=re.search(r'生命危急.{0,8}需要[0-9一二三四五六七八九十]+个?桃', rescue_text)
            if rescue and any(c['label_zh']=='取消' for c in frame['controls']):
                frame['requested_response']=['桃']
            if frame.get('rescue'):
                wanted=['桃']
                if '酒' in rescue_text:
                    wanted.append('酒')
                frame['requested_response']=wanted
        if frame['stage']=='DEAD_SPECTATING' or frame['board'].get('SELF',{}).get('alive') is False:
            frame['hand']=[]
            frame['hand_complete']=False
        if frame['hand']:
            turn=0
            for x1,x2 in ((292,430),(150,292)):
                patch=hsv_all[540:640,x1:x2]
                turn=max(turn,int(np.sum((patch[:,:,0]>=35)&(patch[:,:,0]<=80)&
                                         (patch[:,:,1]>140)&(patch[:,:,2]>150))))
            frame['self_turn_glow_pixels']=turn
            frame['self_turn']=turn>=80
            if frame['stage']=='UNKNOWN' and frame['self_turn']:
                frame['stage']='PLAY';frame['stage_zh']='出牌阶段（自身高亮）'
                frame['stage_source']='SELF_TURN_BORDER'
        if frame['stage']=='MULLIGAN' and frame.get('board',{}).get('SELF',{}).get('hp'):
            self.own_max_hp=frame['board']['SELF']['hp']
        frame['own_max_hp']=frame['board'].get('SELF',{}).get('max_hp') or self.own_max_hp
        visible_portraits=sum(row['relationship'] in ('ALLY','ENEMY')
                              for row in frame['board'].values())>=2
        in_match=frame['stage'] not in ('HUMAN_ROOM','SELECT_GENERAL','MATCH_RESULT') and (
            combat or frame['hand'] or visible_portraits)
        self._maybe_reset_new_match(frame)
        stable_snapshot=None
        # 帧率优化：武将名/座次/判定面板这类“变化很慢”的 OCR 读屏做节流，
        # 避免每帧都跑重 OCR（此前单帧 200-600ms，帧率只有 ~4fps）。
        now_slow = time.monotonic()
        if getattr(self, '_slow_cache', None) is None:
            self._slow_cache = {}

        def _slow(key, interval, fn):
            return self._slow_read(key, interval, fn, now=now_slow)

        if in_match:
            identities = _slow('portrait_identity', 2.0,
                               lambda: self.portrait_reader.read(image, frame['board']))
            for role, identity in (identities or {}).items():
                frame['board'][role].update(identity)
            missing_identity=[role for role,row in frame['board'].items()
                              if isinstance(row,dict)
                              and not row.get('general_name')]
            if missing_identity:
                ocr_identities=self._portrait_name_ocr_async(
                    image, missing_identity)
                for role,identity in (ocr_identities or {}).items():
                    row=frame['board'].get(role)
                    if isinstance(row,dict) and not row.get('general_name'):
                        row.update(identity)
                        frame.setdefault('portrait_ocr_evidence',
                                         {})[role]=dict(identity)
            mark('portrait_identity')
            if (self.own_general is None
                    and frame['stage']!='DEAD_SPECTATING'
                    and time.monotonic()-self.self_name_at>3.0):
                # 自己的名牌是竖排，位置会随布局移动；没读到就隔几秒再试，
                # 直到读到为止（只在本局有效，新局会重置）。
                self.self_name_at=time.monotonic()
                self.self_name_tries+=1
                try:
                    found=read_self_name(image)
                except Exception:
                    found=None
                if found:
                    name,template=found
                    self.own_general=template
                    frame['board'].setdefault('SELF',{}).update(
                        general_name=name,general_id=template)
            mark('self_name')
            known={}
            if self.stable.latest is not None:
                for pid,slot in self.stable.latest.slots.items():
                    fact=slot.fields['general']
                    if fact.status=='CONFIRMED' and isinstance(fact.value,str):
                        known[pid]=fact.value.rsplit('/',1)[-1]
            panel=_slow('judgment_panel', 0.4,
                        lambda: read_judgment_panel(image, gray, frame['board'],
                                                    self._ocr_texts, known))
            frame['judgment_panel']=panel
            mark('judgment_panel')
            visible_roles=[role for role in frame['board']
                           if not panel or role not in ('LEFT','RIGHT')]
            for role, fields in self.portrait_status.read(image,visible_roles).items():
                frame['board'][role].update(fields)
            mark('portrait_status')
            # 座位号直读：“N号位”写在每个头像姓名条下方；own_seat 以 SELF 的“一号位”为准。
            try:
                from sgs_core.vision.seat_labels import (read_seat_labels,
                                                           read_self_general,
                                                           read_self_general_ocr)
                seat_rows = _slow('seat_labels', 1.0, lambda: read_seat_labels(image))
                frame['seat_labels'] = seat_rows
                self_general = _slow('self_general', 1.5,
                                     lambda: read_self_general(image))
                if not (self_general or {}).get('general_name'):
                    # 竖排名牌模板匹配失败时用后台 OCR 兜底（只认唯一显示名，
                    # 线程化避免拖慢帧循环导致监督器心跳超时）。
                    ocr_general = self._self_general_ocr_async(image)
                    if (ocr_general or {}).get('general_name'):
                        self_general = ocr_general
                if self_general:
                    frame['self_general'] = self_general
                    if ((self_general.get('source') == 'SELF_NAME_OCR')
                            and self_general.get('general_name')):
                        harvest = self._harvest_self_template(
                            image, self_general['general_name'])
                        if harvest:
                            frame['self_template_harvest'] = harvest
                    if not self.own_general and self_general.get('general_name'):
                        self.own_general = self_general['general_name']
                    self_update = {
                        'general_name': self_general.get('general_name'),
                        'variant_prefix': self_general.get('variant_prefix'),
                        'display_name': self_general.get('display_name'),
                        'general_source': self_general.get('source')
                        or 'SEAT_LABEL_VARIANT'}
                    if self_general.get('general_id'):
                        self_update['general_id'] = self_general['general_id']
                    frame['board'].setdefault('SELF', {}).update(self_update)
                self_seat = (seat_rows.get('SELF') or {}).get('seat')
                if self_seat:
                    self.own_seat = int(self_seat)
            except Exception as error:
                frame['seat_labels_error'] = f'{type(error).__name__}: {error}'
            mark('seat_labels')
            texts=frame.get('ocr_extra') or {}
            frame['conversion_observation']=next((value for key in ('play_prompt','prompt','center_prompt')
                if (value:=read_conversion_prompt(texts.get(key,'') or frame.get('prompt','')))),None)
            context=read_turn_context(image,gray,hsv_all,frame,self._ocr_texts)
            context=self._stabilize_turn(context,frame['stage'],
                                          bool(frame.get('requested_response')))
            frame['turn_context']=context
            if (panel and panel.get('source_kind')=='DELAYED_CARD'
                    and not panel.get('seat_role')):
                # A delayed trick is judged during its owner's own turn.
                actor=(context or {}).get('current_turn_player')
                if actor in frame['board']:
                    panel['seat_role']=actor
            if (panel and panel.get('source_kind')=='DELAYED_CARD'
                    and panel.get('seat_role') and panel.get('title')):
                # The panel proves this delayed trick was in the judge zone.
                # It disappears when the effect resolves, so later readable
                # frames clear it again.
                seat_role=panel['seat_role']
                row=frame['board'].get(seat_role) if isinstance(seat_role,str) else None
                if row is None and isinstance(seat_role,str) and seat_role[:1]=='P' and seat_role[1:].isdigit():
                    seat_no=int(seat_role[1:])
                    for role,label in (frame.get('seat_labels') or {}).items():
                        if (label or {}).get('seat')==seat_no and role in frame['board']:
                            row=frame['board'][role];break
                if row is not None:
                    row['judge_zone']=[{'name':panel['title'],'source':'DELAYED_CARD_PANEL'}]
                else:
                    frame['judge_zone_panel_unmapped']=seat_role
            mark('world_prep')
            player_map=SCREEN_PLAYERS
            observed=self._observed_players(frame, player_map)
            # Clue ledger: resolve each card's destination across frames so a
            # single missed read never deletes a card or resets the hand.
            try:
                flow=self.card_flow.observe(frame,self.stable.latest)
                frame['card_flow']=flow
                frame['flow_hand']=flow.get('hand') or []
                frame['flow_hand_complete']=bool(flow.get('hand_complete'))
                # 事件流（已确认的来源/去向）判定手牌完整且张数与期望一致：
                # 仅当徽标未知时才用它兜底，并显式标记来源，避免假完整。
                if (not frame.get('hand_complete') and frame.get('hand')
                        and frame.get('flow_hand_complete')
                        and isinstance(flow.get('hand_expected'),int)
                        and flow.get('hand_expected')==len(frame['hand'])
                        and all(card.get('status')=='RECOGNIZED' for card in frame['hand'])):
                    frame['hand_complete']=True
                    frame['hand_complete_reason']=None
                    frame['hand_complete_source']='CARD_FLOW_VERIFIED'
            except Exception as error:
                frame['card_flow_error']=str(error)
            mark('card_flow')
            stable_snapshot=None
            try:
                stable_frame=self._stable_frame(image,frame,monotonic_ns,window_id)
                stable_snapshot=self.stable.update(stable_frame,
                    self._stable_observations(frame,stable_frame))
                frame['stable_state']=stable_snapshot.compact()
                frame['stable_ready']=stable_snapshot.ready
                frame['stable_critical_gaps']=list(stable_snapshot.critical_gaps)
                frame['card_constraints']=[dict(row) for row in stable_snapshot.card_constraints]
            except Exception as error:
                frame['stable_state_error']=str(error)
            mark('stable_layer')
            frame['events']=[]
            frame['world_session']={'status':'WAITING_IDENTITY','reason':'尚未进入对局'}
            events=()
            if stable_snapshot is not None:
                try:
                    events=self.events.assemble(stable_snapshot)
                    frame['events']=[to_dict(event) for event in events]
                except Exception as error:
                    frame['events_error']=f'{type(error).__name__}: {error}'
            mark('events')
            # 模型先验的“时机期望”：从已确认事件 + 武技 IR 推出此刻谁能发动什么，
            # 识别只与这个集合做闭集匹配（出现集合外的技能名不动作，只记 unexpected）。
            try:
                from sgs_core.state import timing_expect
                observed_skills = []
                prompt_row = frame.get('skill_prompt') or {}
                if isinstance(prompt_row, dict) and prompt_row.get('name'):
                    observed_skills.append(str(prompt_row['name']))
                for row in frame.get('skill_buttons') or ():
                    if isinstance(row, dict) and row.get('skill'):
                        observed_skills.append(str(row['skill']))
                # 时机知识由 L1（world_session/世界模型）回答，识别层只提供证据。
                expected = self.world_session.expected_activations(
                    events, requested=frame.get('requested_response') or ())
                frame['skill_expect'] = expected[:24]
                frame['skill_evidence'] = timing_expect.match_evidence(
                    expected, observed_skills)
            except Exception as error:
                frame['skill_expect_error'] = f'{type(error).__name__}: {error}'
            # World-model constraints: verify recognition against the formal world
            # and the golden deck before it is allowed to drive input. The layer
            # only degrades/reports; it never writes a value it did not confirm.
            constraint_report=None
            if stable_snapshot is not None and evaluate_constraints is not None:
                try:
                    constraint_report=evaluate_constraints(
                        stable_snapshot,events=events,flow=self.card_flow,
                        world=self.world_session.world,
                        seat_map=self.world_session.seat_map,
                        previous=self._prev_stable_snapshot,
                        own_seat=self.own_seat,
                        turn_order=self.world_session.cycle,
                        ruleset_version=self.ruleset)
                except Exception as error:
                    frame['constraint_error']=f'{type(error).__name__}: {error}'
                    constraint_report={'schema_version':'screen-world-constraints/1.0',
                                       'status':'UNAVAILABLE','reason':frame['constraint_error'],
                                       'verdicts':[],'conflicts':[],
                                       'degradations':[],'blocked_fields':{}}
            mark('constraints')
            self._prev_stable_snapshot=stable_snapshot
            self.constraint_report=constraint_report
            if constraint_report is not None:
                try:
                    frame['constraint_report']=(compact_constraints(constraint_report)
                                                if compact_constraints else constraint_report)
                except Exception:
                    frame['constraint_report']=constraint_report
            if stable_snapshot is not None:
                try:
                    seat_numbers={}
                    for role,label in (frame.get('seat_labels') or {}).items():
                        if isinstance(label,dict) and label.get('seat'):
                            seat_numbers[role]=label['seat']
                    if frame.get('own_seat'):
                        seat_numbers.setdefault('SELF',frame['own_seat'])
                    if False:  # async world disabled: stale report causes DESYNC
                        # 后台线程做全量镜像+决策；只有“已确认事实”变化才提交，
                        # 并限制提交频率，避免后台线程 100% 占 CPU 拖慢识别。
                        self._ensure_world_thread()
                        try:
                            digest=self._snapshot_digest(stable_snapshot,events)
                            digest=(digest,repr(sorted(seat_numbers.items())))
                        except Exception:
                            digest=None
                        now=time.monotonic()
                        submit=(
                            (digest is not None
                             and digest!=getattr(self,'_ws_submitted_digest',None))
                            or (digest is None
                                and now-getattr(self,'_ws_submitted_at',0.0)>0.5))
                        if submit and now-getattr(self,'_ws_submitted_at',0.0)>=0.12:
                            self._ws_submitted_digest=digest
                            self._ws_submitted_at=now
                            with self._ws_lock:
                                self._ws_payload={'snapshot':stable_snapshot,
                                                  'events':events,
                                                  'own_seat':self.own_seat,
                                                  'constraints':constraint_report,
                                                  'seat_numbers':seat_numbers or None,
                                                  'hand_complete':frame.get('hand_complete'),
                                                  'hand_count':frame.get('own_hand_count_badge')}
                        with self._ws_result_lock:
                            report=self._ws_report
                            decision=self._ws_decision
                        frame['world_session']=report if isinstance(report,dict) else {}
                        frame['_ws_decision']=decision
                        mark('world_submit')
                    else:
                        # 同步路径（测试/非 live）：关键事实没变化时复用上一份报告。
                        try:
                            digest=self._snapshot_digest(stable_snapshot,events)
                            digest=(digest,repr(sorted(seat_numbers.items())))
                        except Exception:
                            digest=None
                        now_ws=time.monotonic()
                        last_ws=(getattr(self,'_ws_report',None) or {})
                        ws_interval=(2.0 if last_ws.get('status')=='DESYNC' else 0.25)
                        too_soon=(getattr(self,'_ws_report',None) is not None
                                  and now_ws-getattr(self,'_ws_at',0.0)<ws_interval)
                        if too_soon:
                            frame['world_session']=self._ws_report
                            frame['world_session_reused']=True
                        elif (digest is not None and digest==getattr(self,'_ws_digest',None)
                                and getattr(self,'_ws_report',None) is not None):
                            frame['world_session']=self._ws_report
                            frame['world_session_reused']=True
                        else:
                            # 先 update 成功再提交 digest：否则 update 抛错后
                            # 同摘要的下一帧会复用旧 _ws_report（决策基于过期世界）。
                            report=self.world_session.update(
                                stable_snapshot,events,own_seat=self.own_seat,
                                flow=self.card_flow,constraints=constraint_report,
                                seat_numbers=seat_numbers or None)
                            self._ws_digest=digest
                            self._ws_at=now_ws
                            self._ws_report=report
                            frame['world_session']=report
                        mark('world_update')
                except Exception as error:
                    frame['world_session_error']=str(error)
            synced={}
            for pid in ('P1','P2','P3','P4'):
                value=None
                if stable_snapshot is not None:
                    try:
                        value=stable_player_values(stable_snapshot,pid)
                    except Exception:
                        value=None
                synced[pid]=value or observed.get(pid)
            flow_hand=frame.get('flow_hand')
            flow_complete=bool(frame.get('flow_hand_complete'))
            if flow_hand is not None:
                sync_hand,sync_count=flow_hand,(len(flow_hand) if flow_complete else None)
            else:
                sync_hand=frame['hand']
                sync_count=len(frame['hand']) if frame['hand_complete'] else None
            raw={'observed_at':frame['observed_at'],'source_sha256':frame['source_sha256'],'hand':sync_hand,
                 'hand_count':sync_count,'hand_read_complete':bool(frame.get('hand_complete')),
                 'hand_known':flow_complete,'players':synced,
                 **{field:(context or {}).get(field) for field in ('current_phase','current_turn_player','round',
                       'current_window','visible_event_hint','response_actor','requested_cards')}}
            try:
                frame['state_sync']=self.sync.ingest(raw)
            except Exception as error:
                frame['state_sync_error']=str(error)
        mark('state_sync')
        public_context = frame['stage'] in ('PLAY','CARD_PICK','MULLIGAN',
                                            'SKILL_PROMPT','DISCARD_SELECTION','DEAD_SPECTATING',
                                            'SELECT_TARGET','SELECT_CARD','PROMPT_PANEL')
        visible_table = sum(p['relationship'] in ('ALLY','ENEMY')
                            for role,p in frame['board'].items() if role!='SELF')>=2
        if (self.public_reader is not None
                and (public_context or (frame['stage']=='UNKNOWN' and visible_table))):
            now_pub=time.monotonic()
            if (getattr(self,'_public_cache_at',0.0)
                    and now_pub-getattr(self,'_public_cache_at',0.0)<0.5):
                frame['public_cards']=list(getattr(self,'_public_cache',()) or ())
            else:
                frame['public_cards'] = self.public_reader.read(
                    image, gray, frame['hand']+frame['equipped_previews'], PROFILE)
                self._public_cache=frame['public_cards']
                self._public_cache_at=now_pub
        else:
            frame['public_cards']=[]
        mark('public_cards')
        stage=frame['stage']
        new_room=stage=='HUMAN_ROOM' and self.previous_stage!='HUMAN_ROOM'
        new_draft=stage=='SELECT_GENERAL' and self.previous_stage not in (
            'HUMAN_ROOM','SELECT_GENERAL','UNKNOWN',None)
        if new_room or new_draft:
            self._reset_match_state()
            self.self_name_at=0.0
            self.self_name_tries=0
        if stage=='SELECT_GENERAL':
            draft=frame['draft']
            self.own_seat=draft.get('seat') or self.own_seat
            # 选中的武将卡：金色边框标出；优先取自己那一行的选中项。
            slots=draft.get('selected_slots') or ([draft['selected_slot']]
                                                  if draft.get('selected_slot') else [])
            chosen=next((slot for slot in slots if slot.startswith('SELF_')),None)
            if chosen:
                for candidate in draft.get('candidates') or ():
                    if candidate.get('slot')==chosen and candidate.get('template_id'):
                        self.own_general=candidate['template_id']
                        frame['board'].setdefault('SELF', {}).update(
                            general_name=(candidate.get('name') or
                                          str(self.own_general).split('/')[-1]),
                            general_id=self.own_general)
                        break
        self.previous_stage=stage
        if stage not in ('HUMAN_ROOM','SELECT_GENERAL','MATCH_RESULT'):
            # 技能视图是 P1..P4 键；局面叙述用屏幕座位键。
            skills = self.world_session.skill_view
            if skills:
                skills = skills.remap(ROLE_PID)
            try:
                if public_context:
                    # 高帧率时序检测：背景差分只保留瞬态指向线，抗 UI 直边；
                    # 阶段切换时重置背景，避免把整屏变化当成指向线。
                    # 已回退到主线程同步执行（并发 OCR/线程是实机退化源）；
                    # UNKNOWN 只是“本帧没认出阶段”，不触发 reset。
                    stage_key = frame.get('stage')
                    if stage_key not in (None, 'UNKNOWN'):
                        if self._target_detector_stage != stage_key:
                            self.target_line_detector.reset()
                            self._target_detector_stage = stage_key
                    # 指向线检测 ~60~150ms：放到后台线程，主循环只用最近一次结果
                    # （最多滞后一帧）；阶段切换时检测器状态在锁内重置。
                    st=getattr(self,'_target_async',None)
                    if st is None:
                        st={'thread':None,'lines':[],'rings':[],'at':0.0,'stage':None}
                        self._target_async=st
                    lock=getattr(self,'_target_lock',None)
                    if lock is None:
                        lock=threading.Lock(); self._target_lock=lock
                    thread=st.get('thread')
                    busy=thread is not None and thread.is_alive()
                    if not busy and self._target_detector_stage != stage_key:
                        with lock:
                            self.target_line_detector.reset()
                        self._target_detector_stage=stage_key
                    now_target=time.monotonic()
                    reuse_target=(st.get('at') and now_target-float(st.get('at') or 0.0)<0.20
                                  and st.get('stage')==stage_key)
                    if reuse_target:
                        frame['target_lines']=list(st.get('lines') or ())
                        frame['target_rings']=list(st.get('rings') or ())
                    else:
                        if not busy:
                            img=image.copy()
                            def _target_run(img=img,stage_key=stage_key,st=st,lock=lock):
                                try:
                                    with lock:
                                        lines=self.target_line_detector.detect(img)
                                        rings=read_target_rings(img)
                                    st.update(lines=lines,rings=rings,
                                              at=time.monotonic(),stage=stage_key)
                                except Exception:
                                    pass
                            thread=threading.Thread(target=_target_run,daemon=True)
                            st['thread']=thread
                            thread.start()
                        frame['target_lines']=list(st.get('lines') or ())
                        frame['target_rings']=list(st.get('rings') or ())
                else:
                    frame['target_lines'] = []
                    frame['target_rings'] = []
            except Exception:
                frame['target_lines'] = []
                frame['target_rings'] = []
            # 供 subrequest 等下游复用，避免它们自己再跑一遍检测。
            frame['target_signals'] = {
                'lines': list(frame.get('target_lines') or ()),
                'rings': list(frame.get('target_rings') or ())}
            mark('target_lines')
            # 指向线 → 目标提示事实（只证明“指向某个座位”，不猜使用者/牌名）。
            try:
                from sgs_core.state.observations import target_line_observations
                anchors=self._seat_anchor_map(frame)
                frame['target_hints']=[fact.to_dict() for fact in
                    target_line_observations(frame['target_lines'], anchors)]
            except Exception as error:
                frame['target_hints']=[]
                frame['target_hints_error']=f'{type(error).__name__}: {error}'
            try:
                # 金色小数字用 RapidOCR 读；后台线程 + 1.5s 节流，不阻塞帧循环。
                frame['deck_count']=self._deck_count_async(image)
            except Exception:
                frame['deck_count']=None
            # 操作窗口：引擎当前在等什么输入（选牌/响应/技能支付/目标/按钮）。
            # 纯函数、只读已确认字段；无证据时 kind=NONE，不猜。
            try:
                frame['subrequest']=build_subrequest(frame,image)
            except Exception as error:
                frame['subrequest_error']=f'{type(error).__name__}: {error}'
            mark('subrequest')
            try:
                frame['situation']=self.situation.observe(
                    frame,stable_snapshot,
                    world=self.world_session.world,
                    seat_map=self.world_session.seat_map,
                    turn_order=self.world_session.cycle,
                    own_seat=self.world_session.own_seat_number,
                    flow=frame.get('card_flow'),
                    skills=skills,
                    target_lines=frame.get('target_lines') or (),
                    seat_names=self._seat_names())
                self._apply_inferred_equipment(frame)
            except Exception as error:
                frame['situation_error']=str(error)
            try:
                self._append_situation_log(frame.get('situation'), frame)
                self._write_live_skills(frame)
            except Exception as error:
                frame['situation_log_error']=str(error)
            try:
                frame['card_inventory']=build_card_inventory(self.card_flow,frame)
            except Exception as error:
                frame['card_inventory_error']=str(error)
            mark('situation')
        # 技能按钮：手牌上方技能条的可见技能名 → 点击坐标（供算法动作固定点击）
        try:
            from sgs_core.vision.skill_buttons import read_skill_buttons
            banner = frame.get('skill_banner') or {}
            known = {row.get('name') for row in (banner.get('skills') or ())
                     if isinstance(row, dict) and row.get('name')}
            known.update(getattr(self, '_known_skill_names', set()) or set())
            if known:
                self._known_skill_names = known
            frame['skill_buttons'] = read_skill_buttons(image, known)
            # 转化技识别：把“已知技能名 + 装备技能名（丈八蛇矛等）”暴露给决策层。
            equip_names = []
            equip = (frame.get('board') or {}).get('SELF', {}).get('equipment') or ()
            for item in equip if isinstance(equip, (list, tuple)) else ():
                name = item.get('name') if isinstance(item, dict) else str(item)
                if name:
                    equip_names.append(str(name))
            frame['known_skill_names'] = sorted(set(known) | set(equip_names))
            try:
                from sgs_core.decision.skills import skill_catalog
                frame['skill_catalog'] = skill_catalog(frame)
            except Exception as error:
                frame['skill_catalog_error'] = f'{type(error).__name__}: {error}'
        except Exception as error:
            frame['skill_buttons_error'] = f'{type(error).__name__}: {error}'
        mark('skill_buttons')
        # 转化技关系（龙胆：杀当闪…）：以 SELF 武将模板为权威，技能横幅辅助过滤
        try:
            from sgs_core.vision.board import conversion_fields
            banner_skills = frame.get('skill_banner_skills') or frame.get('conversion_skills') or ()
            fields = conversion_fields(frame.get('board') or {}, banner_skills)
            if fields:
                frame.update(fields)
        except Exception as error:
            frame['conversion_map_error']=f'{type(error).__name__}: {error}'
        frame['own_seat']=self.own_seat
        frame['own_general']=self.own_general
        # 身份块：座位号 → 武将名（来源/置信度）。对局内只增不减，供算法层与模拟器开局使用。
        try:
            seat_map = getattr(self.world_session, 'seat_map', {}) or {}
            label_rows = frame.get('seat_labels') or {}
            own_seat = getattr(self.world_session, 'own_seat_number', None) or self.own_seat
            if not hasattr(self, '_identity_seat'):
                self._identity_seat = {}
            for role, row in (frame.get('board') or {}).items():
                name = (row or {}).get('general_name')
                if not name:
                    continue
                label_seat = (label_rows.get(role) or {}).get('seat')
                seat = int(label_seat) if label_seat else seat_map.get(role)
                if seat is None and role == 'SELF' and own_seat:
                    seat = own_seat
                if seat is None:
                    continue
                self._identity_seat[int(seat)] = {
                    'name': name,
                    'display_name': (row or {}).get('display_name') or name,
                    'variant_prefix': (row or {}).get('variant_prefix'),
                    'source': (row or {}).get('general_source') or 'SEAT_LABEL',
                    'confidence': (row or {}).get('general_confidence'),
                }
            frame['identity'] = {str(k): v for k, v in sorted(self._identity_seat.items())}
            frame['identity_roles'] = {
                role: {'name': (row or {}).get('general_name'),
                       'display_name': (row or {}).get('display_name') or (row or {}).get('general_name'),
                       'variant_prefix': (row or {}).get('variant_prefix'),
                       'source': (row or {}).get('general_source') or 'SEAT_LABEL',
                       'confidence': (row or {}).get('general_confidence')}
                for role, row in (frame.get('board') or {}).items()
                if (row or {}).get('general_name')}
        except Exception as error:
            frame['identity_error'] = f'{type(error).__name__}: {error}'
        plan_source='NONE'
        in_match=stage not in ('HUMAN_ROOM','SELECT_GENERAL','MATCH_RESULT')
        if self.timing_only:
            frame['plan']={'kind':'WAIT','reason_zh':'时机观察模式，仅显示已确认时机'}
            self.pilot.last_candidates=[]
            plan_source='TIMING_ONLY'
        elif in_match and self.input_driven and 'world_session' in frame:
            # 简化：删除旧的“回放世界”决策分支（长期 UNBOUND），
            # 战斗内只保留一条决策源=正式世界镜像（+窗口缺失时的探测世界）。
            result=self._world_session_decide(frame)
            if isinstance(result,dict) and frame.get('window_evidence'):
                evidence=frame.get('window_evidence') or {}
                kind=str(evidence.get('kind') or '')
                current_kind=str((result.get('window') or {}).get('kind') or '')
                needs_probe=(result.get('status')=='WAITING_WINDOW'
                             or (kind in ('RESPONSE','SKILL','DYING')
                                 and (result.get('status')!='WORLD_ACTION'
                                      or current_kind in ('', 'PLAY_PHASE',
                                                          'DISCARD_PHASE',
                                                          'DECISION'))))
                if needs_probe:
                    probe=self._world_session_probe_decision(frame)
                    if isinstance(probe,dict) and probe.get('status')=='WORLD_ACTION':
                        result=probe
            skill_plan=None
            if result is not None and str(result.get('status') or '') in (
                    'WAITING_TURN','WAITING_PHASE','WAITING_WINDOW','WAITING_SEAT',
                    'NO_ACTION','UNCONFIRMED_FIELDS','HAND_INCOMPLETE'):
                # 世界只认“自己回合的出牌/弃牌”，但技能时机可能在别人回合：
                # 用模型先验 + 闭集证据放行「是否发动【X】」的确认点击。
                skill_plan=self._skill_window_plan(frame)
            if skill_plan is not None:
                frame['world_model']=result
                frame['plan']=skill_plan
                frame['skill_window']=skill_plan.get('skill_timing')
                plan_source='SKILL_TIMING_UI'
                self.pilot.last_candidates=[]
            elif result is None:
                frame['plan']=self.pilot.plan(frame)
                plan_source='UI_PILOT'
            else:
                frame['world_model']=result
                mapped=None
                if result.get('status')=='WORLD_ACTION':
                    mapped=self._plan_from_world_action(frame,result)
                if mapped is not None:
                    frame['plan']=mapped
                    plan_source='WORLD_ACTION_UI'
                    self.pilot.last_candidates=[]
                else:
                    _ws_state=str((frame.get('world_session') or {}).get('status') or '')
                    _combat_stage=stage in ('PLAY','SELECT_TARGET','SELECT_CARD',
                                            'DISCARD_SELECTION','PROMPT_PANEL',
                                            'SKILL_PROMPT','CARD_PICK')
                    # 战斗内优先模型；只有世界还没建好/失步时，才允许 UI 兜底把
                    # 当前这一步走完（避免整局卡死）。世界 READY 时绝不由 UI 代打。
                    _allow_ui=((not _combat_stage)
                               or _ws_state not in ('READY','PARTIAL'))
                    if (_allow_ui
                            and self._ui_fallback_allowed(
                                result,stable_snapshot,_ws_state)):
                        frame['plan']=self._ui_fallback_plan(frame,result)
                        plan_source='UI_FALLBACK'
                    else:
                        frame['plan']={'kind':'WAIT',
                                       'reason_zh':result.get('reason') or '世界模型等待同步'}
                        if result.get('status')=='WORLD_ACTION':
                            frame['plan']['reason_zh']='世界已给出合法动作，等待界面动作映射'
                        self.pilot.last_candidates=[]
        else:
            frame['plan']=self.pilot.plan(frame)
            plan_source='UI_PILOT'
        frame['plan_source']=plan_source
        mark('decision')
        gaps=stable_snapshot.critical_gaps if stable_snapshot is not None else ()
        # 身份类的缺口（某座位 general 未确认）不阻止基础出牌点击；会改变
        # “能不能点/点哪里”的手牌/装备/阶段/回合缺口才阻断。
        # 只让“影响本方操作”的缺口阻断：自己的手牌/装备，或阶段/回合。
        # 其他座位的 hand_count/equipment 缺口属于对手信息，不该卡住自己出牌。
        motion_gaps=[gap for gap in gaps if any(
            key in gap for key in ('hand','equipment','judge','stage','phase','turn'))
            and ('SELF' in gap or any(key in gap for key in ('stage','phase','turn')))]
        combat_stages = ('PLAY','SELECT_TARGET','SELECT_CARD','DISCARD_SELECTION',
                         'PROMPT_PANEL','SKILL_PROMPT')
        if (motion_gaps and frame.get('stage') in combat_stages
                and (frame.get('plan') or {}).get('kind')=='CLICK'):
            frame['plan']={'kind':'WAIT','reason_zh':'等待稳定识别：'+'、'.join(
                gap.replace('.',' ') for gap in motion_gaps[:4]),'blocked_by':motion_gaps}
        constraints=getattr(self,'constraint_report',None)
        combat_now = frame.get('stage') in ('PLAY','SELECT_TARGET','SELECT_CARD',
                                            'DISCARD_SELECTION','PROMPT_PANEL',
                                            'SKILL_PROMPT')
        if (combat_now and (frame.get('plan') or {}).get('kind')=='CLICK'
                and constraints is not None):
            blocked=constraints.get('blocked_fields') or {}
            # 牌面身份（face:）冲突只让该牌退化为 UNKNOWN，不阻断整个回合的出牌；
            # 手牌/装备/回合/阶段类冲突才阻断。
            hard=[key for key in blocked if not str(key).startswith('face:')]
            if constraints.get('status')=='CONFLICT' and hard:
                frame['plan']={'kind':'WAIT',
                               'reason_zh':'世界模型约束冲突，已阻断点击',
                               'blocked_by':sorted(hard)[:8],
                               'constraint_status':constraints.get('status')}
            elif constraints.get('status')=='CONFLICT':
                frame['constraint_face_conflicts']=sorted(blocked)[:8]
        try:
            self._safety_window_action(frame)
        except Exception:
            pass
        history=self.pilot.history
        frame['match_timeline']=self.timeline.observe(frame,time.monotonic(),history[self.history_cursor:])
        self.history_cursor=len(history)
        frame['plan_candidates']=list(getattr(self.pilot,'last_candidates',[]))
        frame['algorithm']=('GameWorld.legal_actions → RealtimeSearch' if 'world_model' in frame
                            else 'UiPilot: 决策引擎.play_policy 权重 + 世界模型.card_models 牌规则')
        frame['analysis_ms']=round((time.perf_counter()-started)*1000,3)
        # 手牌“选中态”像素证据：卡牌区域与上一帧的差异（选中高亮不一定被识别成 selected）。
        try:
            prev_visual = getattr(self, '_hand_visual_prev', {})
            current_visual = {}
            for index, card in enumerate(frame.get('hand') or ()):
                bbox = card.get('bbox') if isinstance(card, dict) else None
                if not isinstance(bbox, (list, tuple)) or len(bbox) != 4:
                    continue
                x0, y0, x1, y1 = (int(v) for v in bbox)
                patch = gray[max(0, y0):max(0, y1), max(0, x0):max(0, x1)]
                if getattr(patch, 'size', 0) == 0:
                    continue
                patch_small = cv2.resize(patch, (16, 22)).astype(np.int16)
                key = (index, str(card.get('name')))
                old_patch = prev_visual.get(key)
                if old_patch is not None and old_patch.shape == patch_small.shape:
                    card['visual_delta'] = round(
                        float(np.abs(patch_small - old_patch).mean()), 2)
                current_visual[key] = patch_small
            self._hand_visual_prev = current_visual
        except Exception:
            pass
        mark('hand_visual')
        try:
            self._update_canonical(frame)
        except Exception as error:
            frame['canonical_error'] = f'{type(error).__name__}: {error}'
        mark('canonical')
        try:
            world = self.world_session.world
            if world is not None:
                zones = {}
                for zone_name, key in (('DRAW_PILE', ('DRAW_PILE', None, None)),
                                       ('DISCARD_PILE', ('DISCARD_PILE', None, None))):
                    pool = getattr(world, 'zones', {}).get(key)
                    if pool is not None:
                        zones[zone_name] = len(pool)
                frame['world_zone_counts'] = zones
        except Exception as error:
            frame['world_zone_counts_error'] = f'{type(error).__name__}: {error}'
        mark('zone_counts')
        try:
            frame['observations'] = self.world_session.observe_frame(frame)
        except Exception as error:
            frame['observations_error'] = f'{type(error).__name__}: {error}'
        mark('observations')
        try:
            # 绑定审计每帧都对完整世界做逐回合比对（约 50~150ms），
            # 只用于验收诊断：live 时降到 0.35s 一次，其余帧复用上次快照。
            now_audit=time.monotonic()
            if (getattr(self,'_live_async',False)
                    and now_audit-getattr(self,'_binding_audit_at',0.0)<2.0
                    and getattr(self,'_binding_audit_snapshot',None) is not None):
                frame['binding_audit']=self._binding_audit_snapshot
            else:
                self._binding_audit_at=now_audit
                self._observe_binding_audit(frame)
                self._binding_audit_snapshot=frame.get('binding_audit')
            mark('binding_audit')
        except Exception as error:
            frame['binding_audit_error'] = f'{type(error).__name__}: {error}'
        frame['confirmed_material_uses']=self.pilot.confirmed_uses
        frame['click_executed']=False;frame['model_api_calls']=0
        self.last_frame=frame
        try:
            self._fast_prev = {
                'frame': frame,
                'small': cv2.resize(gray, (108, 197), interpolation=cv2.INTER_AREA)}
        except Exception:
            self._fast_prev = None
        observations=(self.output/'observations.jsonl')
        try:
            if observations.exists() and observations.stat().st_size>256*1024*1024:
                # 单文件超过 256MB 就轮转，避免一次长会话写出 2GB+ 的大文件。
                index=1
                while (self.output/f'observations.{index}.jsonl').exists():
                    index+=1
                observations.replace(self.output/f'observations.{index}.jsonl')
        except OSError:
            pass
        mark('decide')
        frame['analysis_timing']=_timing
        with observations.open('a',encoding='utf-8') as file:
            file.write(json.dumps(frame,ensure_ascii=False)+'\n')
        (self.output/'latest.json').write_text(json.dumps(frame,ensure_ascii=False,separators=(',',':')),encoding='utf-8')
        return {'ok':True,'stage':frame['stage'],'source':frame.get('source'),'observed_at':frame['observed_at'],
                'hand':[c.get('name') for c in frame['hand']], 'controls':frame['controls'],
                'analysis_ms':frame['analysis_ms'],'confirmed_material_uses':self.pilot.confirmed_uses,
                'plan':frame['plan'],'prompt':frame.get('prompt','')}

    # ---- decision routing helpers ---------------------------------------
    @staticmethod
    def _observed_players(frame, player_map=None):
        """Build all four seats even when the board temporarily misses one.

        A dead player, an animation frame or an occluded board must not turn
        into KeyError 'P2' and kill the capture loop.
        """
        player_map=player_map or SCREEN_PLAYERS
        observed={pid:{'hp':None,'max_hp':None,'team':None,'alive':None,
                       'general_id':None,'general_name':None,'equipment':None,
                       'judge_zone':None,'armor':None,'marks':None,'hand_count':None}
                  for pid in ('P1','P2','P3','P4')}
        for role,p in (frame.get('board') or {}).items():
            pid=player_map.get(role)
            if pid is None or not isinstance(p,dict):
                continue
            observed[pid].update(
                hp=p.get('hp'),
                max_hp=p.get('max_hp') if role!='SELF' else frame.get('own_max_hp'),
                team=(0 if p.get('relationship') in ('SELF','ALLY')
                      else 1 if p.get('relationship')=='ENEMY' else None),
                alive=p.get('alive'),general_id=p.get('general_id'),
                general_name=p.get('general_name'),
                equipment=p.get('equipment'),judge_zone=p.get('judge_zone'),
                armor=p.get('armor'),marks=p.get('marks'),
                hand_count=p.get('hand_count'))
        return observed

    @staticmethod
    def _hand_crop_digest(gray, card):
        """手牌槽像素摘要：同一槽位牌面没变化时复用上次识别结果。"""
        import hashlib
        try:
            left=int(card.get('left') or 0); top=int(card.get('top') or 0)
            width=int(card.get('visible_width') or 46)
            crop=gray[top:top+100, left:left+width]
            if crop.size==0:
                return None
            return hashlib.sha1(np.ascontiguousarray(crop//4).tobytes()).digest()
        except Exception:
            return None

    def _apply_window_evidence(self, frame):
        """统一窗口证据提取：提示文字 → 响应/技能窗口证据（识别只给证据）。

        战斗分支与非战斗分支共用这一处，避免两套逻辑各写一半、互相漏判。
        """
        text=str(frame.get('prompt') or '').strip()
        if not text:
            return
        req=[name for name in ('闪','杀','桃','酒','无懈可击') if name in text]
        if '南蛮入侵' in text:
            req=['杀','火杀','雷杀']
        elif '万箭齐发' in text:
            req=['闪']
        elif '决斗' in text:
            req=['杀','火杀','雷杀']
        if '无懈' in text:
            req=['无懈可击']
        rescue=any(word in text for word in
                   ('濒死','求桃','生命危急','救援','需要桃','需要【桃】'))
        if rescue:
            req=['桃']
            frame['rescue']=True
        strong=any(word in text for word in
                   ('请出','打出','使用','响应','是否发动','是否使用',
                    '无懈','濒死','求桃','需要桃','需要【桃】','决斗'))
        if req and strong:
            frame['requested_response']=req
            if '无懈' in text:
                frame['response_kind']='NULLIFICATION'
            if frame.get('stage') in ('UNKNOWN','PLAY'):
                frame['stage']='PROMPT_PANEL'
                frame['stage_zh']='响应窗口'
                frame['stage_source']='PROMPT_TEXT_RESPONSE'
            frame['window_evidence']={
                'kind':'RESPONSE','label_zh':'响应窗口',
                'prompt':text[:80],'expected':list(req)}
            return
        if any(word in text for word in ('是否发动','是否使用','是否弃置','是否跳过')):
            frame['window_evidence']={
                'kind':'SKILL','label_zh':'技能询问窗口',
                'prompt':text[:80],'expected':[]}

    def _world_session_probe_decision(self, frame):
        """屏幕有响应/技能窗口证据、但镜像缺少待处理窗口时：
        用最近一条已确认的公开用牌做**探测世界**重放，让引擎给出窗口动作。
        探测世界与正式镜像隔离，不会污染对局状态（避免 DESYNC）。
        """
        session=getattr(self,'world_session',None)
        if session is None or getattr(session,'world',None) is None:
            return None
        evidence=frame.get('window_evidence') or {}
        if not isinstance(evidence,dict):
            return None
        try:
            ledger=session.observations
            facts=[fact for fact in getattr(ledger,'facts',()) or ()
                   if getattr(fact,'kind',None)=='use_card'
                   and getattr(fact,'actor_seat',None) is not None
                   and isinstance(getattr(fact,'card',None),dict)
                   and (fact.card or {}).get('name')]
            if not facts:
                # 公共日志还没追上时：从提示文字里解析触发牌名（“万箭齐发对你
                # 生效是否无懈/决斗对华雄生效”等），用一个存活对手做探测重放。
                prompt=str(evidence.get('prompt') or '')
                known=['万箭齐发','南蛮入侵','桃园结义','五谷丰登','决斗','火攻',
                       '过河拆桥','顺手牵羊','借刀杀人','无中生有','杀','火杀','雷杀',
                       '乐不思蜀','兵粮寸断','闪电']
                card=next((name for name in known if name in prompt),None)
                if not card:
                    return None
                own=session._own_world_player()
                try:
                    enemies=[pid for pid,player in session.world.players.items()
                             if pid!=own and getattr(player,'alive',False)]
                except Exception:
                    enemies=[]
                if not enemies:
                    return None
                actor=enemies[0]
                targets=[] if card in ('万箭齐发','南蛮入侵','桃园结义','五谷丰登') else [own]
                return session.decide_from_replayed_use(actor,card,targets)
            last=facts[-1]
            card_name=str(last.card.get('name'))
            targets=[f'P{seat}' for seat in last.target_seats or ()]
            return session.decide_from_replayed_use(
                f'P{last.actor_seat}', card_name, targets)
        except Exception as error:
            return {'status':'PROBE_FAILED',
                    'reason':f'{type(error).__name__}: {error}'}

    def _safety_window_action(self, frame):
        """操作窗口内没有可行动作时，立即点取消/放弃/结束出牌，绝不耗到超时。"""
        stage = frame.get('stage')
        if stage not in ('PLAY', 'SELECT_TARGET', 'SELECT_CARD',
                         'PROMPT_PANEL', 'SKILL_PROMPT'):
            self._safety_window_key = None
            return False
        plan = frame.get('plan') or {}
        if plan.get('kind') == 'CLICK':
            self._safety_window_key = None
            return False
        controls = [c for c in (frame.get('controls') or ())
                    if isinstance(c, dict) and c.get('enabled') is not False]
        by_label = {}
        for control in controls:
            by_label.setdefault(str(control.get('label_zh') or ''), control)
        priority = ('取消', '放弃', '不发动', '放弃本次操作', '跳过')
        target = None
        for label in priority:
            if label in by_label:
                target = by_label[label]
                break
        if target is None and stage == 'PLAY':
            for label in ('结束出牌', '结束', '弃牌'):
                if label in by_label:
                    target = by_label[label]
                    break
        if target is None:
            self._safety_window_key = None
            return False
        center = target.get('center')
        if not isinstance(center, (list, tuple)) or len(center) != 2:
            return False
        key = (stage, str(target.get('id') or target.get('label_zh')))
        now = time.monotonic()
        if getattr(self, '_safety_window_key', None) != key:
            self._safety_window_key = key
            self._safety_window_at = now
            return False
        if now - getattr(self, '_safety_window_at', now) < 0.3:
            return False
        frame['plan'] = {
            'kind': 'CLICK', 'point': [int(center[0]), int(center[1])],
            'reason_zh': '操作窗口内无法行动，立即取消/结束，绝不耗到超时',
            'action_kind': 'SAFETY_CANCEL', 'step': 'SAFETY_CANCEL',
            'action_id': 'SAFETY:' + key[1],
            'object_id': 'control:' + key[1],
            'expect': 'UNKNOWN',
            'point_source': {'kind': 'CONTROL', 'control_id': key[1],
                             'label_zh': target.get('label_zh')}}
        frame['plan_source'] = 'SAFETY_CANCEL'
        self._safety_window_key = None
        return True

    def _world_session_decide(self, frame):
        """Isolate one broken frame: a decision error must not kill the loop."""
        try:
            # 识别层的窗口证据（中文提示/按钮）交给模型：模型负责“谁有合法技能”，
            # 识别只负责证明“窗口出现了”。
            self.world_session.window_evidence=frame.get('window_evidence')
            return self.world_session.decide(
                hand_complete=bool(frame.get('hand_complete')))
        except Exception as error:
            return {'status':'DECISION_ERROR',
                    'reason':f'{type(error).__name__}: {error}'}

    def _skill_window_plan(self, frame):
        """「是否发动【X】」提示：模型先验 + 闭集证据放行，复用 UI 层的确认规划。

        只在 `skill_window_gate` 通过时调用；返回的 plan 必须确实指向该技能的
        确认点击，否则放弃（宁可不点，也不点错）。
        """
        gate = skill_window_gate(frame)
        if gate is None:
            return None
        try:
            plan = self.pilot.plan(frame)
        except Exception:
            return None
        if not isinstance(plan, dict) or plan.get('kind') != 'CLICK':
            return None
        structured = plan.get('structured_action')
        if not isinstance(structured, dict):
            structured = {}
        got = str(structured.get('skill') or plan.get('skill') or '')
        if got != gate['skill']:
            return None
        plan = dict(plan)
        plan['source'] = 'SKILL_TIMING_UI'
        plan.setdefault('reason_zh',
                        f"模型先验+画面证据：发动【{gate['skill']}】")
        plan['skill_timing'] = gate
        return plan

    def _ui_fallback_allowed(self, world_result, snapshot, session_status=None):
        """Explicit opt-in only, and only when the screen itself is trustworthy.

        实机全自动的取舍：世界模型没建好（身份/行动环/牌流未就绪）时，只要画面
        没有明确冲突，就允许 UiPilot 按“已确认的牌/目标/按钮”出计划；UiPilot
        自己会在任何不确定处 WAIT。身份缺口不再阻塞基础出牌点击。
        """
        if not self.ui_fallback:
            return False
        status=str(world_result.get('status') or '')
        # 安全层给出的“不确定”必须阻断，不能因为“没冲突”就下探到贪心 UI：
        #   CONSTRAINT_BLOCKED 世界约束判定冲突；
        #   IDENTITY_UNRESOLVED 多帧仍无法确认身份；
        #   UNAVAILABLE 约束层本身失效（安全网不在）。
        # HAND_INCOMPLETE 仍然允许：UI 回退只点 status==RECOGNIZED 的牌，不猜牌。
        if status in ('CONSTRAINT_BLOCKED', 'IDENTITY_UNRESOLVED', 'UNAVAILABLE'):
            return False
        session_status = str(session_status or '')
        if session_status in ('CONSTRAINT_BLOCKED', 'IDENTITY_UNRESOLVED', 'UNAVAILABLE'):
            return False
        # WORLD_ACTION 表示“世界给了合法动作但界面映射失败”：这时应回退到
        # UI 贪心计划（有画面证据的牌/目标/按钮），而不是一直 WAIT。
        if status == 'DESYNC' and '画面与世界不一致' in str(world_result.get('reason') or ''):
            # 世界模型与画面不一致时以画面为准（识别是本地事实），允许贪心回退；
            # 真正的失步/模板不支持仍禁止。
            return True
        if status in ('DESYNC','DECISION_ERROR','UNSUPPORTED_TEMPLATE'):
            return False
        if session_status in ('DESYNC','UNSUPPORTED_TEMPLATE'):
            return False
        return True

    def _ui_fallback_plan(self, frame, world_result):
        try:
            plan=self.pilot.plan(frame)
        except Exception as error:
            return {'kind':'WAIT',
                    'reason_zh':f'UI回退失败：{type(error).__name__}: {error}'}
        plan=dict(plan or {})
        plan.setdefault('reason_zh','')
        plan['source']='UI_FALLBACK'
        plan['world_status']=world_result.get('status')
        return plan

    def _plan_from_world_action(self, frame, world_result):
        """Canonical GameWorld action -> concrete UI steps.

        Delegates to the UiPilot mapping interface when available; returns None
        so the caller keeps the explicit WAIT instead of inventing a click.
        """
        mapper=getattr(self.pilot,'plan_world_action',None)
        if not callable(mapper):
            return None
        try:
            plan=mapper(frame,world_result)
        except Exception as error:
            frame['plan_mapping_error']=f'{type(error).__name__}: {error}'
            return None
        if not plan or plan.get('kind')!='CLICK':
            frame['plan_mapping_reason']=getattr(
                self.pilot,'last_world_mapping_reason',None)
            return None
        plan.setdefault('source','WORLD_ACTION_UI')
        return plan


def main():
    output=sys.argv[1]
    with no_network() as audit:
        worker=ScreenWorker(output)
        print(json.dumps({'ready':True,'network':audit}),flush=True)
        for line in sys.stdin:
            request={}
            try:
                request=json.loads(line)
                if request.get('operation')=='stop':break
                if request.get('operation')=='reload':
                    atlas.cache_clear();rank_atlas.cache_clear();atlas();rank_atlas()
                    print(json.dumps({'ok':True,'id':request.get('id')}),flush=True)
                    continue
                result=worker.analyze(request['path']);result['id']=request.get('id')
            except Exception as error:result={'ok':False,'error':str(error),'id':request.get('id')}
            print(json.dumps(result),flush=True)


if __name__=='__main__':
    os.environ.setdefault('SGS_ASYNC_PROMPT', '1')
    try:
        from sgs_core.vision.rapid_text import preload as preload_rapid
        preload_rapid()
    except Exception:
        pass
    main()
