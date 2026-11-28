"""局势叙述：把逐帧线索拼成『谁对谁用了什么牌、造成了什么后果』。

一切归属都来自可验证的证据，而不是“场上出现了牌”：

* 行动者：公共牌首次出现的位置（离哪个座位最近且明显更近）优先，
  其次才是已确认的回合座位；位置不明确时保留“待确认”。
* 响应者：由 ``世界模型/card_models`` 的牌规则推导（杀/决斗/AOE 的
  EFFECT_TARGET、借刀杀人的持刀者、火攻的展示者），再用牌面位置校正。
* 目标：先看界面上的目标选择；无法直接看到时，由响应者、体力变化、
  装备/判定区变化回填到同一行动。
* 后果：只有挂到具体行动上的体力变化才写“受到伤害”，否则只报体力
  变化本身；变化只取稳定快照中 status=CONFIRMED 的事实。
* 合法性：用正式 GameWorld（若已同步）校验存活、距离、攻击范围；
  规则库没有的牌面标记为疑似误读，不进入结算链。
"""
from __future__ import annotations

from datetime import datetime
import time

from .skill_events import (SkillEventTracker, SKILL_USE, SKILL_COST,
                           SKILL_TARGET, SKILL_RESULT, SKILL_REDIRECT,
                           SKILL_KNOWN, CONVERSION)

ROLES = ('TOP', 'LEFT', 'RIGHT', 'SELF')
SEAT_NUMBER = {'SELF': 1, 'RIGHT': 2, 'TOP': 3, 'LEFT': 4}
# 本作固定视角下的行动顺序（自己 → 下家右侧 → 对家上方 → 上家左侧）。
# 座次环尚未由实际行动者确认时，用它把 own_seat 推出其他人的号位。
DEFAULT_TURN_ORDER = ('SELF', 'RIGHT', 'TOP', 'LEFT')
# 与 turn_context.SCREEN_PLAYERS 一致：座位角色 → 稳定快照里的 player slot。
ROLE_PID = {'TOP': 'P1', 'LEFT': 'P2', 'RIGHT': 'P4', 'SELF': 'P3'}
PID_ROLE = {pid: role for role, pid in ROLE_PID.items()}
PHASE_ZH = {'PREPARE': '准备阶段', 'JUDGE': '判定阶段', 'DRAW': '摸牌阶段',
            'PLAY': '出牌阶段', 'DISCARD': '弃牌阶段', 'FINISH': '结束阶段'}
# 目标/伤害转移类技能（技能名来自已确认的武将技能表与画面提示）。
REDIRECT_SKILLS = {'流离': 'TARGET', '天香': 'DAMAGE', '铁索连环': 'CHAIN'}
REDIRECT_EVENT_WINDOW = 45   # 技能提示帧与转移结果帧的最大间隔（帧）
REDIRECT_PENDING_AFTER = 40  # 超过这么多帧仍无结果 → 写 PENDING 行
PHASE_ZH_EXTRA = {'SELECT_TARGET': '选择目标', 'SELECT_CARD': '选择牌',
                  'SKILL_CONFIRM': '技能确认', 'PROMPT': '操作提示'}
SUIT_ZH = {'spade': '♠', 'heart': '♥', 'club': '♣', 'diamond': '♦'}
RANK_ZH = {1: 'A', 11: 'J', 12: 'Q', 13: 'K'}
SLASH = ('杀', '火杀', '雷杀', '冰杀')
NATURE_ZH = {'NORMAL': '', 'FIRE': '火焰', 'THUNDER': '雷电'}
# 公共牌落点：离座位锚点足够近且明显比第二近的座位更近，才算“位置可判”。
POSITION_MAX_DIST = 95.0
POSITION_MARGIN = 0.55
# 牌库中每张实体牌的花色点数唯一；同一面在短时间内再次出现，
# 是同一张牌的动画/停留被重复读到，不应重复叙述。
RECENT_HOLD = 20.0
RECENT_RADIUS = 90.0
# 各类行动等待响应的最长时间（秒）。
ACTION_TTL = {'ATTACK': 15.0, 'FIRE': 20.0, 'DUEL': 20.0, 'AOE': 25.0,
              'STEAL': 15.0, 'DELAYED': 15.0, 'TRICK': 8.0, 'EQUIP': 5.0,
              'BORROW': 20.0}
# 线索台账里“牌离开手牌”的去向 → 叙述动词。
FLOW_DISCARD_VERB = {'DISCARD_PHASE': '弃置', 'CARD_TARGET': '弃置',
                     'RESPONSE_WINDOW': '打出'}
# 没有加载到武将模板时（离线回放/单测）按武将名兜底识别技能行为。
FALLBACK_GENERAL = {'HUOSHOU': '孟获', 'JUXIANG': '祝融', 'QICAI': '黄月英'}
SKILL_NAMES = {'HUOSHOU': '祸首', 'JUXIANG': '巨象', 'QICAI': '奇才'}
# 允许以自己为目标的牌；其余牌（杀/决斗/火攻/过河拆桥等）若被推断成
# “对自己使用”，一定是位置/指向读错了——宁可不写目标，也不能编。
SELF_TARGET_OK = {'桃', '酒', '无中生有', '铁索连环', '闪电'}
# 目标证据来源：写到日志行/行动上，供日志消费方在不改写旧行的前提下合并
# “更正”行（补丁行的 target_source 指明是哪类可核实证据）。
TARGET_SOURCES = ('VISIBLE_SELECTION', 'RESPONDER', 'DAMAGE', 'HAND_LOSS',
                  'JUDGE_ZONE', 'CARD_LANDING', 'REVEAL', 'BORROW_RESPONDER',
                  'LINE', 'RING')
# 目标未定时的原因码（结构化字段 target_reason；日志文本只写“目标待确认”）。
TARGET_REASONS = {
    'NO_SIGNAL_YET': '尚无目标证据',
    'AMBIGUOUS': '多个座位都可能是目标',
    'NO_EVIDENCE': '响应窗口内没有任何可核实证据',
    'NOT_REQUIRED': '该牌不需要目标',
}
# 自己的牌里只有这些在规则上默认指向自己（桃还可能是救别人，单独处理）。
SELF_DEFAULT_TARGET = {'酒', '无中生有', '闪电'}
# 必须选目标的牌类（AOE/装备/重铸/自标牌以外）。
TARGET_KINDS = ('ATTACK', 'FIRE', 'DUEL', 'STEAL', 'DELAYED', 'BORROW')
# 阶段先后顺序（同一回合内只前进、不倒退）。
PHASE_ORDER = ('PREPARE', 'JUDGE', 'DRAW', 'PLAY', 'DISCARD', 'FINISH')
PHASE_INDEX = {code: index for index, code in enumerate(PHASE_ORDER)}
# 这些行只可能发生在出牌阶段：若上下文把阶段读成弃牌/结束，按行本身的
# 画面事实纠正为 PLAY（弃牌阶段不可能“使用/装备/响应”）。
PLAY_ONLY_KINDS = ('ATTACK', 'ACTION', 'EQUIP', 'RESPONSE', 'SKILL')

# 延时锦囊：判定面板上出现名字即说明目标已确定（判定由该座位执行）。
DELAYED_NAMES = ('兵粮寸断', '乐不思蜀', '闪电')


def _face(card):
    name = card.get('name') or '?'
    suit = SUIT_ZH.get(card.get('suit'), '')
    rank = card.get('rank')
    rank = RANK_ZH.get(rank, rank)
    rank = '' if rank is None else str(rank)
    return f"{name}{suit}{rank}"


def _delta(now, old):
    return None if now is None or old is None else now - old


def _local_hms(stamp):
    """帧时间 → 本地时:分:秒。

    逐条日志只允许一种时间基准；实时帧的 observed_at 是 UTC，直接取 [11:19]
    会和补丁行的本地时间混在同一份文件里（15:05 与 23:05 并存）。
    """
    if not stamp:
        return ''
    text = str(stamp)
    try:
        moment = datetime.fromisoformat(text.replace('Z', '+00:00'))
    except ValueError:
        return text[11:19] if len(text) >= 19 else ''
    if moment.tzinfo is None:
        return moment.strftime('%H:%M:%S')
    return moment.astimezone().strftime('%H:%M:%S')


def _rule(name):
    if not name:
        return None
    try:
        from 世界模型.card_models import registry
        return registry().get(name)
    except Exception:
        return None


def _confirmed(snapshot, pid, name):
    """稳定快照中已确认字段的值；未确认一律 None，不参与差异判断。"""
    if snapshot is None or pid is None:
        return None
    try:
        fact = snapshot.slots[pid].fields.get(name)
    except (AttributeError, KeyError):
        return None
    if fact is None or getattr(fact, 'status', None) != 'CONFIRMED':
        return None
    return fact.value


def _context_value(snapshot, name):
    if snapshot is None:
        return None
    row = (getattr(snapshot, 'context', None) or {}).get(name) or {}
    return row.get('value') if row.get('status') == 'CONFIRMED' else None


def _center(card):
    point = card.get('center')
    if isinstance(point, (list, tuple)) and len(point) == 2:
        try:
            return float(point[0]), float(point[1])
        except (TypeError, ValueError):
            return None
    return None


def _position_owner(center, board):
    """牌面落点最可能属于哪个座位；证据不足时返回 None。"""
    if center is None:
        return None
    distances = {}
    for role, player in (board or {}).items():
        if role not in ROLES:
            continue
        point = (player or {}).get('target')
        if not (isinstance(point, (list, tuple)) and len(point) == 2):
            continue
        try:
            distances[role] = ((center[0] - float(point[0])) ** 2
                               + (center[1] - float(point[1])) ** 2) ** .5
        except (TypeError, ValueError):
            continue
    if not distances:
        return None
    ordered = sorted(distances.items(), key=lambda row: row[1])
    best, best_distance = ordered[0]
    second = ordered[1][1] if len(ordered) > 1 else 1e9
    if best_distance <= POSITION_MAX_DIST and best_distance <= POSITION_MARGIN * second:
        return best
    return None


def _entry(row):
    """装备/判定条目 → (牌名, 花色, 点数)，花色点数未知时为 None。"""
    if isinstance(row, dict):
        return (row.get('name'), row.get('suit'), row.get('rank'))
    return (row, None, None)


def _entry_face(entry):
    return _face({'name': entry[0], 'suit': entry[1], 'rank': entry[2]})


def _equip_map(rows):
    """按装备槽归并；同一槽只保留最后一条，避免重复读数。"""
    result = {}
    for row in rows or ():
        if not isinstance(row, dict) or not row.get('name'):
            continue
        slot = row.get('slot') or f"name:{row['name']}"
        result[slot] = (row['name'], row.get('suit'), row.get('rank'))
    return result


def _judge_map(rows):
    result = {}
    for row in rows or ():
        if not isinstance(row, dict) or not row.get('name'):
            continue
        result[row['name']] = (row['name'], row.get('suit'), row.get('rank'))
    return result


def _slot_of(name):
    rule = _rule(name) or {}
    return CATEGORY_SLOT.get(rule.get('category'))


CATEGORY_SLOT = {'武器': 'weapon', '防具': 'armor',
                 '坐骑（-1）': 'offensive_mount', '坐骑（+1）': 'defensive_mount'}


def _kind(rule, name):
    if rule is None:
        return None
    category = rule.get('category')
    if category in ('武器', '防具', '坐骑（-1）', '坐骑（+1）'):
        return 'EQUIP'
    if name in SLASH:
        return 'ATTACK'
    if name == '火攻':
        return 'FIRE'
    if name == '决斗':
        return 'DUEL'
    if name in ('南蛮入侵', '万箭齐发'):
        return 'AOE'
    if name == '借刀杀人':
        return 'BORROW'
    if name in ('过河拆桥', '顺手牵羊'):
        return 'STEAL'
    if name in ('乐不思蜀', '兵粮寸断', '闪电'):
        return 'DELAYED'
    return 'TRICK'


def _damage_nature(rule, name):
    if name == '闪电':
        return 3, NATURE_ZH['THUNDER']
    for effect in (rule or {}).get('effects') or ():
        if effect.get('op') == 'DAMAGE':
            nature = NATURE_ZH.get(effect.get('nature'), '')
            return int(effect.get('amount') or 1), nature
    return 1, ''


class SituationLog:
    def __init__(self):
        self.matches = 0
        self.skills = SkillEventTracker()
        self.reset()

    def reset(self):
        self.rows = []
        self.seq = 0
        self.revision = 0
        self.prev_board = {}
        self.prev_public = set()
        self.prev_judgment = None
        self.recent = {}
        self.actions = []
        self.last_actor = None
        self.revealed = []
        self.judgment_hint = None
        self.equip_seen = {}
        self.inferred_equipment = {}
        self.flow_cursor = 0
        self.heal_hint_until = 0.0
        self.pool = None
        self.pending_gain = None
        # 武将对上号之后，个别帧读不到名字时沿用最近一次已知名字，避免标题闪烁。
        self.names = {}
        # 轮次与手牌减少证据：用于目标/响应者归属。
        self.round = 1
        self.turn_round = 1
        self.round_first = None
        self.round_seen = set()
        self.prev_turn = None
        self.started = False
        self.phase_logged = None
        self.current_phase = None
        self.open_turn = None
        self.turn_phases = set()
        self.seat_numbers = {}
        self.last_turn_row = (None, 0.0)
        self.last_drop = {}
        # 公共牌运行动画：记住最后落点，用于延时锦囊的指向。
        self.card_track = {}
        # 最近一次看到的目标选择：牌出现的那一帧可能已经不再画选择环。
        self.target_hint = ([], 0.0)
        # 技能造成的牌位变化（如巨象获得别人打出的南蛮），供记牌器同步。
        self.skill_moves = []
        # 行级修订：更正不改旧行，只追加带 supersedes 的补丁行。
        self._row_revision = {}
        # 实体牌唯一性：牌面 → 已结算行号（同面二次使用一律不再结算）。
        self.used_faces = {}
        # 已经叙述过阵亡的座位，避免同一死亡重复刷行。
        self.deaths = set()
        # 体力变化防抖：稳定快照也会因动画闪烁出现 3→2→3 的假变化；        # 新值必须连续两帧一致才确认，回到旧值则丢弃（不写日志）。
        self.hp_pending = {}
        self.hp_jitter_dropped = 0
        self.hp_unexplained = 0
        # 治疗凭证：一次桃/酒/桃园只允许解释一次体力回复，避免同一回复刷多行。
        self.heal_credits = []
        # 被拒绝的“对自己使用不允许的牌”目标推断次数（只审计，不写日志）。
        self.target_rejected_self = 0
        # 延时锦囊目标缺失：等判定区“最后出现的标记”落位后回填。
        self.unresolved_delayed = {}
        # 目标回填统计与近期指向线/高亮历史（用于窗口内唯一性核对）。
        # 转移类技能状态：流离（杀目标转移）、天香（伤害转移）、铁索（传导）。
        self.redirect_pending = None
        self.tianxiang_pending = None
        self.chain_pending = None
        self.chained = set()
        self.redirect_stats = {'emitted': 0, 'pending': 0, 'rejected': 0}
        self.target_stats = {'actions': 0, 'at_creation': 0, 'backfilled': 0,
                             'pending_final': 0, 'rejected_self': 0,
                             'rejected_dead': 0, 'rejected_aoe': 0,
                             'reason': {}}
        self.signal_history = []
        # 观测阶段：由“回合上下文 + 画面证据（弃牌选择/判定面板/摸牌动画/
        # 出牌阶段界面）”推进，同一回合内单调前进；与 current_phase 分开，
        # 后者只在写阶段骨架行时用。header 与行都用观测阶段，避免“弃牌
        # 阶段出现使用牌”这类错位。
        self.observed_phase = None
        self.phase_source = None

        # 界面整体切换（阵亡观战/大遮挡）后的短暂装备忽略窗口。
        self.equip_ignore_until = 0.0
        # 延时锦囊推断落位：判定区徽标读不到时，用它补出"有判定牌"的事实。
        self.inferred_judge = {}
        # 判定面板的生命周期：面板连续消失两帧才算一次判定结束；面板持续显示
        # 时只有换成另一张“牌名”并连续两帧一致才认作新判定，单纯花色/点数
        # 抖动（同一牌名的误读）不重复叙述。完全不依赖固定时长。
        self.judge_visible = False
        self.judge_absent = 0
        self.judge_session = None
        self.judge_pending = None
        self.judge_card_fallback = None
        # 弃牌阶段已经按具体牌面叙述过的张数，避免再补一句“弃置了N张牌”。
        self.discard_note = {}
        # 摸牌动作：手牌增加的增量先累计，稳定后再写一条，避免拆成多条。
        self.draw_pending = None
        # 画面上直接看到的摸牌动画（牌背盖在行动者头像上）已写过的记录，
        # 用来抑制手牌数字推算出的同一次摸牌。
        self.motion_draws = []
        # 摸牌动画检测是否在运行；运行时不接受对手的手牌数字推算。
        self._motion_available = False
        self.turn_started = 0.0
        self._ctx = {}
        self.skills.reset()

    # ---- helpers -------------------------------------------------------
    def _seat(self, role, board):
        if role not in SEAT_NUMBER:
            return '未知座位'
        name = (board.get(role) or {}).get('general_name')
        if name:
            self.names[role] = name
        else:
            # 本帧头像名字没读到时，用最近已知或选将阶段已确认的武将名。
            name = self.names.get(role) or (self._ctx.get('seat_names') or {}).get(role)
            if name:
                self.names[role] = name
        number = self.seat_numbers.get(role, SEAT_NUMBER[role])
        return f"{number}号位·{name}" if name else f"{number}号位"

    # ---- 场上武将技能（来自已加载的角色模板） ---------------------------
    def _skill_role(self, behavior, exclude=()):
        """哪个座位拥有该技能行为；没有技能视图时才退回武将名。"""
        ctx = self._ctx
        skills = ctx.get('skills')
        if skills is not None:
            role = skills.role_with(behavior, exclude=exclude) if skills else None
            return role if role and ctx['alive'].get(role, True) else None
        name = FALLBACK_GENERAL.get(behavior)
        if not name:
            return None
        for role in ROLES:
            if role in exclude:
                continue
            general = (ctx['board'].get(role) or {}).get('general_name') or ''
            if name in general:
                return role
        return None

    def _has_skill(self, role, behavior):
        ctx = self._ctx
        skills = ctx.get('skills')
        if skills is not None:
            return bool(skills) and skills.has(role, behavior)
        name = FALLBACK_GENERAL.get(behavior)
        general = (ctx['board'].get(role) or {}).get('general_name') or ''
        return bool(name and name in general)

    def _skill_name(self, role, behavior):
        ctx = self._ctx
        skills = ctx.get('skills')
        if skills is not None and skills:
            return skills.skill_name(role, behavior)
        return SKILL_NAMES.get(behavior, behavior)

    def _add(self, text, *, role=None, target=None, card=None, face=None,
             kind='ACTION', seconds=None, tone='INFO', phase=None,
             supersedes=None, correction=False, target_source=None,
             target_reason=None):
        self.seq += 1
        self.revision += 1
        resolved_phase = (phase or self.observed_phase or self.current_phase
                          or self._ctx.get('phase'))
        if kind in PLAY_ONLY_KINDS and resolved_phase in ('DISCARD', 'FINISH'):
            # 弃牌/结束阶段不可能使用/装备/响应：以行的画面事实纠正阶段。
            resolved_phase = 'PLAY'
        row = {'sequence': self.seq, 'text': text, 'kind': kind, 'face': face,
               'seat': role, 'target': target, 'card': card, 'tone': tone,
               'time': seconds or '', 'round': self._ctx.get('round'),
               'phase': resolved_phase,
               'revision': 1, 'match': getattr(self, 'matches', 0),
               # 行级结构化字段（算法层/合并版直接消费）：
               # target/source/evidence_frame/reason，缺失时为 None + 原因。
               'source': target_source,
               'evidence_frame': self._ctx.get('frame_number'),
               'reason': (target_reason if target_reason is not None else
                          (None if target else
                           ('TARGET_PENDING' if kind in PLAY_ONLY_KINDS
                            or kind in ('DAMAGE', 'STEAL') else 'NOT_APPLICABLE')))}
        if supersedes is not None:
            # 更正行：旧行永远不改写（逐条日志是追加写），用独立补丁行挂回原行。
            row['supersedes'] = supersedes
            row['revision'] = self._row_revision.get(supersedes, 1) + 1
            self._row_revision[supersedes] = row['revision']
        if correction:
            row['correction'] = True
        self.rows.append(row)
        self.rows = self.rows[-160:]
        return row

    def _patch(self, old_row, text, **kwargs):
        """把对已叙述事件的更正写成补丁行（不改写旧行文本）。

        时间/轮次/阶段继承被更正的那一行：同一事件的所有行保持同一时间基准，
        不会出现 15:05 与 23:05 混排。
        """
        if old_row is None:
            return None
        kwargs.setdefault('kind', old_row.get('kind', 'ACTION'))
        kwargs.setdefault('role', old_row.get('seat'))
        kwargs.setdefault('card', old_row.get('card'))
        kwargs.setdefault('face', old_row.get('face'))
        kwargs.setdefault('tone', old_row.get('tone'))
        kwargs.setdefault('seconds', old_row.get('time'))
        kwargs.setdefault('phase', old_row.get('phase'))
        kwargs.setdefault('target_reason',
                          None if kwargs.get('target') else 'TARGET_PENDING')
        kwargs.setdefault('correction', True)
        return self._add(text, supersedes=old_row.get('sequence'), **kwargs)

    def _consume_face(self, card):
        """实体牌唯一：同一花色的同一张牌只能被“使用/打出/装备/弃置”一次。

        返回 ``True`` 表示首次出现（可以进入结算链），``False`` 表示这张牌
        面已经被结算过——此时绝不能二次结算，只写一条“疑似重复读数”。
        """
        key = self._face_key(card)
        if key is None:
            return True
        if key in self.used_faces:
            first = self.used_faces[key]
            line = first if isinstance(first, int) else '?'
            self._add(
                f"忽略疑似重复实体牌【{_face(card)}】（同一牌面已在第 {line} 行结算过）",
                kind='INVALID', card=key[0], face=_face(card), tone='WARN',
                phase=self.current_phase)
            return False
        self.used_faces[key] = None
        return True

    @staticmethod
    def _face_key(card):
        if not card:
            return None
        key = (card.get('name'), card.get('suit'), card.get('rank'))
        if key[0] is None or key[1] is None or key[2] is None:
            return None
        return key

    def _bind_face(self, card, row):
        """把“已消耗”记到具体日志行，重复读数的告警行号因此可追溯。"""
        key = self._face_key(card)
        if key is None or row is None:
            return
        if self.used_faces.get(key) is None:
            self.used_faces[key] = row.get('sequence')

    def _infer_judge(self, role, card, actor):
        """公共牌明确打出延时锦囊 → 该座位判定区一定有这张牌。

        判定区徽标经常读不到（181739 判定面板 0 帧），但“打出延时锦囊”是
        画面确认的事实，因此把落位记成推断事实，供判定阶段写出判定记录。
        """
        name = (card or {}).get('name')
        if role not in ROLES or not name:
            return
        entry = self.inferred_judge.setdefault(role, {})
        if name in entry:
            # 同一张延时锦囊只记一次落位，避免补丁/重复帧刷出多行。
            return
        entry[name] = {'suit': card.get('suit'), 'rank': card.get('rank'),
                       'source': 'PUBLIC_PLAY', 'actor': actor}
        self._add(
            f"{self._seat(role, self._ctx['board'])} 判定区出现"
            f"【{_face(card)}】（推断：{self._seat(actor, self._ctx['board'])} 打出延时锦囊）",
            kind='JUDGE', role=role, card=name, face=_face(card),
            seconds=self._ctx['seconds'], tone='WARN')

    def _clear_inferred_judge(self, role, name):
        entries = self.inferred_judge.get(role)
        if not entries:
            return
        entries.pop(name, None)
        if not entries:
            self.inferred_judge.pop(role, None)

    def _death(self, role, hp_before=None):
        """阵亡行：与伤害能否归因无关，只取决于“体力确认归零”。"""
        if role not in ROLES or role in self.deaths:
            return
        self.deaths.add(role)
        transition = (f"体力 {hp_before}→0" if isinstance(hp_before, int)
                      else '体力归零')
        self._add(f"{self._seat(role, self._ctx['board'])} 阵亡（{transition}）",
                  kind='DEATH', role=role, tone='BAD',
                  seconds=self._ctx.get('seconds'))
        # 阵亡座位的判定区不再结算，推断落位一并清掉，避免下一回合误判。
        self.inferred_judge.pop(role, None)

    def _check_deaths(self, state):
        """没有体力差分也能兜住阵亡：确认体力为 0 即记阵亡。"""
        for role in ROLES:
            hp = (state.get(role) or {}).get('hp')
            if isinstance(hp, int) and hp <= 0:
                self._death(role)

    def _skill_row(self, event, seconds):
        """把技能/转化事件写成日志行；行内带证据帧号，行上带 evidence 结构。"""
        kind = event.get('event')
        name = event.get('skill') or ''
        payload = event.get('payload') or {}
        evidence = event.get('evidence') or {}
        frame_no = evidence.get('frame')
        actor = event.get('actor')
        seat = self._seat(actor, self._ctx['board']) if actor in ROLES else '未知座位'
        role = actor if actor in ROLES else None
        text, row_kind, tone = '', 'SKILL', 'INFO'
        if kind == SKILL_USE:
            action = '发动技能' if event.get('status') == 'CONFIRMED' else \
                '出现技能操作窗口（候选技能，待规则层确认）'
            text = (f"{seat} {action}【{name}】"
                    f"（{PHASE_ZH_EXTRA.get(payload.get('phase'), payload.get('phase') or '提示')}；"
                    f"提示：{payload.get('text') or '无文字提示'}；证据帧 {frame_no}）")
            row_kind, tone = 'SKILL_USE', 'REVEAL'
        elif kind == SKILL_COST:
            cards = payload.get('cards') or []
            faces = '、'.join(_face(card) for card in cards)
            if not cards:
                faces = '未识别出完整牌面'
            unknown = payload.get('unidentified') or 0
            if unknown:
                faces += f"（另有{unknown}张牌面未识别）"
            text = (f"技能【{name}】选择中的牌：{faces}"
                    f"（费用/材料语义由规则层判定；证据帧 {frame_no}）")
            row_kind, tone = 'SKILL_COST', 'MUTED'
        elif kind == SKILL_TARGET:
            if event.get('status') == 'CONFIRMED':
                targets = '、'.join(self._seat(role2, self._ctx['board'])
                                    for role2 in payload.get('targets') or ())
                text = f"技能【{name}】目标：{targets}（证据帧 {frame_no}）"
                row_kind, tone = 'SKILL_TARGET', 'INFO'
            else:
                text = (f"技能【{name}】目标待确认（{payload.get('reason') or '画面未显示已选目标'}；"
                        f"证据帧 {frame_no}）")
                row_kind, tone = 'SKILL_TARGET', 'WARN'
        elif kind == SKILL_KNOWN:
            skills = payload.get('skills') or []
            names = [item['name'] for item in skills if item.get('name')]
            passive = [item['name'] for item in skills if item.get('passive')]
            variant = payload.get('variant') or {}
            text = (f"{seat} 技能表：{'、'.join(names) or '未识别'}"
                    f"（技能名横幅")
            if variant.get('name') and variant.get('template_id'):
                text += f"；变体：{variant['name']}（{variant['template_id']}）"
            if passive:
                text += f"；{'、'.join(passive)} 为被动/锁定技，不产生发动事件"
            text += f"；证据帧 {frame_no}）"
            row_kind, tone = 'SKILL_KNOWN', 'INFO'
            row = self._add(text, kind=row_kind, role=role, tone=tone,
                            seconds=seconds)
            row['evidence'] = evidence
            row['known_skills'] = passive
            row['skill_table'] = names
            row['skill_variant'] = variant or None
            row['source'] = 'SKILL_BANNER'
            row['evidence_frame'] = frame_no
            return row
        elif kind == SKILL_REDIRECT:
            redirect = payload.get('redirect') or {}
            card = redirect.get('card') or {}
            cost = redirect.get('cost_card') or {}
            from_seat = (self._seat(redirect['from_target'], self._ctx['board'])
                         if redirect.get('from_target') in ROLES else None)
            to_seat = (self._seat(redirect['to_target'], self._ctx['board'])
                       if redirect.get('to_target') in ROLES else None)
            cost_label = _face(cost) if cost.get('name') else None
            if event.get('status') != 'CONFIRMED':
                text = (f"技能【{name}】转移待确认（{redirect.get('reason') or '画面未给出转移后目标'}；"
                        f"证据帧 {frame_no}）")
                row_kind, tone = 'SKILL_REDIRECT', 'WARN'
            elif name == '铁索连环':
                text = (f"铁索连环传导：【{_face(card)}】的{redirect.get('amount')}点"
                        f"{redirect.get('nature') or ''}伤害从 {from_seat} 传导给 {to_seat}")
                row_kind, tone = 'SKILL_REDIRECT', 'BAD'
            elif name == '天香':
                cost_part = f"弃置 {cost_label}" if cost_label else \
                    f"弃置：未确认（{redirect.get('cost_reason') or '未读到弃置材料'}）"
                text = (f"技能【天香】将【{_face(card)}】的{redirect.get('amount')}点"
                        f"{redirect.get('nature') or ''}伤害从 {from_seat} 转移给 {to_seat}"
                        f"（{cost_part}）")
                row_kind, tone = 'SKILL_REDIRECT', 'BAD'
            else:
                cost_part = f"弃置 {cost_label}" if cost_label else \
                    f"弃置：未确认（{redirect.get('cost_reason') or '未读到弃置材料'}）"
                text = (f"技能【{name}】将【{_face(card)}】目标从 {from_seat} 转移给 "
                        f"{to_seat}（{cost_part}）")
                row_kind, tone = 'SKILL_REDIRECT', 'REVEAL'
            if text:
                row = self._add(text, kind=row_kind, role=role, tone=tone,
                                seconds=seconds)
                row['evidence'] = evidence
                row['redirect'] = redirect or None
                if redirect.get('from_target') in ROLES:
                    row['target_original'] = redirect['from_target']
                if redirect.get('to_target') in ROLES:
                    row['target'] = redirect['to_target']
                return row
        elif kind == SKILL_RESULT:
            text = (f"技能【{name}】窗口内观察到：{payload.get('row_text')}"
                    f"（对应第 {payload.get('row_sequence')} 行；证据帧 {frame_no}）")
            row_kind, tone = 'SKILL_RESULT', 'BAD'
        elif kind == CONVERSION:
            if event.get('status') == 'CONFIRMED':
                materials = payload.get('materials') or []
                labels = []
                for item in materials:
                    if item.get('name'):
                        labels.append(item['name'])
                    elif item.get('spec'):
                        labels.append(item['spec'])
                virtual = (payload.get('virtual') or {}).get('name') or '?'
                text = (f"转化：{'、'.join(labels) or '材料待确认'} → 视为【{virtual}】"
                        f"（{payload.get('rule')}；证据帧 {frame_no}）")
                row_kind, tone = 'CONVERSION', 'REVEAL'
            else:
                text = (f"转化待确认（提示里出现多个可能转化；证据帧 {frame_no}）")
                row_kind, tone = 'CONVERSION', 'WARN'
        if not text:
            return None
        row = self._add(text, kind=row_kind, role=role, tone=tone, seconds=seconds)
        row['evidence'] = evidence
        # 提示文本是技能判定主证据：行上也带结构化解析结果（供 shadow/合并版消费）。
        prompt_text = payload.get('prompt_text') or event.get('prompt_text')
        prompt_match = payload.get('prompt_match') or event.get('prompt_match')
        row['prompt_text'] = prompt_text
        row['prompt_match'] = prompt_match
        row['source'] = event.get('source') or payload.get('source')
        row['evidence_frame'] = frame_no
        row['skill'] = name or None
        row['timing'] = payload.get('timing')
        row['cost_type'] = payload.get('cost_type')
        if payload.get('target_requirement') is not None:
            row['target_requirement'] = payload.get('target_requirement')
        if payload.get('conversion'):
            row['conversion'] = payload.get('conversion')
        if payload.get('cards'):
            row['skill_cards'] = payload.get('cards')
        if kind == SKILL_TARGET and payload.get('targets'):
            row['target'] = payload['targets'][0]
        return row

    def _note_discard(self, role):
        """记住本回合已经逐张叙述过的弃牌，用于抑制重复的汇总句。"""
        if role not in ROLES:
            return
        count, _when = self.discard_note.get(role, (0, 0.0))
        self.discard_note[role] = (count + 1, self._ctx['now'])

    def _board_state(self, frame, snapshot=None):
        state = {}
        for role, player in (frame.get('board') or {}).items():
            if role not in ROLES:
                continue
            pid = ROLE_PID.get(role)
            if snapshot is None or pid is None:
                # 无稳定快照时退回原始读数（仅用于离线回放/测试）。
                state[role] = {
                    'hp': player.get('hp'),
                    'hand': player.get('hand_count'),
                    'equip': _equip_map(player.get('equipment')),
                    'judge': _judge_map(player.get('judge_zone'))}
                continue
            hp = _confirmed(snapshot, pid, 'hp')
            hand = _confirmed(snapshot, pid, 'hand_count')
            equipment = _confirmed(snapshot, pid, 'equipment')
            judge_zone = _confirmed(snapshot, pid, 'judge_zone')
            state[role] = {
                'hp': hp if isinstance(hp, int) else None,
                'hand': hand if isinstance(hand, int) else None,
                'equip': None if equipment is None else _equip_map(equipment),
                'judge': None if judge_zone is None else _judge_map(judge_zone),
            }
        return state

    @staticmethod
    def _merge_prev(old, new):
        """字段本轮未确认时保留上一次已知值，避免漏读后丢失变化基线。"""
        merged = {}
        for role in ROLES:
            prev, cur = old.get(role), new.get(role)
            if cur is None:
                if prev is not None:
                    merged[role] = prev
            elif prev is None:
                merged[role] = cur
            else:
                merged[role] = {key: (cur[key] if cur.get(key) is not None
                                      else prev.get(key))
                                for key in ('hp', 'hand', 'equip', 'judge')}
        return merged

    def _alive_map(self, board, snapshot):
        alive = {}
        for role in ROLES:
            pid = ROLE_PID.get(role)
            fact_alive = _confirmed(snapshot, pid, 'alive')
            hp = _confirmed(snapshot, pid, 'hp')
            player = board.get(role) or {}
            if fact_alive is not None:
                alive[role] = bool(fact_alive)
            elif hp is not None:
                alive[role] = hp > 0
            elif player.get('alive') is not None:
                alive[role] = bool(player.get('alive'))
            elif player.get('hp') is not None:
                alive[role] = player.get('hp') > 0
            else:
                alive[role] = True
        return alive

    def _public_keys(self, frame):
        return {(card.get('name'), card.get('suit'), card.get('rank'))
                for card in (frame.get('public_cards') or ())
                if isinstance(card, dict) and card.get('name')
                and card.get('status', 'RECOGNIZED') == 'RECOGNIZED'}

    def _stale_face(self, key, card, now):
        """同一实体牌的动画/停留不应被重复叙述。"""
        last = self.recent.get(key)
        center = _center(card)
        if last is None:
            return False
        gap = now - last['time']
        if gap < RECENT_HOLD:
            return True
        if center is not None and last.get('center') is not None:
            distance = ((center[0] - last['center'][0]) ** 2
                        + (center[1] - last['center'][1]) ** 2) ** .5
            if distance <= RECENT_RADIUS:
                return True
        return False

    def _remember_face(self, key, card, now):
        self.recent[key] = {'time': now, 'center': _center(card)}
        if len(self.recent) > 64:
            oldest = min(self.recent, key=lambda item: self.recent[item]['time'])
            self.recent.pop(oldest, None)

    # ---- main ----------------------------------------------------------
    def observe(self, frame, snapshot=None, world=None, seat_map=None,
                turn_order=None, flow=None, skills=None, own_seat=None,
                target_lines=None, seat_names=None):
        now = time.monotonic()
        seconds = _local_hms(frame.get('observed_at')) or \
            datetime.now().strftime('%H:%M:%S')
        board = frame.get('board') or {}
        context = frame.get('turn_context') or {}
        # 号位以画面为准：自己的号位 + 座次顺序，推出每个人的号位。
        # 座次环还没建立时，按本作固定视角（自己 → 右 → 上 → 左）编号，
        # 避免先用默认 1~4 号位写出与画面不符的号位。
        if own_seat in (1, 2, 3, 4):
            order = [role for role in (turn_order or DEFAULT_TURN_ORDER)
                     if role in ROLES]
            if 'SELF' in order:
                index = order.index('SELF')
                order = order[index:] + order[:index]
            if len(order) == 4:
                self.seat_numbers = {
                    role: (int(own_seat) - 1 + offset) % 4 + 1
                    for offset, role in enumerate(order)}
        turn_role = PID_ROLE.get(_context_value(snapshot, 'turn'))
        if turn_role not in ROLES:
            turn_role = context.get('turn_seat_role')
        if turn_role not in ROLES:
            turn_role = None
        phase = context.get('current_phase')
        if phase not in PHASE_ZH:
            phase = _context_value(snapshot, 'phase') or context.get('current_phase')
        state = self._board_state(frame, snapshot)
        self._ctx = {
            'board': board,
            'alive': self._alive_map(board, snapshot),
            'world': world,
            'seat_map': seat_map or {},
            'turn_order': list(turn_order or ()),
            'turn_role': turn_role,
            'phase': phase if phase in PHASE_ZH else None,
            'targets': [role for role in (frame.get('selected_targets') or ())
                        if role in ROLES],
            'requested': list(frame.get('requested_response') or ()),
            'world_ready': (frame.get('world_session') or {}).get('status') == 'READY',
            'stage': frame.get('stage'),
            'skills': skills,
            'target_lines': list(target_lines or ()),
            'seat_names': dict(seat_names or {}),
            'frame_number': frame.get('number'),
            'hand': {role: (state.get(role) or {}).get('hand') for role in ROLES},
            'now': now,
            'seconds': seconds,
        }
        # 画面直接看到的摸牌动画：牌背盖在行动者头像上。先于换人/手牌差分
        # 处理，这样同一帧里由数字推算的摸牌能立刻被动画记录压掉。
        self._motion_draw(frame)
        # 轮次：只在“换人”这一刻采纳画面上的第 N 轮，并且只增不减。
        # 同一回合内画面轮次标签抖动/提前跳变不得把回合切到下一轮
        # （181739 L94/L95：同一个 4 号位回合被拆成第 2 轮和第 3 轮）。
        screen_round = context.get('round')
        if isinstance(screen_round, int) and screen_round > 0:
            if screen_round > self.round:
                self.round = screen_round
                self.round_seen = set()
        self._ctx['round'] = self.turn_round
        self._ctx['state'] = state
        if turn_role and turn_role != self.prev_turn:
            first = self.prev_turn is None
            if not isinstance(screen_round, int):
                if first:
                    self.round_first = turn_role
                elif turn_role == 'SELF':
                    self.round += 1
                    self.round_seen = set()
            previous_round = self.turn_round
            self.turn_round = self.round
            already = turn_role in self.round_seen
            self.round_seen.add(turn_role)
            self.prev_turn = turn_role
            self.phase_logged = None
            self._ctx['round'] = previous_round
            if not self.started:
                self.started = True
                # 新局开始：清掉上一阶段（选将/大厅）的武将名缓存。选将阶段的
                # 候选卡名曾泄漏进对局（极孔融被写成界典韦），必须以本局读取为准。
                self.names = {}
                # 每局开头写一条 header：同一次会话里连打多局时，两局不再混写。
                # 第一局保持既有「游戏开始」文案，第二局起显式标注局号。
                self.matches += 1
                text = ('游戏开始' if self.matches == 1
                        else f"游戏开始（本会话第{self.matches}局）")
                self._add(text, kind='TURN', tone='TURN', seconds=seconds)
            # 同一轮里同一座位只写一次回合开始；重复读数不重复刷屏。
            if not already:
                self._flush_draw(force=True)
                self.turn_started = now
                if self.open_turn and self.open_turn != turn_role:
                    # 上一回合的收尾阶段仍记在上一回合的轮次里。
                    self._ctx['round'] = previous_round
                    self._phase_row(self.open_turn, 'DISCARD', seconds)
                    self._phase_row(self.open_turn, 'FINISH', seconds)
                self._ctx['round'] = self.turn_round
                self.current_phase = 'PREPARE'
                self.observed_phase = 'PREPARE'
                self.phase_source = 'TURN_START'
                self.turn_phases = set()
                self._add(f"第{self.turn_round}轮 · "
                          f"{self._seat(turn_role, board)} 的回合开始",
                          kind='TURN', role=turn_role, tone='TURN',
                          seconds=seconds)
                # 一个回合的固定阶段先全部落下，没动作也能看到阶段骨架。
                for code in ('PREPARE', 'JUDGE', 'DRAW', 'PLAY'):
                    self._phase_row(turn_role, code, seconds)
                self.open_turn = turn_role
            self.last_turn_row = (turn_role, now)
            self._ctx['round'] = self.turn_round
        self._ctx['round'] = self.turn_round
        self._resolve_phase(frame, turn_role)
        # 本帧手牌减少的座位：公共牌找不到位置时，用它判断是谁打出的。
        drops = {}
        if self.prev_board:
            for role in ROLES:
                old = (self.prev_board.get(role) or {}).get('hand')
                new = (state.get(role) or {}).get('hand')
                if old is not None and new is not None and new < old:
                    drops[role] = old - new
                    self.last_drop[role] = now
        self._ctx['hand_drops'] = drops
        self._ctx['state'] = state
        if self._ctx['targets']:
            self.target_hint = (list(self._ctx['targets']), now)
        # 指向线/头像高亮历史：目标常在“牌已放下后 0.3~2s”才被点出来，
        # 保留最近 2.5s 的候选供唯一性核对。
        self.signal_history.append((now, list(self._ctx['target_lines'])))
        self.signal_history = [(when, lines) for when, lines in self.signal_history
                               if now - when <= 2.5]
        self._resolve_target_candidates(now)

        # 技能/转化识别：只用工牌面已确认的事实（技能徽标 OCR、提示文字、
        # 确定/取消、手牌选中、已选目标）。事件写成 SKILL_* 行，帧上挂
        # skill_prompt / skill_events / conversion_observation 供算法层使用。
        skill_row_mark = self.seq
        try:
            skill_view = self.skills.observe(frame, board=board, seconds=seconds)
            frame['skill_prompt'] = skill_view.get('prompt')
            conversion = skill_view.get('conversion')
            if conversion:
                frame['conversion_observation'] = conversion
            for event in skill_view.get('events') or ():
                self._skill_row(event, seconds)
            frame['skill_events'] = list(self.skills.events[-8:])
            frame['skill_window'] = skill_view.get('window')
            frame['prompt_observation'] = skill_view.get('prompt_observation')
            frame['skill_banner'] = skill_view.get('skill_banner')
        except Exception as error:  # 识别失败不影响既有牌局叙述
            frame['skill_events_error'] = str(error)

        # 1. public cards: action / response / reveal
        # 判定面板展示的结果牌也会出现在公共区；它是判定结果，不是出牌。
        panel = frame.get('judgment_panel') or {}
        result = panel.get('result_card') or {}
        judge_key = ((result.get('name'), result.get('suit'), result.get('rank'))
                     if result.get('name') else None)
        current_public = self._public_keys(frame)
        fresh = [card for card in (frame.get('public_cards') or ())
                 if isinstance(card, dict) and card.get('name')
                 and (card.get('name'), card.get('suit'), card.get('rank')) in
                 (current_public - self.prev_public)]
        self.prev_public = current_public
        panel_up = bool(panel)
        for card in fresh:
            key = (card.get('name'), card.get('suit'), card.get('rank'))
            if panel_up:
                # 判定框在场时，公共区出现的牌是判定结果，不是“使用”。
                # 记下来补全判定行，绝不进入出牌结算。
                self._remember_face(key, card, now)
                self.judge_card_fallback = card
                continue
            if judge_key is not None and key == judge_key:
                self._remember_face(key, card, now)
                continue
            if self._stale_face(key, card, now):
                continue
            self._remember_face(key, card, now)
            self._public_card(card, frame)

        # 2. own discards/responses from the clue ledger (faces included)
        for key, item in list(self.card_track.items()):
            if key in current_public:
                for other in (frame.get('public_cards') or ()):
                    if (isinstance(other, dict) and _center(other)
                            and (other.get('name'), other.get('suit'),
                                 other.get('rank')) == key):
                        item['center'] = _center(other)
                        history = item.setdefault('history', [])
                        if not history or history[-1] != item['center']:
                            history.append(item['center'])
                            del history[:-6]
                item['absent'] = None
            else:
                # 单帧漏检不算消失；停留 0.4 秒不再出现才按最后落点判定指向。
                if item.get('absent') is None:
                    item['absent'] = now
                elif now - item['absent'] >= 0.4:
                    self._resolve_tracked(item)
                    self.card_track.pop(key, None)
        self._flow_discards(flow)
        self._pool_update(frame)

        # 3. state deltas（仅已确认事实，见 _board_state）
        if self.prev_board:
            self._deltas(frame, state)
        # 没有差分基线时也要兜住阵亡（确认体力 0 即阵亡，不依赖伤害归因）。
        self._check_deaths(state)

        # 4. judgment panel（按画面上的面板开合判断，不按固定时长）
        panel = frame.get('judgment_panel')
        if panel:
            self.judge_absent = 0
            title = panel.get('title') or '判定'
            result = panel.get('result_card') or {}
            if not result.get('name') and self.judge_card_fallback:
                # 面板没直接读出结果牌时，用公共区那张判定结果牌补上。
                result = self.judge_card_fallback
            name = result.get('name')
            if name:
                key = (title, name)
                report = False
                if not self.judge_visible or self.judge_session is None:
                    report = True
                elif key != self.judge_session:
                    # 同一块面板上读数换成了另一张“牌名”：可能是快速连续判定，
                    # 也可能是单帧误读；要求连续两帧一致再叙述。
                    if self.judge_pending and self.judge_pending[0] == key:
                        self.judge_pending = (key, self.judge_pending[1] + 1)
                    else:
                        self.judge_pending = (key, 1)
                    report = self.judge_pending[1] >= 2
                else:
                    # 同一牌名只是花色/点数读数抖动，不算新判定。
                    self.judge_pending = None
                if report:
                    self._add(f"【判定】{title} → {_face(result)}", kind='JUDGMENT',
                              card=name, seconds=seconds)
                    self.judgment_hint = (title, now)
                    self.judge_session = key
                    self.judge_pending = None
                    if title in DELAYED_NAMES:
                        # 判定由谁执行，兵粮/乐的目标就是谁：用这次“最后出现的标记”回填。
                        victim = self._ctx.get('turn_role')
                        if victim in ROLES:
                            self._resolve_delayed_from_marker(title, victim)
            self.judge_visible = True
            self.prev_judgment = (title, name, result.get('suit'), result.get('rank'))
        else:
            # 单帧漏检不算结束；连续两帧看不到面板才开启下一次判定。
            self.judge_absent += 1
            if self.judge_absent >= 2:
                self.judge_visible = False
                self.judge_session = None
                self.judge_pending = None
                self.judge_card_fallback = None
                self.prev_judgment = None

        # 4. expire pending actions / 转移窗口
        self._expire_actions()
        self._expire_redirects()
        # 摸牌增量稳定后再写，避免同一阶段被拆成多行。
        self._flush_draw()
        # 技能窗口内由本帧确认的结果行（伤害/获得/失去/回复/阵亡）挂回技能事件。
        try:
            frame_rows = [row for row in self.rows
                          if (row.get('sequence') or 0) > skill_row_mark]
            for event in self.skills.attach_results(frame_rows, frame):
                self._skill_row(event, seconds)
        except Exception as error:
            frame['skill_result_error'] = str(error)
        frame['skill_events'] = list(self.skills.events[-8:])
        try:
            self._note_redirect_watch()
        except Exception as error:
            frame['redirect_error'] = str(error)

        self.prev_board = self._merge_prev(self.prev_board, state)
        if turn_role:
            self.last_actor = turn_role
        header = self._header(board, turn_role, self.current_phase or phase, seconds)
        settled = [{'sequence': (action.get('row') or {}).get('sequence'),
                    'card': action.get('name'), 'actor': action.get('actor'),
                    'target': action.get('target'),
                    'target_source': action.get('target_source'),
                    'target_frame': action.get('target_frame'),
                    'needs_target': bool(action.get('needs_target'))}
                   for action in self.actions
                   if action.get('needs_target') or action.get('target')]
        return {'header': header, 'rows': self.rows[-120:], 'revision': self.revision,
                'phase': {'code': self.observed_phase,
                          'source': self.phase_source},
                'round': self.turn_round,
                'revealed': self.revealed[-40:], 'window': self._window_view(),
                'actor': self.last_actor,
                'skill_moves': list(self.skill_moves[-20:]),
                'target_stats': {**self.target_stats,
                                 'reason': dict(self.target_stats.get('reason') or {})},
                'settled_actions': settled[-40:],
                'equipment': {role: dict(slots)
                              for role, slots in self.inferred_equipment.items()
                              if slots}}

    def _window_view(self):
        if not self.actions:
            return None
        action = self.actions[-1]
        return {'kind': action['kind'], 'name': action['name'],
                'actor': action['actor'], 'target': action['target'],
                'stage': action['stage'],
                'responders': list(action['responders']),
                'responded': sorted(action['responded']),
                'revealed_face': action.get('revealed_face')}

    def _resolve_phase(self, frame, turn_role):
        """按识别事实推进“观测阶段”：同一回合内只前进、不倒退。

        证据优先级：回合上下文的 current_phase（OCR/状态同步）→ 弃牌选择界面/
        弃牌提示 → 判定面板 → 摸牌动画 → 出牌阶段界面（含选目标/选牌/技能
        提示）。没有证据就沿用上一帧的观测阶段，不猜。
        """
        ctx = self._ctx
        extra = frame.get('ocr_extra') or {}
        prompt = ' '.join(str(extra.get(key) or '') for key in
                          ('play_prompt', 'center_prompt', 'center_title', 'prompt'))
        stage = ctx.get('stage')
        evidence = None
        source = None
        context_phase = ctx.get('phase')
        if context_phase in PHASE_INDEX:
            evidence, source = context_phase, 'TURN_CONTEXT'
        if stage == 'DISCARD_SELECTION' or '弃牌' in prompt:
            evidence, source = 'DISCARD', 'DISCARD_UI'
        elif stage == 'JUDGE' or frame.get('judgment_panel'):
            evidence, source = 'JUDGE', 'JUDGE_PANEL'
        elif frame.get('draw_motion'):
            evidence, source = 'DRAW', 'DRAW_ANIMATION'
        elif stage in ('PLAY', 'SELECT_TARGET', 'SELECT_CARD', 'SKILL_PROMPT',
                       'PROMPT_PANEL') and turn_role:
            evidence, source = 'PLAY', 'PLAY_UI'
        elif '准备阶段' in prompt:
            evidence, source = 'PREPARE', 'PROMPT_TEXT'
        elif '结束阶段' in prompt:
            evidence, source = 'FINISH', 'PROMPT_TEXT'
        if evidence is None:
            return
        if (self.open_turn and turn_role and turn_role == self.open_turn
                and self.observed_phase in PHASE_INDEX
                and PHASE_INDEX[evidence] < PHASE_INDEX[self.observed_phase]):
            # 同一回合阶段不得倒退；旧阶段的行已被 _add 的行级纠正为 PLAY。
            return
        if evidence != self.observed_phase:
            self.observed_phase = evidence
            self.phase_source = source
        elif self.phase_source is None:
            self.phase_source = source

    def _header(self, board, turn_role, phase, seconds):
        prefix = f"第{self.round}轮 · " if self.round_first else ''
        if turn_role:
            text = f"{prefix}当前回合：{self._seat(turn_role, board)}"
            shown = self.observed_phase or phase
            if shown in PHASE_ZH:
                text += f" · {PHASE_ZH[shown]}"
        elif self.last_actor:
            text = f"{prefix}最近行动：{self._seat(self.last_actor, board)}"
        else:
            text = '等待回合信息'
        # 把“已接入什么”写进局势头：世界模型同步状态 + 在场武将技能。
        notes = []
        if self._ctx.get('world_ready'):
            notes.append('世界模型已同步')
        skills = self._ctx.get('skills')
        if skills:
            names = []
            for role_names in skills.describe().values():
                for name in role_names:
                    if name not in names:
                        names.append(name)
            if names:
                notes.append('技能：' + '、'.join(names))
        if notes:
            text += '\n' + ' · '.join(notes)
        return text

    # ---- card handling -------------------------------------------------
    def _nearest(self, card):
        center = _center(card)
        if center is None:
            return None
        board = self._ctx['board']
        best = best_distance = None
        for role in ROLES:
            point = (board.get(role) or {}).get('target')
            if not (isinstance(point, (list, tuple)) and len(point) == 2):
                continue
            distance = ((center[0] - float(point[0])) ** 2
                        + (center[1] - float(point[1])) ** 2) ** .5
            if best_distance is None or distance < best_distance:
                best, best_distance = role, distance
        return best

    def _bearer(self, card, action=None):
        """这张牌是谁打出的：位置 → 本帧手牌减少 → 未响应目标 → 最近减少者。

        返回 (座位, 是否为推断)。只要有牌就一定有人出，最后按最近座位兜底，
        但会标记“推断”，不再写“有人”。
        """
        ctx = self._ctx
        owner = _position_owner(_center(card), ctx['board'])
        if owner:
            return owner, False
        actor = (action or {}).get('actor')
        drops = [role for role in (ctx.get('hand_drops') or {}) if role != actor]
        if len(drops) == 1:
            return drops[0], False
        if action is not None:
            expected = self._expected_responder(action)
            if expected:
                return expected, False
        if drops:
            return drops[0], True
        recent = [(when, role) for role, when in self.last_drop.items()
                  if ctx['now'] - when <= 2.0 and role != actor]
        if recent:
            return max(recent)[1], True
        return self._nearest(card), True

    def _anchor_owner(self, point, limit):
        """点 → 最近的已确认头像锚点（仅在 limit 内，唯一才返回）。"""
        if not (isinstance(point, (list, tuple)) and len(point) == 2):
            return None
        board = self._ctx['board']
        best = best_distance = None
        tied = False
        for role in ROLES:
            anchor = (board.get(role) or {}).get('target')
            if not (isinstance(anchor, (list, tuple)) and len(anchor) == 2):
                continue
            distance = ((point[0] - float(anchor[0])) ** 2
                        + (point[1] - float(anchor[1])) ** 2) ** .5
            if best_distance is None or distance < best_distance:
                best, best_distance, tied = role, distance, False
            elif abs(distance - best_distance) <= 30:
                tied = True
        if best is None or best_distance > limit or tied:
            return None
        return best

    def _resolve_tracked(self, item):
        """牌消失时用“最后停留位置”补目标（落点证据）。

        * 延时锦囊：落点即判定区所在座位（原有行为）。
        * 杀/决斗/火攻/顺手牵羊：牌从中央飞向目标，最后几帧位置稳定指向
          同一座位、距离锚点足够近、且不是出牌者自己时，才回填；否则保持
          待确认。只在同一目标反复出现时采纳，避免把飞行中段的方向误当目标。
        """
        action = item.get('action')
        center = item.get('center')
        if (action is None or center is None or action.get('done')
                or action.get('target') is not None):
            return
        kind = action.get('kind')
        if kind == 'DELAYED':
            best = self._anchor_owner(center, limit=180)
            if best is None or best == action['actor']:
                return
            self._backfill_target(action, best, inferred=True)
            return
        if kind not in ('ATTACK', 'STEAL', 'FIRE', 'DUEL'):
            return
        history = [point for point in (item.get('history') or ()) if point]
        if len(history) < 2:
            return
        tail = history[-3:]
        votes = {}
        for point in tail:
            owner = self._anchor_owner(point, limit=80)
            if owner is None or owner == action['actor']:
                continue
            votes[owner] = votes.get(owner, 0) + 1
        if len(votes) != 1:
            return
        role = next(iter(votes))
        if votes[role] < max(2, len(tail) - 1):
            return
        if self._anchor_owner(center, limit=80) != role:
            return
        self._backfill_target(action, role, inferred=True, source='CARD_LANDING')

    def _phase_row(self, role, code, seconds):
        """写一条阶段行；同一回合同一阶段只写一次。"""
        if code in self.turn_phases:
            return
        self.turn_phases.add(code)
        self.current_phase = code
        label = PHASE_ZH.get(code, code)
        if code == 'JUDGE':
            confirmed = ((self._ctx.get('state') or {}).get(role) or {}).get('judge') or {}
            inferred = self.inferred_judge.get(role) or {}
            # 判定区徽标可能读不到（181739 全程 0 帧判定面板）；这时用“公共牌
            # 打出延时锦囊的落点”补出“有判定牌”，并明确标注推断。
            names = list(confirmed)
            for name in inferred:
                if name not in confirmed:
                    names.append(name)
            if names:
                label += '（有判定牌'
                if inferred and not confirmed:
                    label += '：' + '、'.join(names) + '｜推断'
                label += '）'
            else:
                label += '（无判定牌）'
        self._add(f"{self._seat(role, self._ctx['board'])} · {label}",
                  kind='PHASE', role=role, tone='MUTED', seconds=seconds,
                  phase=code)
        if code == 'JUDGE' and self.inferred_judge.get(role) \
                and not ((self._ctx.get('state') or {}).get(role) or {}).get('judge'):
            # 面板没给结果时，也要留下一条“判定记录”，并说明结果未观察到，
            # 不能凭推断写判定牌名或判定结果。
            self._add(
                f"{self._seat(role, self._ctx['board'])} 判定区（推断）有"
                + '、'.join(f"【{name}】" for name in self.inferred_judge[role])
                + '；判定结果未观察到',
                kind='JUDGE', role=role, tone='WARN', seconds=seconds)

    def _tag(self, role, guessed):
        seat = self._seat(role, self._ctx['board'])
        return f"{seat}（推断）" if guessed else seat

    def _anchor_role(self, point):
        """画面坐标最接近哪个座位的头像锚点（超出 120px 视为无归属）。"""
        if not point:
            return None
        best = None
        for role in ROLES:
            anchor = (self._ctx['board'].get(role) or {}).get('target')
            if not (isinstance(anchor, (list, tuple)) and len(anchor) == 2):
                continue
            distance = ((point[0] - float(anchor[0])) ** 2
                        + (point[1] - float(anchor[1])) ** 2) ** .5
            if distance <= 120 and (best is None or distance < best[0]):
                best = (distance, role)
        return best[1] if best else None

    def _line_target(self, actor, card):
        """由指向线判断这张牌指向谁：一端连牌/本座位，另一端是目标。"""
        lines = self._ctx.get('target_lines') or ()
        if not lines:
            return None
        center = _center(card)
        best = None
        for line in lines:
            ends = (line.get('from'), line.get('to'))
            if not all(isinstance(point, (list, tuple)) and len(point) == 2
                       for point in ends):
                continue
            roles = (self._anchor_role(ends[0]), self._anchor_role(ends[1]))
            if center is None:
                continue
            # 线从打出的牌出发：另一端落在谁的锚点上，目标就是谁。
            for near, far, role in ((ends[0], ends[1], roles[1]),
                                    (ends[1], ends[0], roles[0])):
                if role is None or role == actor:
                    continue
                cost = ((near[0] - center[0]) ** 2
                        + (near[1] - center[1]) ** 2) ** .5
                if cost <= 140 and (best is None or cost < best[0]):
                    best = (cost, role)
        return best[1] if best else None

    # ---- 目标证据：唯一性核对 / 原因码 / 回填 ---------------------------
    @staticmethod
    def _target_required(name, kind):
        """这张牌在规则上是否需要“另一个座位”作目标。

        AOE/全场锦囊、装备、重铸/自标牌（桃/酒/无中生有/铁索/闪电）都不需要
        目标：它们即使没有目标也不算“缺目标”，更不该写“目标待确认”。
        """
        if kind not in TARGET_KINDS:
            return False
        if name in SELF_TARGET_OK:
            return False
        return True

    def _line_target_role(self, action, line):
        """单条指向线 → 唯一目标座位；端点不满足布局/归属时返回 None。"""
        center = action.get('card_center')
        ends = (line.get('from'), line.get('to'))
        if center is None or not all(
                isinstance(point, (list, tuple)) and len(point) == 2
                for point in ends):
            return None
        for near, far in (ends, ends[::-1]):
            cost = ((near[0] - center[0]) ** 2 + (near[1] - center[1]) ** 2) ** .5
            if cost > 150:
                continue
            role = self._anchor_role(far)
            if role is not None and role != action.get('actor'):
                return role
        return None

    def _resolve_target_candidates(self, now):
        """窗口内收集“指向线/头像高亮”候选；只记录候选，不单独据此定目标。

        实测该客户端的目标线主要出现在“牌已放下、正在点目标”的后续帧，且
        单条线的归属精度不足以单独回填（误回填风险高）。因此这里只维护
        action['candidates'] 供原因码与“后续证据一致性”核对。
        """
        for action in self.actions:
            if action.get('target') is not None or not action.get('needs_target'):
                continue
            if now - action['since'] > 2.5:
                continue
            roles = set()
            for _when, lines in self.signal_history:
                for line in lines or ():
                    if not isinstance(line, dict):
                        continue
                    if line.get('kind') == 'RING':
                        seat = line.get('seat')
                        if seat in ROLES and seat != action.get('actor'):
                            roles.add(seat)
                        continue
                    role = self._line_target_role(action, line)
                    if role:
                        roles.add(role)
            if roles:
                action.setdefault('candidates', set()).update(roles)
                if len(roles) > 1:
                    action['target_reason'] = 'AMBIGUOUS'
                elif not action.get('target_reason') or action['target_reason'] == 'NO_SIGNAL_YET':
                    action['target_reason'] = 'UNIQUE_CANDIDATE_UNVERIFIED'

    def _backfill_from_hand_loss(self, role):
        """“某座位失去手牌”是 顺手牵羊/过河拆桥 目标的可核实证据。

        只回填仍未定目标、且是别人使用的那张 STEAL 行动；多张同时待定时不猜。
        """
        now = self._ctx['now']
        pending = [action for action in self.actions
                   if action.get('kind') == 'STEAL'
                   and action.get('target') is None
                   and action.get('actor') != role
                   and now - action.get('since', 0.0) <= 20.0]
        if len(pending) != 1:
            return
        if role not in self._ctx['alive'] or not self._ctx['alive'].get(role, True):
            return
        self._backfill_target(pending[0], role, source='HAND_LOSS')

    def _public_card(self, card, frame):
        name = card.get('name')
        ctx = self._ctx
        board = ctx['board']
        if name == '无懈可击':
            self._nullification(card)
            return
        if self.pool is not None:
            # 五谷丰登结算期间，场上出现的牌是亮出的牌堆牌；
            # 其他人只能“获得”或“打出无懈可击”。
            self._pool_show(card)
            return
        action = self._match_action(name)
        if action is not None:
            owner = _position_owner(_center(card), board)
            self._respond(action, card, owner)
            return
        # 展示/选牌类大遮挡（火攻确认、五谷/明牌选择）：这些阶段不能“使用”
        # 新牌，顶部出现的牌是亮出/被展示的牌，不是出牌。
        if ctx['stage'] in ('CARD_PICK', 'SKILL_PROMPT'):
            label = '火攻确认' if ctx['stage'] == 'SKILL_PROMPT' else '选牌'
            owner = _position_owner(_center(card), board)
            who = self._seat(owner, board) if owner else None
            text = (f"{who} 亮出【{_face(card)}】（{label}）"
                    if who else f"亮出【{_face(card)}】（{label}）")
            row = self._add(text, kind='SHOW', role=owner, card=name, face=_face(card),
                            seconds=ctx['seconds'], tone='REVEAL')
            if ctx['stage'] == 'SKILL_PROMPT':
                # 火攻的目标在选择阶段可能读不到指向；被亮牌的人就是目标。
                fire = next((a for a in self.actions
                             if a.get('kind') == 'FIRE' and a.get('target') is None), None)
                if fire is not None and owner in ROLES:
                    fire['reveal_row'] = row
                    fire['revealed_face'] = _face(card)
                    self._backfill_target(fire, owner)
            return
        owner = _position_owner(_center(card), board)
        # 出牌阶段的行动者以已确认的回合座位为准；牌面位置可能是飞向目标
        # 的动画，只在回合未知时兜底。装备牌不会飞向目标，位置更可靠。
        if _kind(_rule(name), name) == 'EQUIP':
            actor = owner or ctx['turn_role'] or self.last_actor
        else:
            actor = ctx['turn_role'] or owner or self.last_actor
        if ctx['phase'] == 'DISCARD' and (ctx['turn_role'] or owner):
            role = ctx['turn_role'] or owner
            who = self._seat(role, board)
            if not self._consume_face(card):
                self._note_discard(role)
                return
            row = self._add(f"{who} 弃置【{_face(card)}】", kind='DISCARD',
                            role=role, card=name, face=_face(card),
                            seconds=ctx['seconds'], tone='MUTED')
            self._bind_face(card, row)
            self._note_discard(role)
            return
        steal = next((item for item in reversed(self.actions)
                      if item['kind'] == 'STEAL' and not item.get('done')
                      and item.get('target') in (None, owner)
                      and owner is not None and owner != item['actor']), None)
        if steal is not None:
            self._steal_text(steal, owner, _entry(card))
            return
        if name in ('闪',):
            if not self._consume_face(card):
                return
            responder, guessed = self._bearer(card)
            who = self._tag(responder, guessed) if responder else '未知座位'
            row = self._add(f"{who} 打出【{_face(card)}】（无对应结算，待确认）",
                            kind='RESPONSE', role=responder, card=name, face=_face(card),
                            seconds=ctx['seconds'], tone='MUTED')
            self._bind_face(card, row)
            return
        if name == '桃':
            rescuer = owner or ('SELF' if '桃' in ctx['requested'] else None) or actor
            guessed = False
            if rescuer is None:
                rescuer, guessed = self._bearer(card)
            who = self._tag(rescuer, guessed) if rescuer else '未知座位'
            self._add(f"{who} 使用【{_face(card)}】", kind='HEAL', role=rescuer,
                      card=name, face=_face(card), seconds=ctx['seconds'],
                      tone='GOOD')
            self.heal_hint_until = ctx['now'] + 10.0
            self.heal_credits.append({'role': rescuer, 'amount': 1,
                                      'phase': ctx['phase'],
                                      'until': ctx['now'] + 10.0,
                                      'consumed': False})
            return
        if actor is None:
            actor, _guessed = self._bearer(card)
        if actor is None:
            self._add(f"场上出现【{_face(card)}】（没有任何座位能对应这张牌）",
                      kind='CARD', card=name, seconds=ctx['seconds'],
                      tone='MUTED')
            return
        if ctx['phase'] == 'DRAW':
            self._add(f"{self._seat(actor, board)} 亮出【{_face(card)}】（摸牌阶段）",
                      kind='SHOW', role=actor, card=name, face=_face(card),
                      seconds=ctx['seconds'], tone='MUTED')
            return
        self._start_action(card, actor, frame)

    def _flow_discards(self, flow):
        """Own hand discards/responses come from the clue ledger, not the
        public table reader; the ledger still carries the exact card face."""
        if not flow:
            return
        ctx = self._ctx
        cursor = self.flow_cursor
        for row in flow.get('transitions') or ():
            sequence = row.get('sequence') or 0
            if sequence <= cursor:
                continue
            cursor = sequence
            verb = FLOW_DISCARD_VERB.get(row.get('clue'))
            if verb is None:
                continue
            card = row.get('card') or {}
            name = card.get('name')
            if not name:
                continue
            key = (name, card.get('suit'), card.get('rank'))
            if self._stale_face(key, card, ctx['now']):
                continue
            self._remember_face(key, card, ctx['now'])
            role = row.get('owner') if row.get('owner') in ROLES else None
            if verb == '弃置' and row.get('clue') == 'DISCARD_PHASE' and role:
                # 弃牌阶段的弃置先落阶段行，牌才不会挂在出牌阶段。
                self._phase_row(role, 'DISCARD', ctx['seconds'])
            if not self._consume_face(card):
                continue
            who = self._seat(role, ctx['board']) if role else '某座位'
            added = self._add(f"{who} {verb}【{_face(card)}】",
                              kind='DISCARD' if verb == '弃置' else 'RESPONSE',
                              role=role, card=name, face=_face(card),
                              seconds=ctx['seconds'], tone='MUTED')
            self._bind_face(card, added)
            if verb == '弃置':
                self._note_discard(role)
        self.flow_cursor = cursor

    def _match_action(self, name):
        for action in reversed(self.actions):
            if action.get('nullified') or action.get('done'):
                continue
            if action['kind'] == 'FIRE' and action['stage'] == 'AWAIT_REVEAL':
                return action
            if name in (action.get('response_cards') or ()):
                return action
        return None

    def _phase_verb(self, actor):
        """使用 / 打出 / 弃置 / 亮出 由当前阶段与行动者决定。"""
        ctx = self._ctx
        if ctx['phase'] == 'DISCARD':
            return '弃置'
        if ctx['phase'] == 'DRAW':
            return '亮出'
        if ctx['turn_role'] and actor != ctx['turn_role']:
            return '打出'
        return '使用'

    def _pool_show(self, card):
        ctx = self._ctx
        name = card.get('name')
        key = (name, card.get('suit'), card.get('rank'))
        entry = self.pool['visible'].get(key)
        if entry is not None:
            entry['last'] = ctx['now']
            return
        self.pool['visible'][key] = {'name': name, 'suit': card.get('suit'),
                                     'rank': card.get('rank'), 'last': ctx['now']}
        self._add(f"亮出【{_face(card)}】（五谷丰登）", kind='SHOW',
                  card=name, face=_face(card), seconds=ctx['seconds'],
                  tone='MUTED')

    def _pool_update(self, frame):
        pool = self.pool
        if pool is None:
            return
        now = self._ctx['now']
        current = {(card.get('name'), card.get('suit'), card.get('rank'))
                   for card in (frame.get('public_cards') or ())
                   if isinstance(card, dict) and card.get('name')}
        for key, entry in list(pool['visible'].items()):
            if key in current:
                entry['last'] = now
            elif now - entry['last'] > 0.8:
                pool['gone'].append((entry['name'], entry['suit'], entry['rank']))
                pool['visible'].pop(key, None)
        if pool['visible'] or pool['gone']:
            pool['last_seen'] = now
        finished = (not pool['visible']
                    and (pool['gone'] or pool['gained']))
        if (now - pool['since'] > 15.0
                or len(pool['gained']) >= pool['expected']
                or finished
                or now - pool['last_seen'] > 4.0):
            for entry in pool['visible'].values():
                self._add(
                    f"弃置剩余【{_entry_face((entry['name'], entry['suit'], entry['rank']))}】"
                    f"（五谷丰登）", kind='DISCARD', card=entry['name'],
                    seconds=self._ctx['seconds'], tone='MUTED')
            self.pool = None

    def _start_action(self, card, actor, frame):
        """按世界模型的牌规则建立行动，并做合法性校验。"""
        ctx = self._ctx
        board = ctx['board']
        name = card.get('name')
        rule = _rule(name)
        kind = _kind(rule, name)
        needs = self._target_required(name, kind)
        targets = list(ctx['targets'])
        hint_targets, hint_at = self.target_hint
        if not targets and hint_targets and ctx['now'] - hint_at <= 2.5:
            # 目标环/选目标常常比公共牌早 0.5~2.5s 出现；窗口过窄会漏掉。
            targets = list(hint_targets)
        if not targets and needs:
            # 画面上的指向线比“牌飞向谁”的动画更直接：线的一端连着刚打出
            # 的牌（或本座位），另一端就是目标。
            line_target = self._line_target(actor, card)
            if line_target:
                targets = [line_target]
        if kind == 'AOE':
            targets = []
        if name == '闪电' and actor is not None:
            # 闪电按规则进入“使用者自己的判定区”，这是牌规则而非画面猜测。
            targets = [actor]
        if name in SELF_DEFAULT_TARGET and actor is not None and not targets:
            # 酒/无中生有按规则默认对自己；这是牌规则，不是画面推断。
            targets = [actor]
        target = targets[0] if targets else None
        if target is not None and target == actor and name not in SELF_TARGET_OK:
            # 牌规则不允许对自己使用：目标一定是读错/推错了。
            targets = [role for role in targets if role != actor]
            target = targets[0] if targets else None
            self.target_rejected_self += 1
        if not self._consume_face(card):
            return
        face = _face(card)
        who = self._seat(actor, board)
        problems, fatal = self._validate(card, actor, targets)
        target_part = (f" 对 {self._seat(target, board)}" if target else '')
        verb = self._phase_verb(actor)
        # 祸首：其他角色使用【南蛮入侵】造成伤害时，拥有者成为伤害来源。
        huoshou = None
        huoshou_skill = None
        if name == '南蛮入侵':
            huoshou = self._skill_role('HUOSHOU', exclude=(actor,))
            if huoshou:
                huoshou_skill = self._skill_name(huoshou, 'HUOSHOU')
        if kind == 'EQUIP':
            text = f"{who} 装备【{face}】"
        elif kind == 'AOE':
            text = f"{who} {verb}【{face}】（对所有其他角色）"
            if huoshou:
                text += f"（{huoshou_skill}：伤害来源 {self._seat(huoshou, board)}）"
        elif kind == 'BORROW' and len(targets) == 2:
            text = (f"{who} 对 {self._seat(targets[0], board)}、"
                    f"{self._seat(targets[1], board)} {verb}【{face}】")
        elif name == '铁索连环' and targets:
            text = (f"{who} {verb}【{face}】令 "
                    + '、'.join(self._seat(role, board) for role in targets)
                    + ' 进入连环状态')
        elif name == '闪电':
            # 闪电按规则进入使用者自己的判定区，不写“对 自己 使用”。
            text = f"{who} {verb}【{face}】（进入自己判定区）"
        elif name == '铁索连环':
            text = f"{who} {verb}【{face}】（连环/重铸待确认）"
        elif target and target == actor and name in SELF_TARGET_OK:
            # 酒/无中生有/桃按规则默认对自己，不写“对 2号位·自己 使用”。
            text = f"{who} {verb}【{face}】（对自己）"
        elif target:
            text = f"{who}{target_part} {verb}【{face}】"
        elif needs:
            text = f"{who} {verb}【{face}】（目标待确认）"
        else:
            text = f"{who} {verb}【{face}】"
        if problems:
            text += f"（世界模型校验：{'；'.join(problems)}）"
            if fatal:
                self._add(text, role=actor, target=target, card=name, face=face,
                          kind='INVALID', seconds=ctx['seconds'], tone='WARN')
                return
        row = self._add(text, role=actor, target=target, card=name, face=face,
                        kind=kind if kind != 'TRICK' else 'ACTION',
                        seconds=ctx['seconds'],
                        tone='WARN' if problems else
                        ('EQUIP' if kind == 'EQUIP' else 'ACTION'))
        # 目标证据与原因码落在结构化字段上：日志文本保持追加写不可改，
        # 消费方用 target/target_source/target_reason 合并后续“更正”行。
        row['target_source'] = 'VISIBLE_SELECTION' if target else None
        row['target_frame'] = ctx.get('frame_number') if target else None
        row['target_reason'] = None if target else 'NO_SIGNAL_YET'
        # 结构化字段别名（target/source/evidence_frame/reason）保持同步。
        row['source'] = row['target_source']
        row['reason'] = row['target_reason']
        row['evidence_frame'] = ctx.get('frame_number')
        self.target_stats['actions'] += 1
        if target:
            self.target_stats['at_creation'] += 1
        self._bind_face(card, row)
        if name == '铁索连环' and targets:
            # 画面确认“令 X、Y 进入连环状态”：记录横置座位供属性伤害传导识别。
            self.chained.update(role for role in targets if role in ROLES)
        if kind == 'DELAYED':
            self._infer_judge(target, card, actor)
        if kind == 'EQUIP':
            self.equip_seen[name] = ctx['now']
            slot = _slot_of(name)
            if slot:
                # 公共牌读到了花色点数：即使状态区没有识别出这一行，
                # 这张装备也一定进入了该座位的对应槽位（线索落位）。
                self.inferred_equipment.setdefault(actor, {})[slot] = {
                    'name': name, 'suit': card.get('suit'),
                    'rank': card.get('rank'), 'source': 'PUBLIC_PLAY'}
        if name == '桃园结义':
            self.heal_hint_until = ctx['now'] + 10.0
            for role in ROLES:
                if self._ctx['alive'].get(role, True):
                    self.heal_credits.append({'role': role, 'amount': 1,
                                              'phase': ctx['phase'],
                                              'until': ctx['now'] + 10.0,
                                              'consumed': False})
        response_cards = list(((rule or {}).get('response') or {}).get('card_names') or ())
        action = {'kind': kind, 'name': name, 'face': face,
                  'suit': card.get('suit'), 'rank': card.get('rank'),
                  'category': (rule or {}).get('category'),
                  'actor': actor, 'targets': targets, 'target': target,
                  'needs_target': needs,
                  'target_source': 'VISIBLE_SELECTION' if target else None,
                  'target_frame': ctx.get('frame_number') if target else None,
                  'card_center': _center(card),
                  'created_frame': ctx.get('frame_number'),
                  'response_cards': response_cards, 'responders': [],
                  'responded': set(), 'alternating': bool(
                      ((rule or {}).get('response') or {}).get('alternating')),
                  'duel_turn': None, 'stage': 'AWAIT_RESPONSE',
                  'phase': ctx['phase'],
                  'since': ctx['now'], 'row': row, 'response_rows': [],
                  'reveal_row': None, 'revealed_face': None, 'nullified': False,
                  # 无懈窗口：单体锦囊先无懈再进入展示/选牌；AOE 按目标逐个无懈。
                  'nullification_scope': ((rule or {}).get('nullification') or {}).get('scope'),
                  'nullified_targets': set(),
                  'damage_source': huoshou,
                  'damage_source_name': ((board.get(huoshou) or {}).get('general_name')
                                         if huoshou else None),
                  'damage_source_skill': huoshou_skill,
                  'victim': targets[1] if len(targets) > 1 else None,
                  'amount': _damage_nature(rule, name)[0],
                  'nature': _damage_nature(rule, name)[1]}
        if kind == 'FIRE':
            action['stage'] = 'AWAIT_REVEAL'
            action['response_cards'] = []
            action['responders'] = [target] if target else []
        else:
            action['responders'] = self._responders(action, rule)
            if action['alternating']:
                action['duel_turn'] = target
            if (kind == 'BORROW' and action.get('target') is None
                    and action.get('weapon_holder')):
                self._backfill_target(action, action['weapon_holder'])
        self.actions.append(action)
        if action['target'] is None and kind in (
                'DELAYED', 'ATTACK', 'STEAL', 'FIRE', 'DUEL'):
            # 牌从中央飞向目标：记录中心轨迹，消失时按最后落点回填（证据）。
            self.card_track[(name, card.get('suit'), card.get('rank'))] = {
                'action': action, 'center': _center(card), 'absent': None,
                'history': [_center(card)]}
            # 兵粮/乐/闪电：目标等判定区徽标（最后出现的标记）回填。
            self.unresolved_delayed[(name, action.get('actor'))] = action
        if len(self.actions) > 8:
            self.actions.pop(0)
        if name == '五谷丰登':
            # 亮出牌堆顶的牌供所有人选择；其他人只能获得或打出无懈。
            self.pool = {'since': ctx['now'], 'visible': {}, 'gone': [],
                         'gained': set(), 'last_seen': ctx['now'],
                         'expected': max(1, sum(
                             1 for role in ROLES
                             if ctx['alive'].get(role, True)))}
        self._skill_transfer(card, actor, name)

    def _skill_transfer(self, card, actor, name):
        """把规则明确的技能牌位变化记下来，供记牌器同步。

        巨象（祝融/谋祝融/界祝融）：其他角色使用的【南蛮入侵】结算结束后，
        这张实体南蛮归拥有巨象的角色，而不是停在弃牌堆。
        祸首（孟获/谋孟获）：打出的【南蛮入侵】可能是弃杀/闪生成的虚拟牌，
        也可能来自弃牌堆；看不到实体牌离手时只能标注可能，不能当普通南蛮扣减。
        """
        if name != '南蛮入侵':
            return
        ctx = self._ctx
        board = ctx['board']
        if self._has_skill(actor, 'HUOSHOU'):
            skill = self._skill_name(actor, 'HUOSHOU')
            self._add(
                f"（{skill}：{self._seat(actor, board)} 的【南蛮入侵】可能是弃杀/闪"
                f"生成的虚拟牌或取自弃牌堆，不按实体南蛮扣减）",
                kind='SKILL', role=actor, card=name, seconds=ctx['seconds'],
                tone='WARN')
        for role in ROLES:
            if role == actor or not self._has_skill(role, 'JUXIANG'):
                continue
            if not ctx['alive'].get(role, True):
                continue
            skill = self._skill_name(role, 'JUXIANG')
            self.skill_moves.append({'card': name, 'suit': card.get('suit'),
                                     'rank': card.get('rank'), 'to': role,
                                     'skill': skill})
            if len(self.skill_moves) > 40:
                self.skill_moves.pop(0)
            self._add(
                f"（{skill}：这张【{_face(card)}】结算后归 "
                f"{self._seat(role, board)}）", kind='SKILL', role=role,
                card=name, seconds=ctx['seconds'], tone='REVEAL')

    def _responders(self, action, rule):
        alive = self._ctx['alive']
        response_actor = ((rule or {}).get('response') or {}).get('actor')
        if response_actor == 'EFFECT_TARGET':
            if action['kind'] == 'AOE':
                return self._aoe_order(action['actor'])
            return [action['target']] if action['target'] else []
        if response_actor == 'WEAPON_HOLDER_AND_SLASH_USER':
            holder = action['targets'][0] if action['targets'] else action.get('target')
            if holder is None:
                # 借刀杀人没读到目标时，用“唯一持有武器的人”补上。
                state = self._ctx.get('state') or {}
                holders = [role for role in ROLES
                           if role != action['actor'] and alive.get(role, True)
                           and 'weapon' in ((state.get(role) or {}).get('equip') or {})]
                if len(holders) == 1:
                    holder = holders[0]
            action['weapon_holder'] = holder
            return [holder] if holder and alive.get(holder, True) else []
        return []

    def _aoe_order(self, actor):
        ctx = self._ctx
        order = list(ctx['turn_order'])
        if len(order) != 4 or set(order) != set(ROLES):
            order = sorted(ROLES, key=lambda role: SEAT_NUMBER[role])
        if actor not in order:
            return [role for role in order if role != actor
                    and ctx['alive'].get(role, True)]
        index = order.index(actor)
        return [order[(index + step) % 4] for step in (1, 2, 3)
                if ctx['alive'].get(order[(index + step) % 4], True)]

    def _expected_responder(self, action):
        if action['kind'] == 'FIRE' and action['stage'] == 'AWAIT_REVEAL':
            return action['target']
        if action.get('alternating'):
            return action.get('duel_turn')
        for role in action.get('responders') or ():
            if (role not in action['responded']
                    and role not in action.get('nullified_targets', ())):
                return role
        return None

    def _respond(self, action, card, owner):
        ctx = self._ctx
        board = ctx['board']
        name = card.get('name')
        face = _face(card)
        if not self._consume_face(card):
            # 同一实体牌最多被打出一次；重复读数不进结算链，也不占响应名额。
            return
        responder = owner or self._expected_responder(action)
        if responder is None:
            responder, guessed = self._bearer(card, action)
        else:
            guessed = False
        if (action['kind'] == 'FIRE' and action['stage'] == 'AWAIT_REVEAL'
                and action.get('target') is None
                and responder == action.get('actor')):
            # 火攻的目标未确认时，“被亮牌者”不能是使用者自己。
            responder, guessed = None, False
        actor_seat = self._seat(action['actor'], board)
        if action['kind'] == 'FIRE' and action['stage'] == 'AWAIT_REVEAL':
            who = self._tag(responder, guessed) if responder else None
            text = (f"{who} 展示【{face}】响应 {actor_seat} 的【{action['face']}】"
                    if who else f"展示【{face}】（展示者待确认）")
            row = self._add(text, role=responder, card=name, face=face,
                            kind='REVEAL', seconds=ctx['seconds'], tone='REVEAL')
            self._bind_face(card, row)
            action['stage'] = 'AWAIT_DISCARD'
            action['revealed_face'] = face
            action['reveal_row'] = row
            if responder:
                if action.get('target') is None:
                    self._backfill_target(action, responder, source='REVEAL')
                self.revealed.append({'owner': responder,
                                      'seat': self._seat(responder, board),
                                      'name': name, 'suit': card.get('suit'),
                                      'rank': card.get('rank')})
                self.revealed = self.revealed[-40:]
            return
        who = self._tag(responder, guessed) if responder else '未知座位'
        text = f"{who} 打出【{face}】响应 {actor_seat} 的【{action['face']}】"
        row = self._add(text, role=responder, card=name, face=face,
                        kind='RESPONSE', seconds=ctx['seconds'], tone='MUTED')
        self._bind_face(card, row)
        action['response_rows'].append(row)
        if responder:
            action['responded'].add(responder)
            if (action['kind'] in ('ATTACK', 'DUEL')
                    and action.get('target') is None and responder != action['actor']):
                # 杀的响应者就是目标；这是比落点/高亮更硬的证据。
                self._backfill_target(action, responder, source='RESPONDER')
            elif (action['kind'] == 'ATTACK'
                  and action.get('target') is not None
                  and responder != action.get('target')
                  and action.get('target_source') not in ('VISIBLE_SELECTION',
                                                          'RESPONDER')):
                # 之前按落点/高亮推断的目标与“谁打出闪”冲突：响应者证据优先。
                self._backfill_target(action, responder, source='RESPONDER')
            if action.get('alternating'):
                action['duel_turn'] = (action['actor']
                                       if responder == action.get('target')
                                       else action.get('target'))
            if action['kind'] == 'BORROW':
                if action.get('weapon_holder') is None:
                    action['weapon_holder'] = responder
                if responder == action.get('weapon_holder') and action.get('target') is None:
                    # 借刀杀人的第一目标=被借刀者（持武器者），由“谁打出杀”确认。
                    self._backfill_target(action, responder, source='BORROW_RESPONDER')
            if (action['kind'] == 'BORROW'
                    and responder == action.get('weapon_holder')):
                action['stage'] = 'BORROW_SLASH'
                action['response_cards'] = ['闪']
                action['responders'] = ([action['victim']]
                                        if action.get('victim') else [])
                action['responded'] = set()

    def _nullification(self, card):
        ctx = self._ctx
        board = ctx['board']
        if not self._consume_face(card):
            return
        owner = _position_owner(_center(card), board)
        if owner is None and '无懈可击' in ctx['requested']:
            owner = 'SELF'
        parent = next((action for action in reversed(self.actions)
                       if action.get('category') == '锦囊牌'
                       and not action.get('nullified')), None)
        guessed = False
        if owner is None:
            owner, guessed = self._bearer(card, parent)
        who = self._tag(owner, guessed) if owner else '未知座位'
        if parent is None:
            text = f"{who} 打出【{_face(card)}】"
        else:
            actor_seat = self._seat(parent['actor'], board)
            target = self._nullification_target(parent)
            multi = (parent['kind'] == 'AOE'
                     or parent.get('name') in ('五谷丰登', '桃园结义'))
            if multi:
                # AOE/全场锦囊按目标逐个结算：只让这一个目标的效果无效。
                if target is not None:
                    parent['nullified_targets'].add(target)
                    if parent.get('name') == '五谷丰登' and self.pool is not None:
                        self.pool['expected'] = max(1, self.pool['expected'] - 1)
                suffix = (f"（{self._seat(target, board)} 的效果被无效）"
                          if target is not None else '（目标待确认）')
                text = (f"{who} 打出【{_face(card)}】响应 {actor_seat} 的"
                        f"【{parent['face']}】{suffix}")
            else:
                parent['nullified'] = True
                text = (f"{who} 打出【{_face(card)}】响应 "
                        f"{actor_seat} 的【{parent['face']}】")
        self._add(text, role=owner, card='无懈可击', face=_face(card),
                  kind='RESPONSE', seconds=ctx['seconds'], tone='MUTED')

    def _nullification_target(self, action):
        ctx = self._ctx
        explicit = [role for role in (ctx['targets'] or ()) if role in ROLES]
        if len(explicit) == 1:
            return explicit[0]
        if action['kind'] == 'AOE':
            for role in action.get('responders') or ():
                if (role not in action['responded']
                        and role not in action.get('nullified_targets', ())):
                    return role
            return None
        return action.get('target')

    # ---- attribution ---------------------------------------------------
    # ---- 目标/伤害转移（流离 / 天香 / 铁索连环） ----------------------
    @staticmethod
    def _card_payload(card):
        if not card:
            return None
        return {'name': card.get('name'), 'suit': card.get('suit'),
                'rank': card.get('rank')}

    def _recent_skill_event(self, skill, actor=None, max_gap=None):
        """最近一次该技能的画面确认事件（按证据帧距离限窗，避免用旧提示）。"""
        frame_no = self._ctx.get('frame_number')
        limit = max_gap or REDIRECT_EVENT_WINDOW
        for event in reversed(self.skills.events[-60:]):
            if event.get('event') != SKILL_USE:
                continue
            if event.get('skill') != skill:
                continue
            if event.get('status') not in ('CONFIRMED', 'CANDIDATE'):
                continue
            if actor is not None and event.get('actor') not in (None, actor):
                continue
            event_frame = (event.get('evidence') or {}).get('frame')
            if isinstance(frame_no, int) and isinstance(event_frame, int):
                if frame_no - event_frame > limit:
                    continue
                if event_frame - frame_no > 3:
                    continue
            return event
        return None

    def _recent_cost_card(self, skill, actor=None):
        """该技能窗口里“选择中的牌”的第一张（已确认牌面）作为弃置材料。"""
        for event in reversed(self.skills.events[-60:]):
            if event.get('event') != SKILL_COST or event.get('skill') != skill:
                continue
            if actor is not None and event.get('actor') not in (None, actor):
                continue
            cards = (event.get('payload') or {}).get('cards') or []
            if cards:
                return cards[0]
        return None

    def _emit_redirect(self, skill, redirect, *, actor=None,
                       status='CONFIRMED', reason=None):
        frame_no = self._ctx.get('frame_number')
        redirect = dict(redirect)
        if reason and not redirect.get('reason'):
            redirect['reason'] = reason
        payload = {'redirect': redirect, 'status': status, 'frame': frame_no}
        event = self.skills.redirect(skill=skill, actor=actor, payload=payload,
                                     evidence={'frame': frame_no,
                                               'source': 'SCREEN',
                                               'sha256': self._ctx.get('source_sha256')})
        if event is None:
            return None
        if status == 'PENDING':
            self.redirect_stats['pending'] += 1
        else:
            self.redirect_stats['emitted'] += 1
        return self._skill_row(event, self._ctx.get('seconds'))

    def _detect_redirect(self, action, role):
        """『流离』把杀的目标从大乔转移给庞德：技能提示 + 转移后目标证据。"""
        if action is None or action.get('kind') != 'ATTACK':
            return None
        if action.get('name') not in SLASH:
            return None
        event = self._recent_skill_event('流离')
        if event is None or event.get('status') != 'CONFIRMED':
            return None
        activator = event.get('actor')
        if activator not in ROLES:
            return None
        original = action.get('target')
        from_role = original if original in ROLES else activator
        if from_role not in ROLES or from_role == role:
            return None
        if original in ROLES and original != from_role:
            return None
        cost = self._recent_cost_card('流离', activator)
        redirect = {'type': 'TARGET', 'skill': '流离',
                    'card': self._card_payload({'name': action.get('name'),
                                                'suit': action.get('suit'),
                                                'rank': action.get('rank')}),
                    'card_face': action.get('face'),
                    'from_target': from_role, 'to_target': role,
                    'cost_card': self._card_payload(cost),
                    'cost_reason': None if cost else '未读到弃置材料',
                    'evidence_frame': self._ctx.get('frame_number'),
                    'skill_frame': (event.get('evidence') or {}).get('frame'),
                    'status': 'CONFIRMED'}
        self.redirect_pending = None
        return redirect

    def _apply_redirect(self, action, redirect):
        """把转移结果挂到使用行/动作上并写规范转移行（文本供 shadow 解析）。"""
        from_role = redirect.get('from_target')
        old_row = action.get('row')
        action['target_original'] = from_role
        action['redirect'] = redirect
        if old_row is not None:
            old_row['target_original'] = from_role
            old_row['redirect'] = redirect
        self._emit_redirect(redirect.get('skill'), redirect,
                            actor=from_role if from_role in ROLES else None)

    def _note_redirect_watch(self):
        """看到流离提示且场上有“以流离者为目标的杀” → 记录待转移（不猜结果）。"""
        if self.redirect_pending is not None:
            return
        event = self._recent_skill_event('流离')
        if event is None or event.get('status') != 'CONFIRMED':
            return
        activator = event.get('actor')
        if activator not in ROLES:
            return
        action = next((item for item in reversed(self.actions)
                       if item.get('kind') == 'ATTACK'
                       and item.get('name') in SLASH
                       and not item.get('redirect')
                       and item.get('target') in (None, activator)), None)
        if action is None:
            return
        cost = self._recent_cost_card('流离', activator)
        self.redirect_pending = {
            'frame': self._ctx.get('frame_number'), 'skill': '流离',
            'actor': activator,
            'from_target': action.get('target') or activator,
            'card': self._card_payload({'name': action.get('name'),
                                        'suit': action.get('suit'),
                                        'rank': action.get('rank')}),
            'card_face': action.get('face'),
            'cost_card': self._card_payload(cost),
            'action': action}

    def _note_damage_redirect(self, role, amount, nature, action, row):
        """天香（伤害转移）与铁索连环（属性伤害传导）的识别。"""
        frame_no = self._ctx.get('frame_number')
        card = self._card_payload({'name': (action or {}).get('name'),
                                   'suit': (action or {}).get('suit'),
                                   'rank': (action or {}).get('rank')})
        source_face = (action or {}).get('face') or (row.get('face') if row else None)

        def gap_ok(base):
            if not (isinstance(frame_no, int) and isinstance(base, int)):
                return True
            return 0 <= frame_no - base <= 25

        # ---- 天香：同源同额伤害出现在另一座位 ----
        event = self._recent_skill_event('天香')
        pending = self.tianxiang_pending
        if (event is not None and event.get('status') == 'CONFIRMED'
                and event.get('actor') == role and pending is None):
            self.tianxiang_pending = {'frame': frame_no, 'actor': role,
                                      'amount': amount, 'nature': nature,
                                      'card': card, 'card_face': source_face}
        elif (pending is not None and role != pending['actor']
              and amount == pending['amount'] and nature == pending['nature']
              and gap_ok(pending['frame'])):
            cost = self._recent_cost_card('天香', pending['actor'])
            redirect = {'type': 'DAMAGE', 'skill': '天香',
                        'card': pending['card'], 'card_face': pending['card_face'],
                        'amount': amount, 'nature': nature,
                        'from_target': pending['actor'], 'to_target': role,
                        'cost_card': self._card_payload(cost),
                        'cost_reason': None if cost else '未读到弃置材料',
                        'evidence_frame': frame_no, 'status': 'CONFIRMED'}
            self._emit_redirect('天香', redirect, actor=pending['actor'])
            if row is not None:
                row['redirect'] = redirect
                row['target_original'] = pending['actor']
            self.tianxiang_pending = None
            return

        # ---- 铁索连环：横置角色受到属性伤害，传导给另一横置角色 ----
        if nature not in ('火焰', '雷电'):
            return
        if role not in self.chained:
            return
        pending = self.chain_pending
        if pending is None:
            self.chain_pending = {'frame': frame_no, 'origin': role,
                                  'amount': amount, 'nature': nature,
                                  'card': card, 'card_face': source_face}
            return
        if (role == pending.get('origin') or amount != pending.get('amount')
                or nature != pending.get('nature')
                or not gap_ok(pending.get('frame'))):
            return
        redirect = {'type': 'CHAIN', 'skill': '铁索连环',
                    'card': pending.get('card'), 'card_face': pending.get('card_face'),
                    'amount': amount, 'nature': nature,
                    'from_target': pending.get('origin'), 'to_target': role,
                    'evidence_frame': frame_no, 'status': 'CONFIRMED'}
        self._emit_redirect('铁索连环', redirect,
                            actor=pending.get('origin'))
        if row is not None:
            row['redirect'] = redirect
            row['target_original'] = pending.get('origin')
        self.chained.discard(pending.get('origin'))
        self.chained.discard(role)
        self.chain_pending = None

    def _expire_redirects(self):
        """转移窗口结束仍无结果 → 写 PENDING 行（带原因，不猜结果）。"""
        frame_no = self._ctx.get('frame_number')
        pending = self.redirect_pending
        if pending is not None:
            base = pending.get('frame')
            if (isinstance(frame_no, int) and isinstance(base, int)
                    and frame_no - base > REDIRECT_PENDING_AFTER):
                redirect = {'type': 'TARGET', 'skill': '流离',
                            'card': pending.get('card'),
                            'card_face': pending.get('card_face'),
                            'from_target': pending.get('from_target'),
                            'to_target': None,
                            'cost_card': pending.get('cost_card'),
                            'reason': '未观察到转移后的目标（伤害/响应/落点）',
                            'evidence_frame': frame_no, 'status': 'PENDING'}
                self._emit_redirect('流离', redirect, actor=pending.get('actor'),
                                    status='PENDING',
                                    reason=redirect['reason'])
                self.redirect_pending = None
        pending = self.tianxiang_pending
        if pending is not None:
            base = pending.get('frame')
            if (isinstance(frame_no, int) and isinstance(base, int)
                    and frame_no - base > REDIRECT_PENDING_AFTER):
                redirect = {'type': 'DAMAGE', 'skill': '天香',
                            'card': pending.get('card'),
                            'card_face': pending.get('card_face'),
                            'amount': pending.get('amount'),
                            'nature': pending.get('nature'),
                            'from_target': pending.get('actor'),
                            'to_target': None,
                            'reason': '未观察到被转移的伤害承受者',
                            'evidence_frame': frame_no, 'status': 'PENDING'}
                self._emit_redirect('天香', redirect, actor=pending.get('actor'),
                                    status='PENDING',
                                    reason=redirect['reason'])
                self.tianxiang_pending = None
        pending = self.chain_pending
        if pending is not None:
            base = pending.get('frame')
            if (isinstance(frame_no, int) and isinstance(base, int)
                    and frame_no - base > REDIRECT_EVENT_WINDOW):
                # 传导没有第二段证据时只清理状态，不写“传导”行（普通伤害也会
                # 命中横置角色，没有第二段伤害就不能断言传导）。
                self.chain_pending = None
        if self.chained and isinstance(frame_no, int):
            self.redirect_stats['chained'] = len(self.chained)

    def _backfill_target(self, action, role, *, inferred=False, source='EVIDENCE'):
        """目标后到：不改写旧行，只追加一条“更正”补丁行（日志是追加写）。

        只有可核实且唯一的证据才允许调用：响应者、伤害承受者、失去手牌者、
        判定区/落点、目标高亮。非法目标（自己/阵亡/AOE）直接拒绝并计数。
        """
        ctx = self._ctx
        board = ctx['board']
        if action is None or role not in ROLES:
            return None
        if action.get('kind') == 'AOE':
            self.target_stats['rejected_aoe'] += 1
            return None
        if role == action.get('actor') and action.get('name') not in SELF_TARGET_OK:
            # 不允许对自己使用的牌，不能把“出牌者”补成目标。
            self.target_rejected_self += 1
            self.target_stats['rejected_self'] += 1
            return None
        if not ctx['alive'].get(role, True):
            self.target_stats['rejected_dead'] += 1
            return None
        # 目标转移（流离）：在写“更正”之前先落一条规范转移行，保留原目标。
        redirect = self._detect_redirect(action, role)
        if redirect:
            self._apply_redirect(action, redirect)
        action['target'] = role
        action['target_source'] = source
        action['target_frame'] = ctx.get('frame_number')
        action['target_reason'] = None
        self.target_stats['backfilled'] += 1
        actor_seat = self._seat(action['actor'], board)
        target_seat = self._seat(role, board)
        if inferred:
            suffix = '（按落点推断）'
        elif source == 'LINE':
            suffix = '（按指向线推断）'
        elif source == 'RING':
            suffix = '（按目标高亮推断）'
        else:
            suffix = ''
        if action['kind'] == 'DELAYED' and role in ROLES:
            # 延时锦囊目标补全后，判定区落位也随之确认（画面事实 + 规则约束）。
            self._infer_judge(role, {'name': action['name'],
                                     'suit': action.get('suit'),
                                     'rank': action.get('rank')},
                              action['actor'])
        row = None
        if action['kind'] != 'AOE':
            corrected = (f"{actor_seat} 对 {target_seat} 使用"
                         f"【{action['face']}】{suffix}")
            old_row = action.get('row')
            if old_row is not None:
                row = self._patch(old_row, corrected, target=role)
                action['row'] = row
            self.revision += 1
        if row is not None:
            row['target_source'] = source
            row['target_frame'] = ctx.get('frame_number')
            row['target_reason'] = None
            row['source'] = source
            row['reason'] = None
            row['evidence_frame'] = ctx.get('frame_number')
            if redirect:
                row['target_original'] = redirect.get('from_target')
                row['redirect'] = redirect
        # 杀的响应者就是目标；决斗的响应者可能是任一方，不能据此回填。
        if action['kind'] == 'ATTACK':
            for row in action.get('response_rows') or ():
                if not row.get('seat'):
                    row['seat'] = role
                    patched = self._patch(
                        row,
                        f"{target_seat} 打出【{row.get('face') or '一张牌'}】"
                        f"响应 {actor_seat} 的【{action['face']}】",
                        role=role)
                    if patched is not None:
                        patched['target_source'] = source
                    self.revision += 1
        reveal = action.get('reveal_row')
        if reveal is not None and not reveal.get('seat'):
            reveal['seat'] = role
            patched = self._patch(
                reveal,
                f"{target_seat} 展示【{action.get('revealed_face') or '一张牌'}】"
                f"响应 {actor_seat} 的【{action['face']}】",
                role=role)
            if patched is not None:
                patched['target_source'] = source
            self.revision += 1
        return row

    def _validate(self, card, actor, targets):
        ctx = self._ctx
        name = card.get('name')
        if _rule(name) is None:
            return ['规则库无此牌（疑似误读）'], True
        problems = []
        fatal = False
        board = ctx['board']
        if actor and not ctx['alive'].get(actor, True):
            problems.append(f'{self._seat(actor, board)}已阵亡')
            fatal = True
        for role in targets:
            if not ctx['alive'].get(role, True):
                problems.append(f'{self._seat(role, board)}已阵亡')
                fatal = True
        if not ctx['world_ready']:
            return problems, fatal
        world, seat_map = ctx['world'], ctx['seat_map']
        if world is None or not targets:
            return problems, fatal
        pid, tpid = seat_map.get(actor), seat_map.get(targets[0])
        try:
            players = world.players
        except AttributeError:
            return problems, fatal
        if pid not in players or tpid not in players:
            return problems, fatal
        if name in SLASH:
            view = {'name': name, 'suit': card.get('suit'), 'rank': card.get('rank')}
            try:
                reach = world.slash_reach_ok(pid, tpid, view)
            except Exception:
                reach = True
            if not reach:
                try:
                    problems.append(
                        f'目标距离{world.distance(pid, tpid)}超过攻击范围'
                        f'{world.attack_range(pid)}')
                except Exception:
                    problems.append('目标不在攻击范围内')
        elif name in ('顺手牵羊', '兵粮寸断'):
            try:
                gap = world.distance(pid, tpid)
            except Exception:
                gap = None
            if gap not in (None, 1):
                problems.append(f'目标距离{gap}，不是1')
        return problems, fatal

    # ---- state deltas ---------------------------------------------------
    def _deltas(self, frame, state):
        # 观战层会把四家状态区整体换掉（装备/判定徽标消失），此时的“状态差分”
        # 是界面切换而不是牌局事件：不据此写失去/装备/判定行。
        spectator = self._ctx.get('stage') == 'DEAD_SPECTATING'
        # 同一帧里两个以上座位同时“装备清空”，只可能是界面切换（阵亡观战/弹窗
        # 遮住状态区），不是同时丢了装备。锁定一个小窗口，不写失去/装备行。
        cleared = 0
        for role in ROLES:
            now_equip = (state.get(role) or {}).get('equip')
            old_equip = (self.prev_board.get(role) or {}).get('equip')
            if now_equip == {} and old_equip not in (None, {}):
                cleared += 1
        if cleared >= 2:
            self.equip_ignore_until = self._ctx['now'] + 3.0
        ignore_equip = spectator or self._ctx['now'] < self.equip_ignore_until
        gains = {}
        for role in ROLES:
            now_state, old_state = state.get(role), self.prev_board.get(role)
            if now_state and old_state:
                change = _delta(now_state['hand'], old_state['hand'])
                if change and change > 0:
                    gains[role] = change
        sole_gain = len(gains) == 1
        for role in ROLES:
            now_state = state.get(role)
            old_state = self.prev_board.get(role)
            if not now_state or not old_state:
                continue
            hp = _delta(now_state['hp'], old_state['hp'])
            if hp is not None:
                self._track_hp(role, old_state['hp'], now_state['hp'])
            hand = _delta(now_state['hand'], old_state['hand'])
            if role in self.deaths:
                # 已阵亡座位的手牌/装备读数不可靠（观战层不显示），不再结算。
                continue
            if hand is not None and hand < 0:
                # “失去手牌”是顺手牵羊/过河拆桥目标的可核实证据。
                self._backfill_from_hand_loss(role)
            removed_equip = {}
            removed_judge = {}
            if (not ignore_equip) and now_state['equip'] is not None \
                    and old_state['equip'] is not None:
                old_map = old_state['equip']
                for slot, entry in now_state['equip'].items():
                    old_entry = old_map.get(slot)
                    if old_entry is not None and old_entry[0] == entry[0]:
                        continue
                    if old_entry is not None:
                        removed_equip[slot] = old_entry
                    seen = self.equip_seen.get(entry[0])
                    if seen is not None and self._ctx['now'] - seen < 10.0:
                        continue
                    card_face = {'name': entry[0],
                                 'suit': entry[1] if len(entry) > 1 else None,
                                 'rank': entry[2] if len(entry) > 2 else None}
                    if not self._consume_face(card_face):
                        continue
                    equip_row = self._add(
                        f"{self._seat(role, self._ctx['board'])} 装备了【{_entry_face(entry)}】",
                        kind='EQUIP', role=role, card=entry[0],
                        seconds=self._ctx['seconds'], tone='EQUIP')
                    self._bind_face(card_face, equip_row)
                for slot, entry in old_map.items():
                    if slot not in now_state['equip']:
                        removed_equip[slot] = entry
            if (not ignore_equip) and now_state['judge'] is not None \
                    and old_state['judge'] is not None:
                old_map = old_state['judge']
                for name, entry in now_state['judge'].items():
                    old_entry = old_map.get(name)
                    if old_entry is not None and old_entry[1:] == entry[1:]:
                        continue
                    if old_entry is None:
                        self._judge_gain(role, entry)
                    # 判定区徽标已确认，推断落位不必再保留。
                    self._clear_inferred_judge(role, name)
                for name, entry in old_map.items():
                    if name not in now_state['judge']:
                        removed_judge[name] = entry
                        self._clear_inferred_judge(role, name)
            stolen = self._steal_action(role)
            if stolen is not None and (removed_equip or removed_judge):
                if removed_equip:
                    slot, entry = next(iter(removed_equip.items()))
                    removed_equip.pop(slot, None)
                else:
                    name, entry = next(iter(removed_judge.items()))
                    removed_judge.pop(name, None)
                self._steal_text(stolen, role, entry)
            for slot, entry in removed_equip.items():
                seat = self._seat(role, self._ctx['board'])
                self._add(f"{seat} 失去【{_entry_face(entry)}】",
                          kind='LOST', role=role, card=entry[0],
                          seconds=self._ctx['seconds'], tone='BAD')
                if slot != 'weapon':
                    continue
                borrow = next((item for item in reversed(self.actions)
                               if item['kind'] == 'BORROW' and not item.get('done')
                               and item.get('weapon_holder') == role), None)
                if borrow is not None:
                    borrow['done'] = True
                    self._add(f"（借刀杀人：{seat} 未出杀，交出武器）",
                              kind='RESPONSE', role=role, card='借刀杀人',
                              seconds=self._ctx['seconds'], tone='MUTED')
            for entry in removed_judge.values():
                self._add(
                    f"{self._seat(role, self._ctx['board'])} 判定区移除【{_entry_face(entry)}】",
                    kind='JUDGE', role=role, card=entry[0],
                    seconds=self._ctx['seconds'])
            if hand:
                self._hand_delta(role, hand, stolen, sole_gain)

    def _hand_delta(self, role, hand, stolen, sole_gain):
        ctx = self._ctx
        board = ctx['board']
        # 铁索连环：没有指定目标却立刻摸牌，是“重铸”而不是连环。
        action = next((item for item in reversed(self.actions)
                       if item['name'] == '铁索连环' and item['actor'] == role
                       and item.get('recast') is None and not item.get('done')), None)
        if action is not None and hand > 0:
            action['recast'] = True
            action['done'] = True
            row = action.get('row')
            if row is not None:
                # 旧行保持“使用/重铸待确认”，更正作为补丁行追加，日志才可回放。
                action['row'] = self._patch(
                    row,
                    f"{self._seat(role, board)} 重铸【{action['face']}】，"
                    f"获得{hand}张牌")
            return
        if hand > 0 and self.pool is not None:
            # 五谷丰登：从亮出的牌里拿走一张，这是“获得”不是“使用/打出”。
            entry = None
            if sole_gain and len(self.pool.get('gone') or ()) == 1:
                entry = self.pool['gone'].pop(0)
            if entry is not None:
                text = (f"{self._seat(role, board)} 获得【{_entry_face(entry)}】"
                        f"（五谷丰登）")
            else:
                text = f"{self._seat(role, board)} 获得{hand}张牌（五谷丰登）"
            self._add(text, kind='GAIN', role=role, seconds=ctx['seconds'],
                      tone='GOOD')
            self.pool['gained'].add(role)
            return
        gain = self.pending_gain
        if hand > 0 and gain and gain['role'] == role and ctx['now'] <= gain['until']:
            self._add(f"{self._seat(role, board)} 获得{hand}张牌（{gain['source']}）",
                      kind='GAIN', role=role, seconds=ctx['seconds'], tone='GOOD')
            self.pending_gain = None
            return
        # 顺手牵羊：目标手牌读数常常缺一帧，但用牌者手牌增加的那张一定是获得。
        steal = next((item for item in reversed(self.actions)
                      if item['kind'] == 'STEAL' and item['name'] == '顺手牵羊'
                      and item['actor'] == role and not item.get('done')
                      and ctx['now'] - item.get('since', 0.0) <= 6.0), None)
        if hand > 0 and steal is not None:
            steal['done'] = True
            self._add(f"{self._seat(role, board)} 获得{hand}张牌（顺手牵羊）",
                      kind='GAIN', role=role, seconds=ctx['seconds'], tone='GOOD')
            return
        if hand < 0 and stolen is not None:
            self._steal_text(stolen, role, None)
            return
        if hand > 0:
            # 摸牌是动作，不只发生在摸牌阶段：英姿、闭月、洛神等技能也会摸牌。
            # 已知来源（重铸、五谷、顺手牵羊获得）在上面已单独叙述，剩余增量按摸牌记。
            self._draw_delta(role, hand, ctx['phase'])
        elif role == ctx['turn_role'] and ctx['phase'] == 'DISCARD' and hand < 0:
            # 具体弃了哪张牌已由线索台账逐张叙述时，不再补一句汇总。
            count, when = self.discard_note.get(role, (0, 0.0))
            if count >= -hand and ctx['now'] - when <= 5.0:
                self.discard_note.pop(role, None)
                return
            self._add(f"{self._seat(role, board)} 弃置了{-hand}张牌", kind='DISCARD',
                      role=role, seconds=ctx['seconds'], tone='MUTED')

    def _draw_delta(self, role, amount, phase=None):
        """累计摸牌增量；同一次摸牌可能分几帧才读完，稳定后再写一条。"""
        ctx = self._ctx
        now = ctx['now']
        value = (ctx.get('hand') or {}).get(role)
        pending = self.draw_pending
        if pending is not None and (pending['role'] != role
                                    or pending.get('phase') != phase
                                    or now - pending['at'] > 2.0):
            self._flush_draw(force=True)
            pending = None
        if pending is None:
            self.draw_pending = {'role': role, 'count': amount, 'at': now,
                                 'phase': phase, 'value': value, 'seen': 0}
        else:
            pending['count'] += amount
            pending['at'] = now
            pending['value'] = value
            pending['seen'] = 0

    # ---- 摸牌动画（牌背盖在行动者头像上，由 draw_watch 高频检出） ---------
    def _draw_count(self, role):
        """一次摸牌的张数：动画只给出“有没有摸”，标准张数由规则给出。"""
        skills = self._ctx.get('skills')
        if skills and skills.has(role, 'YINGZI'):
            return 3
        return 2

    def _motion_draw(self, frame):
        # 实机运行时 worker 每帧都会带上这个键（可能是空列表）：说明摸牌动画
        # 检测在工作。此时对手的摸牌以动画为准，不再用手牌数字推算。
        motion = frame.get('draw_motion')
        self._motion_available = isinstance(motion, (list, tuple))
        events = motion or ()
        if not events:
            return
        # 这一行写的是画面上的轮次，避免回合交界处比屏幕慢一轮。
        screen_round = (frame.get('turn_context') or {}).get('round')
        self._ctx['round'] = (screen_round if isinstance(screen_round, int)
                              and screen_round > 0 else self.round)
        now = self._ctx['now']
        for event in events:
            role = event.get('role')
            if role not in ROLES:
                continue
            # 敌人的摸牌动画是牌背；队友的手牌互相可见，摸牌动画直接是
            # 牌面，所以队友在摸牌窗口里的第一次牌动画也认作摸牌。
            if not event.get('back') and not self._is_ally(role):
                continue
            if any(row['role'] == role and abs(row['at'] - now) <= 5.0
                   for row in self.motion_draws):
                continue
            cards = event.get('cards')
            if not isinstance(cards, int) or not 1 <= cards <= 4:
                cards = self._draw_count(role)
            since_turn = event.get('since_turn')
            phase = 'DRAW' if (since_turn is None or since_turn <= 2.0) else None
            label = PHASE_ZH.get(phase or self._ctx.get('phase'))
            suffix = f"（{label}）" if label else ''
            self.motion_draws.append({'role': role, 'at': now, 'cards': cards})
            self._add(f"{self._seat(role, self._ctx['board'])} 摸了{cards}张牌{suffix}",
                      kind='DRAW', role=role, phase=phase or self._ctx.get('phase'),
                      seconds=self._ctx['seconds'], tone='MUTED')
        self.motion_draws = self.motion_draws[-16:]

    def _is_ally(self, role):
        return ((self._ctx['board'].get(role) or {}).get('relationship')) == 'ALLY'

    def _motion_drawn(self, role):
        now = self._ctx.get('now', 0.0)
        return any(row['role'] == role and abs(row['at'] - now) <= 6.0
                   for row in self.motion_draws)

    def _flush_draw(self, force=False):
        """写下摸牌动作：谁摸了多少张。

        手牌增量只闪一帧又回退的是识别抖动，丢掉；能连续两帧站稳的，
        即使之后又把牌给出去/弃掉，也说明确实摸过，照写。
        """
        pending = self.draw_pending
        if pending is None:
            return
        if self._motion_drawn(pending['role']):
            # 同一次摸牌已由画面上的牌背动画记录，数字推算只用来兜底。
            self.draw_pending = None
            return
        if self._motion_available and pending['role'] != 'SELF':
            # 摸牌动画检测在跑：对手的摸牌已经由动画负责，数字只说明手牌
            # 多少，分不清摸牌/获得/打出，错误的张数比缺一条更糟。
            self.draw_pending = None
            return
        if pending['role'] == 'SELF' and not (
                self.prev_turn == 'SELF'
                and pending['at'] - self.turn_started <= 3.0
                and pending['count'] >= 2):
            # 自己的手牌是明牌，扇形展开时偶尔会多认/少认一张；只认“自己
            # 刚接回合后一次至少多两张”，避免把中途的识别抖动写成摸了1张。
            self.draw_pending = None
            return
        current = (self._ctx.get('hand') or {}).get(pending['role'])
        if current is not None and pending.get('value') is not None:
            if current == pending['value']:
                pending['seen'] = pending.get('seen', 1) + 1
            elif pending.get('seen', 1) < 2:
                self.draw_pending = None
                return
            else:
                force = True
        if not force and (self._ctx.get('now', 0.0) - pending['at'] < 0.35
                          or pending.get('seen', 0) < 2):
            return
        self.draw_pending = None
        phase = pending.get('phase')
        # 回合刚开始就摸到的牌，即使读到阶段时已经翻到出牌阶段，也按摸牌
        # 阶段叙述：摸牌阶段在出牌阶段之前，时间上不会反过来。
        if (phase == 'PLAY' and self.turn_started
                and pending['role'] == self.prev_turn
                and pending.get('at', 0.0) - self.turn_started <= 3.0):
            phase = 'DRAW'
        label = PHASE_ZH.get(phase)
        suffix = f"（{label}）" if label else ''
        self._add(f"{self._seat(pending['role'], self._ctx['board'])} "
                  f"摸了{pending['count']}张牌{suffix}",
                  kind='DRAW', role=pending['role'], phase=phase,
                  seconds=self._ctx['seconds'], tone='MUTED')

    def _resolve_delayed_from_marker(self, name, role):
        """延时锦囊缺目标：判定区最后出现的标记落在谁那里，目标就是谁。"""
        if role not in ROLES:
            return
        for key, action in list(self.unresolved_delayed.items()):
            if key[0] != name:
                continue
            self.unresolved_delayed.pop(key, None)
            if action.get('target') is not None:
                continue
            self._backfill_target(action, role)

    def _judge_gain(self, role, entry):
        ctx = self._ctx
        board = ctx['board']
        name = entry[0]
        # 判定区出现该牌 = 目标已确定：用最后一次出现的标记回填缺失目标。
        self._resolve_delayed_from_marker(name, role)
        action = next((item for item in reversed(self.actions)
                       if item['kind'] == 'DELAYED' and item['name'] == name
                       and not item.get('done')
                       and item.get('target') in (None, role)), None)
        face = _entry_face(entry)
        if action is not None:
            # 出牌时读到过花色点数，优先用那张实体牌的面。
            if action.get('suit') is not None and action.get('rank') is not None:
                face = _face({'name': name, 'suit': action['suit'],
                              'rank': action['rank']})
            if action.get('target') is None:
                self._backfill_target(action, role)
            action['done'] = True
            text = (f"{self._seat(role, board)} 判定区出现【{face}】"
                    f"（{self._seat(action['actor'], board)} 使用）")
        else:
            text = f"{self._seat(role, board)} 判定区出现【{face}】"
        self._add(text, kind='JUDGE', role=role, card=name,
                  seconds=ctx['seconds'])

    def _steal_action(self, role):
        for action in reversed(self.actions):
            if action['kind'] != 'STEAL' or action.get('done'):
                continue
            # 出牌者自己的手牌减少是使用牌的代价，不是偷/拆的目标。
            if role == action['actor']:
                continue
            if action.get('target') in (None, role):
                return action
        return None

    def _steal_text(self, action, role, entry):
        ctx = self._ctx
        board = ctx['board']
        if action.get('target') is None and role is not None:
            self._backfill_target(action, role)
        action['done'] = True
        try:
            self.actions.remove(action)
        except ValueError:
            pass
        verb = '弃置' if action['name'] == '过河拆桥' else '获得'
        if verb == '获得':
            self.pending_gain = {'role': action['actor'], 'source': action['name'],
                                 'until': ctx['now'] + 6.0}
        actor_seat = self._seat(action['actor'], board)
        target_seat = self._seat(role, board) if role else '目标'
        if entry is not None:
            name, suit, rank = entry
            face = _face({'name': name, 'suit': suit, 'rank': rank})
            text = f"{target_seat} 的【{face}】被 {actor_seat} {verb}（{action['name']}）"
            if role is not None:
                self._forget_inferred(role, name)
        else:
            text = f"{target_seat} 失去1张手牌（{actor_seat} 的【{action['name']}】）"
        self._add(text, kind='STEAL', role=action['actor'], target=role,
                  card=action['name'], seconds=ctx['seconds'], tone='BAD')

    def _forget_inferred(self, role, name):
        slots = self.inferred_equipment.get(role) or {}
        for slot, entry in list(slots.items()):
            if entry.get('name') == name:
                slots.pop(slot, None)

    # ---- damage --------------------------------------------------------
    def _explain_damage(self, role):
        for action in reversed(self.actions):
            if action.get('nullified'):
                continue
            kind = action['kind']
            if kind in ('ATTACK', 'FIRE'):
                if kind == 'FIRE' and action['stage'] != 'AWAIT_DISCARD':
                    continue
                # 已经打出闪的杀被闪避，不能再拿后续体力变化归因给它。
                if kind == 'ATTACK' and action['responded']:
                    continue
                if role != action['actor'] and action.get('target') in (None, role):
                    return action
            elif kind == 'DUEL':
                if (action.get('target') is None
                        or role in (action['actor'], action.get('target'))):
                    return action
            elif kind == 'AOE':
                if (role != action['actor'] and role not in action['responded']
                        and role not in action.get('nullified_targets', ())):
                    return action
            elif kind == 'BORROW':
                victim = action.get('victim')
                if victim is None or role == victim:
                    return action
        return None

    # ---- 体力变化：防抖 + 可核实来源 -----------------------------------
    def _track_hp(self, role, old_hp, now_hp):
        """有可核实来源立即确认；无来源时要求新值连续两帧一致，否则丢弃。"""
        if not isinstance(old_hp, int) or not isinstance(now_hp, int):
            return
        now = self._ctx['now']
        phase = self._ctx.get('phase')
        if now_hp < old_hp and (now_hp == 0 or self._explain_damage(role) is not None):
            self.hp_pending.pop(role, None)
            self._commit_hp(role, old_hp, now_hp,
                            {'old': old_hp, 'value': now_hp, 'phase': phase})
            return
        if now_hp > old_hp:
            self.heal_credits = [c for c in self.heal_credits
                                 if not c['consumed'] and c['until'] >= now]
            if any(c['role'] in (role, None) for c in self.heal_credits):
                self.hp_pending.pop(role, None)
                self._commit_hp(role, old_hp, now_hp,
                                {'old': old_hp, 'value': now_hp, 'phase': phase})
                return
        pending = self.hp_pending.get(role)
        if pending is not None:
            if now_hp == pending['value']:
                pending['count'] += 1
            elif now_hp == pending['old']:
                self.hp_pending.pop(role, None)
                self.hp_jitter_dropped += 1
                return
            else:
                pending = {'value': now_hp, 'old': old_hp, 'count': 1,
                           'since': now, 'phase': self._ctx.get('phase')}
                self.hp_pending[role] = pending
        elif now_hp != old_hp:
            pending = {'value': now_hp, 'old': old_hp, 'count': 1,
                       'since': now, 'phase': self._ctx.get('phase')}
            self.hp_pending[role] = pending
        else:
            return
        if pending['count'] >= 2:
            self.hp_pending.pop(role, None)
            self._commit_hp(role, pending['old'], pending['value'], pending)

    def _commit_hp(self, role, old_hp, new_hp, pending):
        if new_hp < old_hp:
            before = len(self.rows)
            self._damage(role, old_hp - new_hp, old_hp, new_hp)
            if new_hp == 0:
                # 阵亡与伤害归因解耦：体力确认归零就必须留下阵亡行。
                self._death(role, old_hp)
            if len(self.rows) == before:
                # 没有可核实的伤害来源：只进审计计数，不写“受到伤害”，
                # 避免出现无由来的掉血。
                self.hp_unexplained += 1
        elif new_hp > old_hp:
            amount = new_hp - old_hp
            now = self._ctx['now']
            self.heal_credits = [c for c in self.heal_credits
                                 if not c['consumed'] and c['until'] >= now]
            credits = [c for c in self.heal_credits if c['role'] in (role, None)]
            if len(credits) < amount:
                # 缓解/回复必须有桃/酒/桃园等可核实来源；否则不写“回复”。
                self.hp_unexplained += 1
                return
            for credit in credits[:amount]:
                credit['consumed'] = True
            self._add(f"{self._seat(role, self._ctx['board'])} 回复{amount}点体力",
                      kind='HEAL', role=role, seconds=self._ctx['seconds'],
                      tone='GOOD', phase=pending.get('phase'))

    def _damage(self, role, amount, old_hp, new_hp):
        ctx = self._ctx
        board = ctx['board']
        action = self._explain_damage(role)
        if action is None:
            # 世界模型无法解释的体力变化多半是遮挡/漏读抖动；不输出
            # “受到伤害”，也不编造来源，避免先受伤再恢复的假叙事。
            return
        if action.get('target') is None and action['kind'] in (
                'ATTACK', 'FIRE', 'DUEL', 'BORROW'):
            # 伤害承受者就是这次出牌的目标：这是可核实的唯一证据。
            self._backfill_target(action, role, source='DAMAGE')
        nature = action.get('nature') or ''
        if not nature:
            # 稳定快照只给体力数字，属性要从来源牌补：火杀/火攻=火焰，
            # 雷杀/闪电=雷电；其余是普通伤害。没有来源牌时不编属性。
            nature = {'火杀': '火焰', '火攻': '火焰', '赤焰': '火焰',
                      '雷杀': '雷电', '闪电': '雷电'}.get(action.get('name') or '', '')
        source = action.get('damage_source') or action['actor']
        source_name = action.get('damage_source_name')
        if source in SEAT_NUMBER and source_name:
            source_seat = f"{SEAT_NUMBER[source]}号位·{source_name}"
        else:
            source_seat = self._seat(source, board)
        detail = f"{source_seat} 的【{action['face']}】"
        if action.get('damage_source_skill'):
            detail += f"·{action['damage_source_skill']}"
        text = (f"{self._seat(role, board)} 受到{amount}点{nature}伤害"
                f"（来自 {detail}）")
        if not nature:
            # 普通伤害明确标注，避免和火焰/雷电混淆；结构化字段同时给出。
            text += '（普通）'
        row = self._add(text, kind='DAMAGE', role=role, seconds=ctx['seconds'],
                        tone='BAD', phase=action.get('phase'))
        try:
            self._note_damage_redirect(role, amount, nature, action, row)
        except Exception as error:
            row['redirect_error'] = str(error)
        row['damage'] = {
            'amount': amount, 'nature': nature or '普通',
            'source_card': action.get('name'), 'source_face': action.get('face'),
            'actor': action.get('actor'), 'target': role,
            'skill': action.get('damage_source_skill'),
        }
        if action['kind'] != 'AOE':
            try:
                self.actions.remove(action)
            except ValueError:
                pass

    # ---- expiry --------------------------------------------------------
    def _expire_actions(self):
        now = self._ctx['now']
        for action in list(self.actions):
            if now - action['since'] <= ACTION_TTL.get(action['kind'], 8.0):
                continue
            if action.get('needs_target') and action.get('target') is None:
                # 窗口结束仍没有可核实目标：把原因码落到行上（文本不改写）。
                row = action.get('row')
                if row is not None:
                    row['target_reason'] = ('AMBIGUOUS' if action.get('candidates')
                                            else 'NO_EVIDENCE')
                    row['reason'] = row['target_reason']
                self.target_stats['pending_final'] += 1
                reason = row.get('target_reason') if row else 'NO_EVIDENCE'
                self.target_stats['reason'][reason] = \
                    self.target_stats['reason'].get(reason, 0) + 1
            if action['kind'] == 'FIRE' and not action.get('nullified'):
                actor = self._seat(action['actor'], self._ctx['board'])
                if action['stage'] == 'AWAIT_DISCARD':
                    text = f"{actor} 未弃置同花色牌，火攻未造成伤害"
                else:
                    text = f"{actor} 的火攻未观察到展示牌"
                self._add(text, kind='EFFECT', seconds=self._ctx['seconds'],
                          tone='MUTED')
            self.actions.remove(action)


def _needs_target(kind):
    return kind in ('ATTACK', 'FIRE', 'DUEL', 'STEAL', 'DELAYED', 'BORROW')
