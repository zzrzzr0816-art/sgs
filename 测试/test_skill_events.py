"""技能/转化识别：真实帧（界典韦·强袭）与无证据帧，不猜技能与转化。"""
from pathlib import Path

import pytest

from 屏幕桥接 import skill_events
from 屏幕桥接.worker import ScreenWorker

ROOT = Path(__file__).resolve().parents[1]
RUN = ROOT / "对局记录" / "实机识屏_20261127_230219"
FRAMES = RUN / "frames"
JIE_DIANWEI = "界限/火界/界典韦"


def _frame(seq):
    return FRAMES / f"frame-{seq:06d}.png"


needs_real = pytest.mark.skipif(not _frame(1342).exists(),
                                reason="缺少实机回放帧（只读数据不在本机）")


@needs_real
def test_real_skill_use_is_detected_with_evidence(tmp_path):
    """帧 1342-1346：界典韦发动【强袭】，出现技能名/费用/日志行。"""
    worker = ScreenWorker(tmp_path, input_driven=True)
    prompt, events = None, []
    for seq in range(1342, 1347):
        path = _frame(seq)
        if not path.exists():
            continue
        worker.analyze(path, window_id="replay")
        frame = worker.last_frame or {}
        prompt = frame.get("skill_prompt") or prompt
        events = frame.get("skill_events") or events

    assert prompt is not None, "技能徽标+提示面板+确定/取消 应被识别为技能窗口"
    assert prompt["name"] == "强袭"
    assert prompt["phase"] == "SELECT_TARGET"
    assert prompt["actor"] == "SELF"

    uses = [row for row in events if row["event"] == skill_events.SKILL_USE]
    assert uses and uses[-1]["status"] == "CONFIRMED"
    costs = [row for row in events if row["event"] == skill_events.SKILL_COST]
    assert costs and costs[0]["payload"]["cards"]

    log = Path(worker.log_path).read_text(encoding="utf-8")
    assert "发动技能【强袭】" in log
    assert "技能【强袭】选择中的牌" in log


@needs_real
def test_plain_frame_does_not_invent_a_skill(tmp_path):
    """无技能徽标/提示面板的普通出牌帧不得产出技能事件。"""
    worker = ScreenWorker(tmp_path, input_driven=True)
    worker.analyze(_frame(1360), window_id="replay")
    frame = worker.last_frame or {}
    assert frame.get("skill_prompt") is None
    assert not [row for row in (frame.get("skill_events") or ())
                if row.get("event") == skill_events.SKILL_USE]


def _panel_frame(number=3):
    return {
        "number": number,
        "source_sha256": "unit-test",
        "controls": [{"label_zh": "确定"}, {"label_zh": "取消"}],
        "ocr_extra": {"play_prompt": "请选目标，弃掉目标一", "death_prompt": "强袭"},
    }


def test_skill_prompt_from_badge_is_candidate_until_two_frames():
    board = {"SELF": {"general_id": JIE_DIANWEI, "general_name": "界典韦"}}
    row = skill_events.read_skill_prompt(_panel_frame(), board)
    assert row and row["name"] == "强袭" and row["status"] == "CANDIDATE"

    tracker = skill_events.SkillEventTracker()
    first = tracker.observe(_panel_frame(3), board)
    assert [e["status"] for e in first["events"]
            if e["event"] == skill_events.SKILL_USE] == ["CANDIDATE"]
    second = tracker.observe(_panel_frame(4), board)
    statuses = [e["status"] for e in second["events"]
                if e["event"] == skill_events.SKILL_USE]
    assert "CONFIRMED" in statuses


def test_unknown_general_does_not_match_a_skill():
    board = {"SELF": {"general_id": "标/主/刘备", "general_name": "刘备"}}
    frame = _panel_frame()
    # 强袭不是刘备的技能：不得凭徽标 OCR 猜成技能。
    assert skill_events.read_skill_prompt(frame, board) is None


def test_conversion_from_prompt_text_is_unique():
    frame = {"number": 9, "source_sha256": "unit-test",
             "ocr_extra": {"play_prompt": "将一张【闪】当作【杀】使用"}}
    row = skill_events.conversion_observation(frame)
    assert row and row["status"] == "CONFIRMED"
    assert row["materials"][0]["name"] == "闪"
    assert row["virtual"]["name"] == "杀"


def test_no_conversion_evidence_no_event():
    frame = {"number": 10, "source_sha256": "unit-test",
             "ocr_extra": {"play_prompt": "请选择杀的目标"}}
    assert skill_events.conversion_observation(frame) is None

# ---- task-22：目标/伤害转移事件 -------------------------------------

def test_redirect_event_is_emitted_and_deduped():
    tracker = skill_events.SkillEventTracker()
    payload = {'redirect': {'type': 'TARGET', 'skill': '流离',
                            'card': {'name': '雷杀', 'suit': 'spade', 'rank': 4},
                            'from_target': 'SELF', 'to_target': 'TOP'},
               'status': 'CONFIRMED', 'frame': 100}
    event = tracker.redirect(skill='流离', actor='SELF', payload=payload,
                             evidence={'frame': 100})
    assert event and event['event'] == skill_events.SKILL_REDIRECT
    assert event['skill'] == '流离' and event['status'] == 'CONFIRMED'
    assert tracker.redirect(skill='流离', actor='SELF', payload=payload,
                            evidence={'frame': 100}) is None


def test_redirect_pending_event_keeps_reason():
    tracker = skill_events.SkillEventTracker()
    payload = {'redirect': {'type': 'TARGET', 'skill': '流离',
                            'card': {'name': '杀', 'suit': 'club', 'rank': 3},
                            'from_target': 'SELF', 'to_target': None,
                            'reason': '未观察到转移后的目标'},
               'status': 'PENDING', 'frame': 50}
    event = tracker.redirect(skill='流离', actor='SELF', payload=payload,
                             evidence={'frame': 50})
    assert event['status'] == 'PENDING'
    assert event['payload']['redirect']['reason'] == '未观察到转移后的目标'


def test_redirect_event_does_not_break_other_event_kinds():
    tracker = skill_events.SkillEventTracker()
    assert skill_events.SKILL_REDIRECT not in (skill_events.SKILL_USE,
                                               skill_events.SKILL_COST,
                                               skill_events.SKILL_TARGET,
                                               skill_events.SKILL_RESULT)
    tracker.redirect(skill='天香', actor='SELF',
                     payload={'redirect': {'type': 'DAMAGE'}},
                     evidence={'frame': 9})
    assert tracker.events[-1]['event'] == skill_events.SKILL_REDIRECT

# ---- task-24：技能提示文本词典与解析（OCR 容错） ----------------------

from 屏幕桥接 import skill_prompts

DAQIAO = {'SELF': {'general_id': '标/华/大乔', 'general_name': '大乔',
                   'target': [361, 673]}}
PROMPT_BUTTONS = [{'label_zh': '确定'}, {'label_zh': '取消'}]

REAL_SKILL_PROMPTS = [
    ('你可以发动国色，将方块牌当乐不思蜀', '国色'),
    ('可以发动国色，将方块牌当乐不思蜀', '国色'),
    ('是否发动流离，弃一张牌，将此杀转移给灬', '流离'),
    ('否发动流离，弃一张牌，将此杀转移', '流离'),
    ('是否发动流离，弃一张牌，将此杀转移', '流离'),
    ('是否发动雷击，选择武将判定他可能受到2点伤害', '雷击'),
    ('否发动雷击，选择武将判定他可能受', '雷击'),
    ('（苦肉]可以失去1体力然关平华佗', '苦肉'),
    ('（苦肉]可以失去1体', '苦肉'),
    ('你可以弃置一张同花色手艹1血', None),
    ('你可以弃置一张同花色手牌1血', None),
]


def _prompt_frame(text, number=1, badge=None):
    frame = {'number': number, 'source_sha256': 'unit-test',
             'prompt': text, 'controls': PROMPT_BUTTONS,
             'ocr_extra': {'play_prompt': text}}
    if badge:
        frame['ocr_extra']['death_prompt'] = badge
    return frame


def test_dictionary_parses_real_ocr_prompts_with_high_rate():
    parsed, matched = 0, []
    for text, expected in REAL_SKILL_PROMPTS:
        row = skill_events.read_skill_prompt(_prompt_frame(text), DAQIAO)
        if expected is None:
            continue
        parsed += 1
        assert row is not None, text
        assert row['name'] == expected, (text, row.get('name'))
        matched.append(row['name'])
    # 国色/流离/雷击/苦肉（含截断、OCR 错字）全部可判技能名
    assert parsed == len([item for item in REAL_SKILL_PROMPTS
                          if item[1] is not None])
    assert matched.count('国色') == 2 and matched.count('流离') == 3


def test_guose_prompt_extracts_conversion_and_timing():
    row = skill_prompts.parse_prompt('你可以发动国色，将方块牌当乐不思蜀',
                                     buttons=('确定', '取消'),
                                     skill_names=('国色',))
    assert row['kind'] == 'SKILL' and row['skill'] == '国色'
    assert row['timing'] == 'ACTIVATE'
    assert row['conversion'] == {'from': '方块牌', 'to': '乐不思蜀'}
    assert row['status'] == 'CONFIRMED'


def test_liuli_prompt_ocr_fix_and_fields():
    row = skill_prompts.parse_prompt('是否发动流离，弃一张牌，将此杀转移给灬',
                                     buttons=('确定', '取消'),
                                     skill_names=('流离',))
    assert row['skill'] == '流离'
    assert row['timing'] == 'ASK'
    assert row['cost_type'] == 'CARD'
    assert row['target'] == 'TRANSFER'
    assert '谁' in row['normalized']      # 灬 → 谁


def test_hand_ocr_fix_and_partial_prompt_is_candidate():
    row = skill_prompts.parse_prompt('（苦肉]可以失去1体',
                                     buttons=('确定', '取消'),
                                     skill_names=('苦肉',))
    assert row['skill'] == '苦肉' and row['cost_type'] == 'HP'
    assert row['status'] == 'CANDIDATE'
    assert '提示残缺' in (row['reason'] or '')

    fix = skill_prompts.parse_prompt('你可以弃置一张同花色手艹1血',
                                     buttons=('确定', '取消'),
                                     skill_names=('国色', '流离'))
    assert '手牌' in fix['normalized']    # 手艹 → 手牌
    assert fix['kind'] == 'CARD_PROMPT' and fix['cost_type'] == 'CARD'


def test_non_skill_prompts_are_classified_without_guessing_skill():
    cases = {
        '请弃牌1张': 'SELECT_CARD',
        '点击确定弃牌': 'SELECT_CARD',
        '请选目标，获得目标角色牌区一': 'CARD_TAKE',
        '请选择杀的目标': 'SELECT_TARGET',
        '请出张闪': 'RESPONSE_CARD',
        '请等待其桃': 'RESPONSE_CARD',
        '是否更换手牌？（本局共可换1次）': 'MULLIGAN',
        '过河拆桥对张角即将生效是否无懈可击？': 'NULLIFICATION',
        '当前应当你出牌了': 'PLAY_TURN',
    }
    for text, expected in cases.items():
        row = skill_prompts.parse_prompt(text, buttons=('确定', '取消'))
        assert row['kind'] == 'CARD_PROMPT', (text, row['kind'])
        assert row.get('prompt_class') == expected, (text, row)
        assert row['skill'] is None


def test_garbage_prompt_is_unknown_with_reason():
    row = skill_prompts.parse_prompt('身份亍也王占初髟', buttons=('确定',))
    assert row['kind'] == 'UNKNOWN' and row['status'] == 'UNKNOWN'
    assert row['reason'] == 'NO_DICTIONARY_MATCH'
    assert row['skill'] is None
    assert skill_events.read_skill_prompt(_prompt_frame('身份亍也王占初髟'),
                                          DAQIAO) is None


def test_prompt_only_needs_two_consecutive_frames_to_confirm():
    tracker = skill_events.SkillEventTracker()
    text = '是否发动流离，弃一张牌，将此杀转移'
    first = tracker.observe(_prompt_frame(text, 1), DAQIAO)
    uses = [row for row in first['events'] if row['event'] == skill_events.SKILL_USE]
    assert uses and uses[-1]['status'] == 'CANDIDATE'
    assert uses[-1]['skill'] == '流离'
    assert uses[-1]['prompt_text'] == text
    assert uses[-1]['source'] == 'PROMPT_TEXT'
    second = tracker.observe(_prompt_frame(text, 2), DAQIAO)
    confirmed = [row for row in second['events']
                 if row['event'] == skill_events.SKILL_USE
                 and row['status'] == 'CONFIRMED']
    assert confirmed, second['events']
    payload = confirmed[-1]['payload']
    assert payload['cost_type'] == 'CARD'
    assert payload['target_requirement'] == 'TRANSFER'
    assert confirmed[-1]['prompt_match']['rule'] in ('SKILL_DICTIONARY',
                                                     'SKILL_NAME_ONLY')


def test_prompt_and_badge_conflict_is_not_confirmed():
    tracker = skill_events.SkillEventTracker()
    frame = _prompt_frame('是否发动流离，弃一张牌，将此杀转移', 1, badge='国色')
    result = tracker.observe(frame, DAQIAO)
    uses = [row for row in result['events']
            if row['event'] == skill_events.SKILL_USE]
    assert uses and uses[-1]['skill'] == '流离'
    assert uses[-1]['status'] == 'CANDIDATE'
    assert uses[-1]['source'] == 'PROMPT_CONFLICT'
    second = tracker.observe(_prompt_frame('是否发动流离，弃一张牌，将此杀转移',
                                           2, badge='国色'), DAQIAO)
    assert not [row for row in second['events']
                if row['event'] == skill_events.SKILL_USE
                and row['status'] == 'CONFIRMED']


def test_prompt_observation_classifies_card_request_prompts():
    tracker = skill_events.SkillEventTracker()
    frame = {'number': 5, 'source_sha256': 'unit-test',
             'prompt': '请弃牌1张', 'controls': PROMPT_BUTTONS,
             'ocr_extra': {'play_prompt': '请弃牌1张'}}
    result = tracker.observe(frame, DAQIAO)
    observation = result.get('prompt_observation')
    assert observation and observation['prompt_class'] == 'SELECT_CARD'
    assert observation['cost_type'] == 'CARD'
    assert observation['evidence_frame'] == 5


def test_gemini_real_texts_are_covered_by_dictionary_rate():
    """实机会话里抓到的技能提示文本整体解析率（提示→技能名）。"""
    texts = [text for text, _expected in REAL_SKILL_PROMPTS]
    parsed = 0
    for text in texts:
        row = skill_prompts.parse_prompt(text, buttons=('确定', '取消'),
                                         skill_names=('国色', '流离', '雷击',
                                                      '苦肉'))
        # 验收口径：能解析出“技能名”或“时机/费用”即算解析成功（提示行）。
        if row['skill'] or row['timing']:
            parsed += 1
    assert parsed / len(texts) >= 0.9, (parsed, len(texts))

# ---- task-27：技能名横幅 + 描述式提示（界魏延 奇谋/狂骨） -------------

WEIYAN_BOARD = {'SELF': {'general_id': '神话/风/魏延', 'general_name': '魏延'},
                'TOP': {}, 'LEFT': {}, 'RIGHT': {}}
QIMOU_PROMPT = ('牌阶段，你可以失去任意点体力，然后直到：．与其他角色的距离一又，'
                '且你可以多侠用又张')


def _weiyan_frame(number, banner='狂骨奇谋'):
    return {'number': number, 'source_sha256': 'unit-weiyan',
            'board': WEIYAN_BOARD,
            'controls': [{'label_zh': '确定'}, {'label_zh': '取消'}],
            'ocr_extra': {'play_prompt': QIMOU_PROMPT, 'death_prompt': banner}}


def test_banner_skill_known_and_variant_without_false_activation():
    tracker = skill_events.SkillEventTracker()
    first = tracker.observe(_weiyan_frame(1077), WEIYAN_BOARD)
    known = [row for row in first['events']
             if row['event'] == skill_events.SKILL_KNOWN]
    assert known, first['events']
    payload = known[-1]['payload']
    assert '狂骨' in payload['known']
    assert payload['variant']['name'] == '界魏延'
    assert payload['variant']['template_id'] == '界限/风界/界魏延'
    assert not [row for row in first['events']
                if row['event'] == skill_events.SKILL_USE
                and row.get('skill') == '狂骨']
    banner = first['skill_banner']
    assert banner and banner['role'] == 'SELF'
    assert {item['name'] for item in banner['skills']} >= {'狂骨', '奇谋'}
    assert banner['variant']['name'] == '界魏延'


def test_description_prompt_confirms_qimou_after_two_frames():
    tracker = skill_events.SkillEventTracker()
    first = tracker.observe(_weiyan_frame(1934), WEIYAN_BOARD)
    uses = [row for row in first['events']
            if row['event'] == skill_events.SKILL_USE
            and row.get('skill') == '奇谋']
    assert uses and uses[-1]['status'] == 'CANDIDATE'
    assert uses[-1]['source'] == 'DESCRIPTION_TEMPLATE'
    second = tracker.observe(_weiyan_frame(1935), WEIYAN_BOARD)
    confirmed = [row for row in second['events']
                 if row['event'] == skill_events.SKILL_USE
                 and row.get('skill') == '奇谋'
                 and row['status'] == 'CONFIRMED']
    assert confirmed, second['events']
    payload = confirmed[-1]['payload']
    assert payload['cost_type'] == 'HP'
    assert payload['source'] == 'DESCRIPTION_TEMPLATE'
    assert confirmed[-1]['prompt_text']
    assert not [row for row in tracker.events
                if row['event'] == skill_events.SKILL_USE
                and row.get('skill') == '狂骨']


def test_banner_single_skill_frame_does_not_drop_variant():
    tracker = skill_events.SkillEventTracker()
    tracker.observe(_weiyan_frame(1077, banner='狂骨奇谋'), WEIYAN_BOARD)
    second = tracker.observe(_weiyan_frame(1078, banner='狂骨'), WEIYAN_BOARD)
    banner = second['skill_banner']
    assert banner and banner['variant']['name'] == '界魏延'
    assert '奇谋' in {item['name'] for item in banner['skills']}


def test_situation_writes_skill_known_row_and_no_kuanggu_activation():
    from 屏幕桥接.situation import SituationLog
    log = SituationLog()
    for number in (1077, 1078, 1934, 1935):
        log.observe(_weiyan_frame(number, banner='狂骨奇谋'), None, own_seat=1)
    rows = [row for row in log.rows]
    kinds = {row['kind'] for row in rows}
    assert 'SKILL_KNOWN' in kinds
    assert 'SKILL_USE' in kinds
    known = next(row for row in rows if row['kind'] == 'SKILL_KNOWN'
                 and '变体' in row['text'])
    assert '界魏延' in known['text']
    assert '狂骨' in known['text']
    assert known['skill_variant']['template_id'] == '界限/风界/界魏延'
    assert known['known_skills'] and '狂骨' in known['known_skills']
    assert not any(row['kind'] == 'SKILL_USE' and '狂骨' in row['text']
                   for row in rows)
    qimou = [row for row in rows
             if row['kind'] == 'SKILL_USE' and '奇谋' in row['text']]
    assert qimou and '发动技能' in qimou[-1]['text']

