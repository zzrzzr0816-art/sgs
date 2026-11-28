"""Archive user evidence and emit the five confirmed mechanism contracts."""
import hashlib
import json
import shutil
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
ATTACHMENTS = ROOT / '.codex-remote-attachments/01a11df4-5122-7321-abc2-e0c283653067/c7e98ebd-43b2-495c-af13-0d2b3fac38aa'

TEXTS = [
 ('ZHULU', '逐鹿', '1-1001033675.jpg', '拼点的一种子类型，参与拼点的人数可以是2至X人，参与者各拿出1张手牌进行拼点，同时亮出手牌并比拼结果，点数唯一最大的角色获胜。'),
 ('QIANGGONG', '强攻', '2-1001033676.jpg', '选择强攻时，先执行强攻效果，然后依次执行其余选项，执行完毕后，须选择除强攻选项外的一项将其删除。当选项仅剩强攻和另一项时，无法选择强攻。'),
 ('YIZHI', '移志', '3-1001033677.jpg', '移志技具有“昔”和“今”两种技能状态及其对应效果，同一时间只有一种效果生效；游戏开始时，移志技处于“昔”状态，当你执行“移志”后，会切换到另一种状态；如无额外说明，每局游戏仅可执行一次“移志”。'),
 ('CHENGQI_JINXUE', '成器/进学', '4-1001033678.jpg', '“成器（X）”，X为该技能本局游戏发动次数上限。成器技每次发动后，必须满足“进学”条件，才可继续发动。'),
 ('FENWU', '奋武技', '5-1001033674.jpg', '奋武技的使用次数为（本轮你造成和受到的伤害值）+1，且每轮至多发动5次。'),
]


def build():
    contracts = {
      'ZHULU': {'type': 'PINDIAN_SUBTYPE', 'participant_count': {'min': 2, 'max': {'ref': 'skill.participant_limit'}},
        'material': {'owner': 'EACH_PARTICIPANT', 'zones': ['HAND'], 'count': 1},
        'reveal': {'event': 'PINDIAN_REVEAL', 'simultaneous': True},
        'result': {'event': 'PINDIAN_RESULT', 'winner': 'UNIQUE_MAX_EFFECTIVE_RANK', 'tied_max_winner': None},
        'cleanup': {'event': 'PINDIAN_END', 'policy': 'INHERIT_PINDIAN_AND_SKILL_OVERRIDES'}},
      'QIANGGONG': {'activation': {'event': 'CHOICE_WINDOW_OPEN', 'minimum_remaining_options': 3},
        'order': ['STRONG_OPTION', 'OTHER_OPTIONS_IN_DECLARED_ORDER'],
        'post_resolution': {'event': 'CHOICE_WINDOW_OPEN', 'delete_count': 1, 'exclude': ['STRONG_OPTION'],
           'deletion_duration': 'MATCH_END'}},
      'YIZHI': {'states': ['XI', 'JIN'], 'initial': 'XI', 'simultaneous_active_states': 1,
        'switch': 'TO_OTHER_STATE', 'usage_limit': {'scope': 'MATCH', 'count': 1, 'skill_override_allowed': True},
        'activation_window': {'ref': 'skill.will_shift_timing'}},
      'CHENGQI_JINXUE': {'usage_limit': {'scope': 'MATCH', 'count': {'ref': 'skill.chengqi_x'}},
        'first_use_requires_advancement': False, 'after_each_use': 'REQUIRE_ADVANCEMENT_CONDITION_SATISFACTION',
        'advancement_condition': {'ref': 'skill.jinxue_condition'},
        'advancement_progress_reset': 'SKILL_CONDITION_SPECIFIC_NOT_DEFINED_BY_SCREENSHOT'},
      'FENWU': {'usage_limit': {'scope': 'ROUND', 'count': {'op': 'MIN', 'args': [5,
         {'op': 'ADD', 'args': [1, {'ref': 'round.owner_damage_dealt'}, {'ref': 'round.owner_damage_received'}]}]}},
        'quota_recheck': 'BEFORE_EACH_ACTIVATION', 'reset': 'ROUND_BOUNDARY'},
    }
    records = []
    for mechanism, name, filename, transcript in TEXTS:
        original = ATTACHMENTS / filename
        archived = ROOT / '武将建模/规则IR/来源图片' / filename
        image = original if original.exists() else archived
        archived.parent.mkdir(parents=True, exist_ok=True)
        if image != archived:
            shutil.copyfile(image, archived)
        records.append({'mechanism_id': mechanism, 'name': name, 'image_path': archived.relative_to(ROOT).as_posix(),
            'original_attachment_path': original.relative_to(ROOT).as_posix(),
            'image_sha256': hashlib.sha256(image.read_bytes()).hexdigest(), 'transcript': transcript,
            'evidence': 'USER_SUPPLIED_SCREENSHOT_20261009', 'contract': contracts[mechanism]})
    target = ROOT / '武将建模/规则IR/机制来源.json'
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(json.dumps({'schema_version': 'mechanism-evidence/1.0', 'mechanisms': records},
                                 ensure_ascii=False, indent=2) + '\n', encoding='utf8')
    return records


if __name__ == '__main__':
    print('Archived', len(build()), 'mechanisms')
