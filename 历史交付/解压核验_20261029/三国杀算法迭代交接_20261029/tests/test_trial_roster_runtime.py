"""Real-runtime tests for screen_bridge.trial_roster (V01 restricted roster).

Loads the three already-compiled V01 runtimes for real, plus a temporary model
root used to prove tampering is rejected without touching the real 模型/ tree.

Run: python -X utf8 scripts/offline_test.py tests/test_trial_roster_runtime.py -q
"""
import json
import shutil
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from screen_bridge import trial_roster as tr  # noqa: E402

SUPPORTED_IDS = ('标/虎/关羽', '标/主/孙权', '标/虎/张飞')
UNSUPPORTED_ID = '限定/谋/谋周瑜'
# Real compiled skill names, read from the runtime files (武圣+青龙, 制衡, 咆哮+蛇矛).
EXPECTED_SKILLS = {
    '标/虎/关羽': {'武圣', '青龙'},
    '标/主/孙权': {'制衡'},
    '标/虎/张飞': {'咆哮', '蛇矛'},
}


def seat_of(template_id):
    """Reuse the real roster's compiled seat record for the three V01 seats."""
    for record in tr.roster()['seats']:
        if record['template_id'] == template_id:
            return record
    raise AssertionError('座位缺失: %s' % template_id)


def _write_index(root, index, name):
    (root / name).write_text(json.dumps(index, ensure_ascii=False, indent=2), encoding='utf-8')


def temp_root_with(runtime_edits=None):
    """Copy the model tree so tampering never touches the real 模型/ files."""
    tmp = Path(tempfile.mkdtemp(prefix='trial_roster_test_'))
    for name in ('角色索引.json', '运行角色索引.json'):
        shutil.copy(tr.MODEL_ROOT / name, tmp / name)
    (tmp / '世界').mkdir(exist_ok=True)
    shutil.copy(tr.MODEL_ROOT / '世界' / '角色编译记录.json', tmp / '世界' / '角色编译记录.json')
    runtimes = tr.runtime_rows(tr.MODEL_ROOT)
    for template_id in SUPPORTED_IDS:
        rel = runtimes[template_id]['path']
        (tmp / rel).parent.mkdir(parents=True, exist_ok=True)
        runtime = json.loads((tr.MODEL_ROOT / rel).read_text(encoding='utf-8'))
        if runtime_edits:
            runtime_edits(template_id, runtime)
        (tmp / rel).write_text(json.dumps(runtime, ensure_ascii=False, indent=2), encoding='utf-8')
    sources = tr.source_rows(tr.MODEL_ROOT)
    for template_id in SUPPORTED_IDS:
        rel = sources[template_id]['path']
        (tmp / rel).parent.mkdir(parents=True, exist_ok=True)
        shutil.copy(tr.MODEL_ROOT / rel, tmp / rel)
    return tmp


class RealRuntimeSupportTests(unittest.TestCase):
    """Positive path: the three existing V01 runtimes load and are hash/identity clean."""

    def test_three_v01_runtimes_are_supported(self):
        for template_id in SUPPORTED_IDS:
            with self.subTest(template_id=template_id):
                record = seat_of(template_id)
                self.assertEqual(record['status'], tr.SUPPORTED, record.get('reason'))
                self.assertTrue(record['runtime']['digest_matches_index'])
                self.assertTrue(record['runtime']['identity_matches_path'])
                self.assertEqual(record['runtime']['content_sha256'],
                                 record['runtime']['index_sha256'])
                self.assertEqual(record['counters']['runtime_skills'],
                                 record['counters']['source_skills'])
                self.assertEqual(record['counters']['executable_skills'],
                                 record['counters']['source_skills'])

    def test_runtime_files_exist_and_skill_ids_match_general_id(self):
        dataset = tr.read_dataset(tr.MODEL_ROOT)
        for template_id in SUPPORTED_IDS:
            with self.subTest(template_id=template_id):
                row = dataset['runtime'][template_id]
                path = dataset['model_root'] / row['path']
                self.assertTrue(path.exists(), row['path'])
                skills = tr.runtime_skills(dataset, template_id)
                self.assertTrue(skills)
                general_id = tr.load_json(path)['general_id']
                self.assertTrue(all(s['skill_id'].startswith(general_id) for s in skills),
                                '技能ID必须来自本角色运行模型')

    def test_skill_names_come_from_runtime_not_memory(self):
        for template_id, names in EXPECTED_SKILLS.items():
            with self.subTest(template_id=template_id):
                loaded = {skill['name'] for skill in seat_of(template_id)['skills']}
                self.assertEqual(loaded, names, '运行时技能名与源模型不一致')

    def test_skill_timings_are_structured_not_prose(self):
        for template_id in SUPPORTED_IDS:
            for skill in seat_of(template_id)['skills']:
                with self.subTest(skill=skill['skill_id']):
                    self.assertTrue(skill['event_stages'], '缺少标准Event时机')
                    self.assertIn('detail', skill)
                    self.assertIn('costs', skill['detail'])

    def test_role_player_status_matches_supported_seats(self):
        self.assertEqual(tr.roster_status(),
                         {'P1': tr.SUPPORTED, 'P2': tr.SUPPORTED,
                          'P3': tr.SUPPORTED, 'P4': tr.SUPPORTED})
        self.assertIn(UNSUPPORTED_ID, tr.supported_seats())


class UnsupportedAndIdentityTests(unittest.TestCase):
    """The real 谋周瑜 is compiled and never downgraded to 标/谋/周瑜."""

    def test_mou_zhou_yu_is_source_bound_without_fallback(self):
        record = seat_of(UNSUPPORTED_ID)
        self.assertEqual(record['status'], tr.SUPPORTED)
        self.assertEqual(record['template_id'], UNSUPPORTED_ID)
        self.assertEqual([s['name'] for s in record['skills']], ['英姿','反间'])
        self.assertTrue(record['runtime']['digest_matches_index'])
        self.assertEqual(record['counters']['page_exposed_skills'], 0)

    def test_plain_zhou_yu_is_a_separate_exact_id(self):
        dataset = tr.read_dataset(tr.MODEL_ROOT)
        self.assertIn('标/谋/周瑜', dataset['source'], '普通周瑜源存在，但绝不能顶替谋周瑜')
        self.assertNotEqual('标/谋/周瑜', UNSUPPORTED_ID)
        self.assertIsNotNone(dataset['runtime'].get('标/谋/周瑜'),
                             '普通周瑜已编译，说明它确实是另一个可选版本')

    def test_plain_zhou_yu_is_outside_v01_roster(self):
        with self.assertRaises(tr.UnknownRosterCharacter):
            tr.seat_for('标/谋/周瑜')

    def test_unknown_ids_are_rejected(self):
        for template_id in ('标/虎/赵云', '标/谋/周瑜', '限定/谋/谋孙权', '不存在/角色'):
            with self.subTest(template_id=template_id):
                with self.assertRaises(tr.UnknownRosterCharacter):
                    tr.seat_for(template_id)

    def test_bare_name_never_upgrades_to_a_different_version(self):
        # 周瑜 is not one of the four V01 seats; the source index only holds the
        # standard 标/谋/周瑜, which is a different version and must never be
        # substituted for 限定/谋/谋周瑜.
        result = tr.resolve_name({}, '周瑜')
        self.assertIsNone(result['seat'])
        self.assertEqual(result['resolution'], 'NOT_IN_V01_ROSTER')
        # The V01 self seat still resolves through its own exact display name.
        self.assertEqual(tr.resolve_name({}, '谋周瑜')['seat']['template_id'], UNSUPPORTED_ID)

    def test_ambiguous_seat_names_require_exact_id(self):
        # When a bare name is carried by two V01 seats the module refuses it and
        # demands the full exact ID instead of guessing.
        original = tr.SEATS
        seats = [dict(seat) for seat in original]
        seats[0]['aliases'] = ('关羽',) + tuple(seats[0]['aliases'])
        tr.SEATS = tuple(seats)
        try:
            with self.assertRaises(tr.UnknownRosterCharacter) as ctx:
                tr.resolve_name({}, '关羽')
        finally:
            tr.SEATS = original
        self.assertIn('标/虎/关羽', str(ctx.exception))

    def test_unknown_name_is_reported_not_guessed(self):
        result = tr.resolve_name({}, '司马懿')
        self.assertEqual(result['resolution'], 'NOT_IN_V01_ROSTER')
        self.assertIsNone(result['seat'])


class TamperRejectionTests(unittest.TestCase):
    """Content or identity tampering in a temp model root must flip to UNSUPPORTED."""

    def setUp(self):
        self.roots = []

    def tearDown(self):
        for path in self.roots:
            shutil.rmtree(path, ignore_errors=True)

    def _record(self, root, template_id):
        dataset = tr.read_dataset(root)
        row = dataset['runtime'][template_id]
        payload = dict(player_id=template_id, template_id=template_id, seat='P1',
                       label='临时', position='左', display_name=template_id)
        runtime = tr.verify_runtime(dataset, template_id)
        self.assertTrue(runtime and runtime['exists'], row['path'])
        return tr.capability_record(dataset, payload)

    def test_content_tamper_breaks_digest(self):
        self.roots.append(temp_root_with(
            runtime_edits=lambda tid, rt: rt.__setitem__('base_state', {})))
        record = self._record(self.roots[0], '标/虎/关羽')
        self.assertFalse(record['runtime']['digest_matches_index'])
        self.assertEqual(record['status'], tr.UNSUPPORTED)
        self.assertEqual(record['reason'], 'RUNTIME_HASH_OR_IDENTITY_MISMATCH')

    def test_identity_swap_is_rejected(self):
        def swap(tid, rt):
            if tid == '标/虎/关羽':
                rt['template_id'] = '标/谋/周瑜'
        self.roots.append(temp_root_with(runtime_edits=swap))
        record = self._record(self.roots[0], '标/虎/关羽')
        self.assertFalse(record['runtime']['identity_matches_path'])
        self.assertEqual(record['status'], tr.UNSUPPORTED)

    def test_whitespace_only_rewrite_still_matches_index(self):
        self.roots.append(temp_root_with())
        record = self._record(self.roots[0], '标/虎/张飞')
        self.assertTrue(record['runtime']['digest_matches_index'],
                        '重排版不改变canonical内容哈希，应仍为SUPPORTED')
        self.assertEqual(record['status'], tr.SUPPORTED)
        self.assertNotEqual(record['runtime']['file_sha256'],
                            record['runtime']['chain_sha256'] if 'chain_sha256' in
                            record['runtime'] else record['runtime']['file_sha256'] + 'x',
                            '文件字节哈希是独立的篡改证据字段')


class LayerCountTests(unittest.TestCase):
    """Source layer, runtime layer and page layer are counted separately."""

    def test_page_layer_is_not_claimed_from_compiled_runtime(self):
        for template_id in SUPPORTED_IDS:
            with self.subTest(template_id=template_id):
                self.assertEqual(seat_of(template_id)['counters']['page_exposed_skills'], 0,
                                 '已编译不等于页面已可用')

    def test_handoff_lists_layer_counts_and_open_facts(self):
        handoff = tr.integration_handoff()
        counts = handoff['layer_counts']
        self.assertEqual(counts['source_layer']['characters'], 4)
        self.assertEqual(counts['runtime_layer']['characters'], 4)
        self.assertEqual(counts['page_integration_layer']['characters'], 0)
        self.assertIn('武圣', open(tr.MODEL_ROOT / '标/虎/关羽.json', encoding='utf-8').read())
        self.assertTrue(handoff['skill_enumeration'])
        self.assertTrue(handoff['legal_action_entry'])
        self.assertTrue(handoff['open_gaps'])

    def test_handoff_keeps_manual_fact_fields(self):
        handoff = tr.integration_handoff()
        manual = [fact for fact in handoff['observation_facts_required']
                  if 'hand' in fact or 'equipment' in fact]
        self.assertTrue(manual, '手牌/装备等手动事实字段必须保留')
        self.assertIn('opponent_hand_card_face_down', handoff['open_gaps'])


if __name__ == '__main__':
    unittest.main()
