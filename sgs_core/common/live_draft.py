from sgs_core.paths import PROFILE_DIR  # noqa: E402
from functools import lru_cache
import re
from pathlib import Path

import cv2
import numpy as np

from 决策引擎.v2.core.config import default_config
from 决策引擎.v2.htn.scoring import character_profile, draft_score
from 决策引擎.v2.skills.skill_ir_adapter import load_skill_catalog
from sgs_core.vision.local_ocr import recognize_regions
from .trial_roster import MODEL_ROOT, source_rows


SEAT_ORDER = ['P1', 'P2', 'P3', 'P4']
SLOTS = [(f'{row}_{index}', x, y, row) for row, y, count in
         [('SELF', 451, 5), ('ALLY', 590, 2)] for index, x in
         enumerate(range(27, 27 + 77 * count, 77))]


@lru_cache(maxsize=1)
def _draft_data():
    names = {}
    for template, row in source_rows().items():
        names.setdefault(row['name'], []).append(template)
    return names, load_skill_catalog(MODEL_ROOT), default_config()


def _clean_name(text):
    return re.sub(r'[^\u3400-\u9fff]', '', text)


@lru_cache(maxsize=1)
def _seat_templates():
    path = PROFILE_DIR / 'draft_seat_digits.png'
    strip = cv2.imdecode(np.frombuffer(path.read_bytes(), np.uint8), cv2.IMREAD_GRAYSCALE)
    return np.hsplit(strip, 4)


def _read_seat(image):
    # White numeral on the blue badge immediately above the self portrait.
    crop = image[340:363, 225:248]
    ink = np.clip((crop.min(axis=2).astype(np.int16)-105)*3, 0, 255).astype(np.uint8)
    scores = [float(cv2.matchTemplate(ink, glyph, cv2.TM_CCOEFF_NORMED).max())
              for glyph in _seat_templates()]
    best, runner_up = sorted(range(4), key=lambda i: -scores[i])[:2]
    return best+1 if scores[best]>=0.78 and scores[best]-scores[runner_up]>=0.10 else None


def read_draft(image):
    """Read only the fixed 431×788 2v2 candidate layout."""
    regions = {}
    for slot,x,y,_ in SLOTS:
        regions[slot] = {'rect': [x,y+64,x+64,y+84]}
        regions[slot+'_wide'] = {'rect': [x-8,y+64,x+65,y+87]}
    texts = recognize_regions(image, regions)
    names, catalog, config = _draft_data()
    seat = _read_seat(image)
    hsv = cv2.cvtColor(image, cv2.COLOR_BGR2HSV)
    candidates = []
    for slot,x,y,row in SLOTS:
        raw = texts[slot]['compact_text']
        alternate = texts[slot+'_wide']['compact_text']
        recognized = {_clean_name(text) for text in (raw, alternate)
                      if len(names.get(_clean_name(text), [])) == 1}
        name = next(iter(recognized)) if len(recognized) == 1 else None
        template = names[name][0] if name else None
        profile = character_profile(catalog, template) if template else None
        edge = hsv[y-4:y+3, x+5:x+53]
        gold = ((edge[:,:,0]>=12)&(edge[:,:,0]<=40)&
                (edge[:,:,1]>=55)&(edge[:,:,2]>=185))
        highlight = bool(np.any(np.count_nonzero(gold, axis=1)>=35))
        candidates.append({'slot': slot, 'center': [x+31,y+31], 'row': row,
                           'raw_name': raw or alternate, 'name': name if template else None,
                           'template_id': template, 'executable': profile is not None,
                           'highlight': highlight})
    eligible = [c for c in candidates if c['row']=='SELF' and c['executable']]
    for candidate in eligible:
        if seat is not None:
            profile = character_profile(catalog, candidate['template_id'])
            candidate['score'] = draft_score(profile, None, SEAT_ORDER[seat-1], SEAT_ORDER, config)
    ranked = sorted((c for c in eligible if 'score' in c),
                    key=lambda c: (-c['score'],c['template_id']))
    selected = [c for c in candidates if c['highlight']]
    return {'seat': seat, 'candidates': candidates,
            'recommendation': ranked[0] if len(ranked) >= 2 else None,
            'selected_slot': selected[0]['slot'] if len(selected) == 1 else None,
            'selected_slots': [c['slot'] for c in selected]}

def draft_fingerprint(image):
    """Cache OCR across frames where the draft labels and slot borders match."""
    return (
        image[315:365, 188:250].tobytes(),
        *(image[y-4:y+4, x:x+64].tobytes() + image[y+64:y+87, x-8:x+65].tobytes()
          for _, x, y, _ in SLOTS),
    )
