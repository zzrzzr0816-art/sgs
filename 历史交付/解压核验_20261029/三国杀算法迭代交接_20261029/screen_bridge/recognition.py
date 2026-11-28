"""Recognize calibrated UI templates only; never infer unobserved cards or click."""
from datetime import datetime, timezone
import hashlib
import json
from pathlib import Path

import cv2
import numpy as np


def read_image(path):
    data = Path(path).read_bytes()
    image = cv2.imdecode(np.frombuffer(data, np.uint8), cv2.IMREAD_GRAYSCALE)
    if image is None:
        raise ValueError('截图无法读取')
    return image, hashlib.sha256(data).hexdigest()


def recognize(image_path, profile_path):
    profile_path = Path(profile_path)
    profile = json.loads(profile_path.read_text(encoding='utf-8'))
    source, digest = read_image(image_path)
    height, width = source.shape
    reference_width, reference_height = profile['reference_size']
    report = {'schema_version': 'screen-observation/1.0',
              'source': str(Path(image_path).resolve()), 'source_sha256': digest,
              'observed_at': datetime.fromtimestamp(Path(image_path).stat().st_mtime, timezone.utc).isoformat(),
              'size': [width, height], 'stage': 'UNKNOWN', 'stage_zh': '界面未识别',
              'controls': [], 'model_api_calls': 0, 'click_executed': False,
              'game_state_complete': False, 'strategy_ready': False,
              'training_eligible': False, 'provenance': 'SCREEN_CAPTURE_TEMPLATE_MATCH'}
    if abs((width / height) / (reference_width / reference_height) - 1) > .02:
        report['reason_zh'] = '窗口比例与标定不一致，停止识别。'
        return report
    normalized = cv2.resize(source, (reference_width, reference_height))
    hits = {}
    for spec in profile['templates']:
        template, _ = read_image(profile_path.parent / spec['file'])
        x1, y1, x2, y2 = spec['search_rect']
        area = normalized[y1:y2, x1:x2]
        th, tw = template.shape
        if th > area.shape[0] or tw > area.shape[1] or float(template.std()) < 3:
            raise ValueError('标定模板或搜索区域无效')
        scores = cv2.matchTemplate(area, template, cv2.TM_CCOEFF_NORMED)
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
    stages = [stage for stage in profile['stages'] if set(stage['requires']) <= hits.keys()]
    if len(stages) != 1:
        report['reason_zh'] = '没有匹配到唯一已标定界面，停止自动操作。'
        return report
    stage = stages[0]
    report.update(stage=stage['id'], stage_zh=stage['label_zh'],
                  controls=[hits[key] for key in stage['requires']],
                  reason_zh='仅识别了界面控件；尚未重建完整牌局，不输出出牌策略。')
    return report
