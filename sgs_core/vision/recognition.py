"""Recognize calibrated UI templates only; never infer unobserved cards or click."""
from datetime import datetime, timezone
from functools import lru_cache
import hashlib
import json
import re
from pathlib import Path

import cv2
import numpy as np


def read_image(path):
    data = Path(path).read_bytes()
    image = cv2.imdecode(np.frombuffer(data, np.uint8), cv2.IMREAD_GRAYSCALE)
    if image is None:
        raise ValueError('截图无法读取')
    return image, hashlib.sha256(data).hexdigest()


@lru_cache(maxsize=4)
def _load_profile(profile_path, revision):
    path = Path(profile_path)
    profile = json.loads(path.read_text(encoding='utf-8'))
    templates = {spec['id']: read_image(path.parent / spec['file'])[0]
                 for spec in profile['templates']}
    return profile, templates


def load_profile(profile_path):
    """Profile plus decoded templates, cached until the file changes."""
    path = Path(profile_path)
    return _load_profile(str(path.resolve()), path.stat().st_mtime_ns)


# 提示面板文字区域（归一化到 431x788 后的坐标）。
PANEL_PROMPT_REGIONS = {
    'panel_prompt': {'rect': [88, 536, 368, 600]},
    'panel_prompt_narrow': {'rect': [100, 540, 340, 572]},
}


def _panel_prompt_text(gray):
    """读操作面板上的提示文字；OCR 不可用时返回空串（阶段仍回落到提示面板）。"""
    try:
        from sgs_core.vision.local_ocr import recognize_regions
        rows = recognize_regions(gray, PANEL_PROMPT_REGIONS)
    except Exception:
        return ''
    parts = [rows[key]['compact_text'] for key in PANEL_PROMPT_REGIONS if key in rows]
    return ''.join(part for part in parts if part)


def _panel_stage(text):
    """提示文字 → 阶段。只按明确的界面词语分类，词语不命中就回落到通用提示面板。"""
    if any(word in text for word in ('视为', '当作', '转化为', '当成', '当【')):
        return 'SKILL_PROMPT', '技能/转化提示'
    if any(word in text for word in ('发动', '是否使用技能', '是否发动')):
        return 'SKILL_PROMPT', '技能确认'
    if any(word in text for word in ('请选目标', '选择目标', '选择一名', '选目标', '选择角色')):
        return 'SELECT_TARGET', '选择目标'
    # “请选择杀的目标 / 请选择【杀】的目标 / 选择火杀的目标”等变体
    if re.search(r'(请?选[择]?|选择).{0,6}目标', text) or re.search(r'选择.{0,4}(角色|一名)', text):
        return 'SELECT_TARGET', '选择目标'
    if any(word in text for word in ('请选择一张', '选一张', '选择一张', '弃一张', '弃1张')):
        return 'SELECT_CARD', '选择牌'
    return 'PROMPT_PANEL', '操作提示面板'


def recognize(source, profile_path, *, match=None):
    """标定模板识别入口；返回附带 subrequest 兜底（面板级）的观测报告。"""
    report = _recognize_impl(source, profile_path, match=match)
    try:
        from sgs_core.common.subrequest import build_panel_subrequest
        report['subrequest'] = build_panel_subrequest(report)
    except Exception as error:  # 子请求识别失败不影响既有识别结果
        report['subrequest_error'] = str(error)
    try:
        if report.get('stage') not in ('HUMAN_ROOM', 'SELECT_GENERAL',
                                       'MATCH_RESULT', 'DEAD_SPECTATING'):
            gray = _prompt_gray(source)
            if gray is not None:
                evidence = read_prompt_evidence(gray) or {}
                if evidence.get('prompt_request') is not None:
                    report['prompt_request'] = evidence['prompt_request']
                if evidence.get('conversion_map'):
                    report['conversion_map'] = evidence['conversion_map']
                    report['conversion_skills'] = sorted(evidence['conversion_map'])
                if evidence.get('skill_banner_skills'):
                    report['skill_banner_skills'] = evidence['skill_banner_skills']
    except Exception as error:  # 提示解析失败不影响识别结果
        report['prompt_request_error'] = str(error)
    return report


def _prompt_gray(source):
    """提示解析用的灰度图（431x788 归一化）；失败返回 None。"""
    try:
        if isinstance(source, (str, Path)):
            data = Path(source).read_bytes()
            image = cv2.imdecode(np.frombuffer(data, np.uint8), cv2.IMREAD_COLOR)
            if image is None:
                return None
        else:
            image = source
        if image is None:
            return None
        if image.shape[:2] != (788, 431):
            image = cv2.resize(image, (431, 788))
        return image
    except Exception:
        return None


def _recognize_impl(source, profile_path, *, match=None):
    profile, templates = load_profile(profile_path)
    if isinstance(source, (str, Path)):
        image, digest = read_image(source)
        observed_at = datetime.fromtimestamp(Path(source).stat().st_mtime, timezone.utc).isoformat()
        source_text = str(Path(source).resolve())
    else:
        image = source if source.ndim == 2 else cv2.cvtColor(source, cv2.COLOR_BGR2GRAY)
        digest = hashlib.sha256(np.ascontiguousarray(image).tobytes()).hexdigest()
        observed_at = datetime.now(timezone.utc).isoformat()
        source_text = 'live-frame'
    height, width = image.shape
    reference_width, reference_height = profile['reference_size']
    report = {'schema_version': 'screen-observation/1.0',
              'source': source_text, 'source_sha256': digest,
              'observed_at': observed_at,
              'size': [width, height], 'stage': 'UNKNOWN', 'stage_zh': '界面未识别',
              'controls': [], 'model_api_calls': 0, 'click_executed': False,
              'game_state_complete': False, 'strategy_ready': False,
              'training_eligible': False, 'provenance': 'SCREEN_CAPTURE_TEMPLATE_MATCH'}
    if abs((width / height) / (reference_width / reference_height) - 1) > .02:
        report['reason_zh'] = '窗口比例与标定不一致，停止识别。'
        return report
    normalized = cv2.resize(image, (reference_width, reference_height))
    hits = {}
    for spec in profile['templates']:
        template = templates[spec['id']]
        x1, y1, x2, y2 = spec['search_rect']
        area = normalized[y1:y2, x1:x2]
        th, tw = template.shape
        if th > area.shape[0] or tw > area.shape[1] or float(template.std()) < 3:
            raise ValueError('标定模板或搜索区域无效')
        scores = (match(area, template) if match else
                  cv2.matchTemplate(area, template, cv2.TM_CCOEFF_NORMED))
        _, maximum, _, location = cv2.minMaxLoc(scores)
        if maximum < spec.get('threshold', .94):
            continue
        # Reject two equally plausible occurrences instead of picking the first.
        remaining = scores.copy()
        lx, ly = location
        remaining[max(0, ly-th//2):ly+th//2+1, max(0, lx-tw//2):lx+tw//2+1] = -1
        if maximum - float(remaining.max()) < spec.get('minimum_margin', .03):
            continue
        center = [round((x1 + lx + tw / 2) * width / reference_width),
                  round((y1 + ly + th / 2) * height / reference_height)]
        hits[spec['id']] = {'id': spec['id'], 'label_zh': spec['label_zh'],
                            'score': round(float(maximum), 4), 'center': center,
                            'role': spec['role']}
    # 操作提示面板（确定/取消 + 提示文字）：只在这两个按钮同时命中时做 OCR 分类，
    # 把原来落到 UNKNOWN/普通出牌的阶段细分成 选择目标/选择牌/技能与转化提示。
    if {'panel_confirm', 'panel_cancel'} <= hits.keys():
        prompt_text = _panel_prompt_text(normalized)
        stage_id, stage_zh = _panel_stage(prompt_text)
        report.update(
            stage=stage_id, stage_zh=stage_zh,
            controls=[hits[key] for key in ('panel_confirm', 'panel_cancel')],
            stage_source='PROMPT_PANEL_OCR', prompt_text=prompt_text,
            reason_zh='识别到操作提示面板；仅描述界面，不推断点击。')
        return report
    stages = [stage for stage in profile['stages'] if set(stage['requires']) <= hits.keys()]
    if len(stages) > 1:
        # Two complete stage matches would need an arbitrary choice; refuse.
        report['reason_zh'] = '没有匹配到唯一已标定界面，停止自动操作。'
        return report
    if not stages:
        # A room requires all calibrated markers to establish the bot seats.
        # Other screens can use an anchor while an animation hides a marker.
        for fallback in ('MULLIGAN', 'DISCARD_SELECTION',
                         'MATCH_RESULT', 'DEAD_SPECTATING'):
            stage = next((row for row in profile['stages'] if row['id'] == fallback), None)
            if not stage:
                continue
            present = [key for key in stage['requires'] if key in hits]
            anchor = {'MULLIGAN': 'keep_hand',
                      'DISCARD_SELECTION': 'discard_prompt', 'MATCH_RESULT': 'return_room',
                      'DEAD_SPECTATING': 'dead_notice'}[fallback]
            if anchor in present:
                report.update(stage=stage['id'], stage_zh=stage['label_zh'],
                              controls=[hits[key] for key in present],
                              stage_source='TEMPLATE_ANCHOR',
                              reason_zh='仅识别了界面控件；尚未重建完整牌局，不输出出牌策略。')
                return report
        report['reason_zh'] = '没有匹配到唯一已标定界面，停止自动操作。'
        return report
    stage = stages[0]
    report.update(stage=stage['id'], stage_zh=stage['label_zh'],
                  controls=[hits[key] for key in stage['requires']],
                  reason_zh='仅识别了界面控件；尚未重建完整牌局，不输出出牌策略。')
    return report

# ---- 响应/弃牌提示解析（task-33） ------------------------------------
# 提示区域（归一化到 431x788）：play_prompt 是操作提示主区域；
# panel_prompt 是确定/取消面板上方的提示。两处都读，合并后解析。
PROMPT_REQUEST_REGIONS = {
    'play_prompt': {'rect': [100, 542, 340, 566]},
    'panel_prompt': {'rect': [88, 536, 368, 600]},
    # SELF 技能名横幅（与 skill_events 的 death_prompt 区域一致）：
    # 用来解析转化技关系（龙胆/武圣/国色…）。
    'skill_banner': {'rect': [20, 625, 410, 715], 'white_text': True},
}
_CN_NUMBER = {'一': 1, '两': 2, '二': 2, '三': 3, '四': 4, '五': 5,
              '六': 6, '七': 7, '八': 8, '九': 9, '十': 10}
_CARD_WORDS = ('无懈可击', '火杀', '雷杀', '冰杀', '闪', '杀', '桃', '酒')
_PROMPT_REQUESTS = (
    ('RESPONSE_CARD',
     re.compile(r'请出(?:了)?(?:([0-9一二两三四五六七八九十]+))?张?'
                r'(无懈可击|火杀|雷杀|冰杀|闪|杀|桃|酒)')),
    ('DISCARD',
     re.compile(r'请弃牌(?:([0-9一二两三四五六七八九十]+))?张')),
    ('DISCARD',
     re.compile(r'(?:^|[^请])弃(?:置)?([0-9一二两三四五六七八九十]+)?张')),
    ('DISCARD_CONFIRM', re.compile(r'点击确定弃牌')),
    ('SELECT_CARD', re.compile(r'请选择(?:([0-9一二两三四五六七八九十]+))?张牌')),
    ('SELECT_TARGET', re.compile(r'请选择(.{0,6}?)的目标')),
    ('WAIT_CARD',
     re.compile(r'请等待(?:其他[人角色]*)?(?:使用)?(桃|杀|闪|酒|无懈可击)')),
)


def _number(value):
    if value is None:
        return None
    if value.isdigit():
        return int(value)
    return _CN_NUMBER.get(value[0])


def parse_prompt_request(text, conversion_map=None):
    """提示文本 → 结构化请求；识别不了返回 None（不猜）。

    响应类请求会带“可接受牌”：need=闪 且 SELF 有龙胆（杀当闪）时
    acceptable=[{'name':'闪'}, {'name':'杀','via':'龙胆'}]；
    弃牌/其它提示带 conversion_skills（转化技名列表）。
    OCR 容错：请出张闪/请出了闪 → 闪×1；请弃牌张 → 张数未知（None）。
    """
    if not isinstance(text, str):
        return None
    normalized = re.sub(r'[\s，。、．·「」【】\[\]（）()]', '', text)
    if not normalized:
        return None
    for kind, pattern in _PROMPT_REQUESTS:
        found = pattern.search(normalized)
        if not found:
            continue
        groups = found.groups()
        payload = {'kind': kind, 'raw_text': text,
                   'source': 'PROMPT_OCR'}
        if conversion_map:
            payload['conversion_skills'] = sorted(conversion_map)
        if kind == 'RESPONSE_CARD':
            count = _number(groups[0]) if groups else None
            needed = groups[1] if len(groups) > 1 else None
            payload.update(cards_needed=count or 1,
                           card_names=[needed] if needed else [],
                           need={'name': needed, 'count': count or 1})
            try:
                from sgs_core.vision.skill_prompts import acceptable_cards
                payload['acceptable'] = acceptable_cards(needed, conversion_map)
            except Exception:
                payload['acceptable'] = ([{'name': needed}] if needed else [])
        elif kind == 'DISCARD':
            count = _number(groups[0]) if groups else None
            payload.update(cards_needed=count, card_names=[],
                           need={'name': None, 'count': count},
                           acceptable=None)
        elif kind == 'SELECT_CARD':
            payload.update(cards_needed=_number(groups[0]) if groups else None,
                           card_names=[])
        elif kind == 'SELECT_TARGET':
            payload.update(cards_needed=None, card_names=[],
                           target_hint=groups[0] if groups else None,
                           need=None, acceptable=None)
        elif kind == 'WAIT_CARD':
            needed = groups[0] if groups else None
            payload.update(cards_needed=None,
                           card_names=[needed] if needed else [],
                           need={'name': needed, 'count': None})
            try:
                from sgs_core.vision.skill_prompts import acceptable_cards
                payload['acceptable'] = acceptable_cards(needed, conversion_map)
            except Exception:
                payload['acceptable'] = None
        else:
            payload.update(cards_needed=None, card_names=[])
        return payload
    return None


def read_prompt_evidence(image):
    """OCR 提示区域 + 技能名横幅 → {prompt_request, conversion_map, ...}。

    传彩色 BGR 图：局部 OCR 的 white_text 遮罩需要 3 通道（与 worker 一致）。
    """
    if image is None or getattr(image, 'ndim', 0) not in (2, 3):
        return None
    try:
        from sgs_core.vision.local_ocr import recognize_regions
        rows = recognize_regions(image, PROMPT_REQUEST_REGIONS)
    except Exception:
        return None
    banner_text = ((rows.get('skill_banner') or {}).get('compact_text') or '')
    prompt_texts = []
    for key in ('play_prompt', 'panel_prompt'):
        row = rows.get(key) or {}
        text = row.get('compact_text') or ''
        if text and text not in prompt_texts:
            prompt_texts.append(text)
    skill_names = []
    conversion_map = {}
    if banner_text:
        try:
            from sgs_core.vision.skill_prompts import parse_skill_banner, conversion_map_for_skills
            parsed_banner = parse_skill_banner(banner_text)
            # 转化技只认横幅精确命中的技能名：模糊容错（青虹→青龙）会把
            # 装备/其它技能误当成 SELF 的转化技，宁缺勿错。
            skill_names = list(dict.fromkeys(parsed_banner['skills']))
            conversion_map = conversion_map_for_skills(skill_names)
        except Exception:
            skill_names, conversion_map = [], {}
    request = None
    for text in prompt_texts:
        request = parse_prompt_request(text, conversion_map=conversion_map)
        if request is not None:
            break
    return {'prompt_request': request,
            'conversion_map': conversion_map,
            'skill_banner_skills': skill_names,
            'prompt_texts': prompt_texts,
            'skill_banner_text': banner_text}


def read_prompt_request_text(gray):
    """兼容旧接口：只返回 prompt_request。"""
    evidence = read_prompt_evidence(gray)
    return evidence.get('prompt_request') if evidence else None

