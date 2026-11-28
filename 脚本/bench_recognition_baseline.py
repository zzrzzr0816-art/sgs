"""离线识别基准：量化信息层关键指标（不改代码，先测基线）。"""
import json, collections, sys
from pathlib import Path
sys.path.insert(0, r"D:\sgs")

SESSIONS = [
    Path(r"D:\sgs\对局记录\实机识屏_20261128_212658"),
    Path(r"D:\sgs\对局记录\实机识屏_20261128_214056"),
    Path(r"D:\sgs\对局记录\实机识屏_20261128_195009"),
]
PROMPT_STAGES = {"PROMPT_PANEL", "SKILL_PROMPT", "SELECT_TARGET", "SELECT_CARD"}
PLAY_STAGES = {"PLAY"}

def badge_of(frame):
    for key in ("own_hand_count_badge", "hand_badge", "own_hand_count"):
        v = frame.get(key)
        if isinstance(v, int):
            return v
    board = frame.get("board") or {}
    self_row = board.get("SELF") or {}
    for key in ("hand_count", "handCount"):
        v = self_row.get(key)
        if isinstance(v, int):
            return v
    return None

def controls_of(frame):
    return [c.get("label_zh") for c in frame.get("controls") or () if isinstance(c, dict)]

for session in SESSIONS:
    obs = session / "observations.jsonl"
    if not obs.exists():
        continue
    n = 0
    hand_frames = 0; complete_true = 0; complete_false = 0
    badge_known = 0; badge_match = 0; badge_mismatch = 0
    prompt_frames = 0; prompt_buttons_ok = 0
    play_frames = 0; play_buttons_ok = 0
    self_labels = 0; self_label_ok = 0
    reasons = collections.Counter()
    for line in obs.open(encoding="utf-8"):
        if not line.strip():
            continue
        try:
            f = json.loads(line)
        except Exception:
            continue
        n += 1
        stage = f.get("stage")
        hand = [c for c in (f.get("hand") or ()) if isinstance(c, dict)]
        badge = badge_of(f)
        if stage not in ("MATCH_RESULT", "HUMAN_ROOM", "SELECT_GENERAL", "UNKNOWN"):
            hand_frames += 1
            if f.get("hand_complete"):
                complete_true += 1
            else:
                complete_false += 1
                reasons[str(f.get("hand_complete_reason"))] += 1
            if badge is not None:
                badge_known += 1
                if badge == len(hand):
                    badge_match += 1
                else:
                    badge_mismatch += 1
        if stage in PROMPT_STAGES:
            prompt_frames += 1
            labels = controls_of(f)
            if "确定" in labels and "取消" in labels:
                prompt_buttons_ok += 1
        if stage in PLAY_STAGES:
            play_frames += 1
            labels = controls_of(f)
            if any(label in ("出牌", "结束", "结束出牌", "确定") for label in labels):
                play_buttons_ok += 1
        seat_labels = f.get("seat_labels") or {}
        row = seat_labels.get("SELF") or {}
        if row.get("seat") is not None:
            self_labels += 1
            if row.get("source") == "SEAT_LABEL":
                self_label_ok += 1
    print(f"== {session.name}  frames={n}")
    print(f"   手牌完整: true={complete_true} false={complete_false} rate={complete_true/max(hand_frames,1):.1%} (reasons={dict(reasons.most_common(4))})")
    print(f"   徽标一致: known={badge_known} match={badge_match} mismatch={badge_mismatch} rate={badge_match/max(badge_known,1):.1%}")
    print(f"   提示窗口按钮(确定+取消) recall={prompt_buttons_ok}/{prompt_frames}={prompt_buttons_ok/max(prompt_frames,1):.1%}")
    print(f"   PLAY 按钮 recall={play_buttons_ok}/{play_frames}={play_buttons_ok/max(play_frames,1):.1%}")
    print(f"   SELF 座位标签: {self_label_ok}/{self_labels}={self_label_ok/max(self_labels,1):.1%}")
