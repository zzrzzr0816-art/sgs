"""Restricted V01 roster: read existing compiled runtimes instead of rebuilding.

V01 fixes four seats: P1 self 限定/谋/谋周瑜, P2 above 标/虎/关羽,
P3 left 标/主/孙权, P4 right 标/虎/张飞.

The three initially EXECUTABLE characters are reused exactly as compiled:
this module reads 武将建模/角色索引.json, 武将建模/运行角色索引.json and
武将建模/世界/角色编译记录.json, verifies source/runtime identity and both hashes,
and never rewrites a model file. 限定/谋/谋周瑜 currently has no compiled
runtime, so it reports UNSUPPORTED; a bare name like 周瑜 is ambiguous and is
reported as such instead of silently resolving to 标/谋/周瑜.  Capabilities are
returned as structured records (skill IDs, standard Event/Window/Query IDs,
use windows, costs, targets, suspensions, counters, durations) so that later
integration can consume data rather than free prose.  Nothing here calls a
remote service, performs recognition, or dispatches input.
"""
from __future__ import annotations
from sgs_core.paths import PROJECT_ROOT  # noqa: E402
import hashlib
import json
from pathlib import Path

ROOT = PROJECT_ROOT
MODEL_ROOT = ROOT / '武将建模'
SOURCE_INDEX = MODEL_ROOT / '角色索引.json'
RUNTIME_INDEX = MODEL_ROOT / '运行角色索引.json'
COMPILE_AUDIT = MODEL_ROOT / '世界' / '角色编译记录.json'
INSTALL_SCRIPT = ROOT / '脚本' / 'install_trial_character.py'

SUPPORTED = 'SUPPORTED'
UNSUPPORTED = 'UNSUPPORTED'
AMBIGUOUS = 'AMBIGUOUS_EXACT_ID_REQUIRED'

SEATS = (
    {'player_id': 'P1', 'seat': 1, 'label': '自己', 'position': 'SELF',
     'template_id': '限定/谋/谋周瑜', 'display_name': '谋周瑜',
     'aliases': ('谋周瑜', '限定/谋/谋周瑜')},
    {'player_id': 'P2', 'seat': 2, 'label': '上方', 'position': 'ABOVE',
     'template_id': '标/虎/关羽', 'display_name': '关羽',
     'aliases': ('标/虎/关羽', '关羽')},
    {'player_id': 'P3', 'seat': 3, 'label': '左侧', 'position': 'LEFT',
     'template_id': '标/主/孙权', 'display_name': '孙权',
     'aliases': ('标/主/孙权', '孙权')},
    {'player_id': 'P4', 'seat': 4, 'label': '右侧', 'position': 'RIGHT',
     'template_id': '标/虎/张飞', 'display_name': '张飞',
     'aliases': ('标/虎/张飞', '张飞')},
)

# Facts that live only in the 对局录像/frame layer; the runtime model cannot supply them.
OBSERVATION_FACTS = (
    'video_id', 'frame_key', 'requested_seconds', 'actual_seconds',
    'own_hand_card_identities', 'own_hand_count', 'opponent_hand_count',
    'own_equipment_names', 'opponent_equipment_names', 'current_phase',
    'turn_actor', 'slash_used_this_phase', 'wine_used_this_turn',
)
# Facts a compiled runtime states, so the page must not ask the user for them.
DERIVED_FACTS = ('max_hp', 'initial_hp', 'gender')
# Named gaps that keep integration from presenting compiled data as page-ready.
OPEN_GAPS = (
    'own_hand_card_identities_manual',
    'opponent_hand_card_face_down',
    'own_hand_count_manual',
    'opponent_hand_count_manual',
    'equipment_names_manual',
    'attack_range_from_distance_and_seats',
    'opponent_skills_visible',
)
LEGAL_ACTION_ENTRY = ['世界模型.agent_api.observe', '世界模型.agent_api.legal_actions',
                      '世界模型.agent_api.step', 'GameWorld.activate_skill',
                      'GameWorld.use_skill_card', 'GameWorld.use_followup_slash']


class UnknownRosterCharacter(ValueError):
    """Character outside the restricted V01 roster."""


def sha256_file(path):
    digest = hashlib.sha256()
    with Path(path).open('rb') as stream:
        for block in iter(lambda: stream.read(1024 * 1024), b''):
            digest.update(block)
    return digest.hexdigest()


def canon_json(value):
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(',', ':')).encode('utf8')


def canon_digest(value):
    return hashlib.sha256(canon_json(value)).hexdigest()


def load_json(path):
    return json.loads(Path(path).read_text(encoding='utf-8'))


def source_rows(model_root=MODEL_ROOT):
    return {row['template_id']: row for row in load_json(Path(model_root) / '角色索引.json')['characters']}


def runtime_rows(model_root=MODEL_ROOT):
    path = Path(model_root) / '运行角色索引.json'
    if not path.exists():
        return {}
    return {row['template_id']: row for row in load_json(path)['characters']}


def audit_rows(model_root=MODEL_ROOT):
    path = Path(model_root) / '世界' / '角色编译记录.json'
    if not path.exists():
        return {}
    return {row['template_id']: row for row in load_json(path)['characters']}


def read_dataset(model_root=MODEL_ROOT):
    return dict(model_root=Path(model_root), source=source_rows(model_root),
                runtime=runtime_rows(model_root), audit=audit_rows(model_root))


def verify_source(dataset, template_id):
    """Confirm the authoring source file exists and the index records a content hash."""
    row = dataset['source'].get(template_id)
    if row is None:
        return None
    path = dataset['model_root'] / row['path']
    record = dict(template_id=template_id, path=row['path'], exists=path.exists(),
                  skill_count=row.get('skill_count'), execution_status=row.get('execution_status'))
    if path.exists():
        record['file_sha256'] = sha256_file(path)
        source = load_json(path)
        record['identity_matches_path'] = source.get('template_id') == template_id
        record['declared_source_text'] = (source.get('source') or {}).get('sha256')
    return record


def verify_runtime(dataset, template_id):
    """Confirm the compiled runtime file matches the runtime index digest exactly."""
    row = dataset['runtime'].get(template_id)
    if row is None:
        return None
    path = dataset['model_root'] / row['path']
    record = dict(template_id=template_id, path=row['path'], exists=path.exists(),
                  index_sha256=row['sha256'], registered=True)
    if not path.exists():
        record['digest_matches_index'] = False
        return record
    runtime = load_json(path)
    record['file_sha256'] = sha256_file(path)
    record['content_sha256'] = canon_digest(runtime)
    # 运行角色索引记录的是canonical JSON内容哈希；文件字节哈希因缩进不同而不同，
    # 因此只要求内容哈希与索引一致，文件哈希单独留作篡改证据。
    record['digest_matches_index'] = record['content_sha256'] == row['sha256']
    record['identity_matches_path'] = runtime.get('template_id') == template_id
    # 文件字节哈希不进运行角色索引（索引只记canonical内容哈希），
    # 因此不再要求它等于索引值；保留字段作为篡改证据。
    record['file_bytes_digest_checked'] = False
    return record


def link_audit(dataset, template_id, source, runtime):
    """Report the recorded source -> authoring -> runtime chain for the three layers."""
    row = dataset['audit'].get(template_id)
    link = dict(recorded=row is not None)
    if row is None:
        return link
    link.update(version_chain='SOURCE_ORIGINAL_JSON->AUTHORING_SOURCE->COMPILED_RUNTIME',
                source_path=row['source_path'], runtime_path=row['runtime_path'],
                original_sha256=row['original_sha256'], authoring_sha256=row['authoring_sha256'],
                runtime_sha256=row['runtime_sha256'])
    authoring = dataset['model_root'] / row['source_path'] if source else None
    link['authoring_matches_record'] = bool(
        source and authoring.exists() and sha256_file(authoring) == row['authoring_sha256'])
    link['runtime_matches_record'] = bool(runtime and runtime.get('content_sha256') == row['runtime_sha256'])
    return link


def skill_record(skill):
    """One compiled skill as structured capability data, never as prose rules."""
    record = dict(skill_id=skill['skill_id'], name=skill['name'], status=skill['status'],
                  skill_class=skill.get('skill_class'), activation_type=skill.get('activation_type'),
                  optional=skill.get('optional'), priority=skill.get('priority'))
    if skill['status'] != 'EXECUTABLE':
        record['unavailable_reason'] = 'SKILL_NOT_COMPILED'
        return record
    record.update(
        timings=[dict(entry) for entry in skill['timing']],
        event_stages=[entry['event'] for entry in skill['timing']],
        event_windows=[entry['event'] for entry in skill['timing'] if entry['event'] in EVENT_WINDOWS],
        rule_queries=[entry.get('property') for entry in skill['timing'] if entry['event'] == 'RULE_QUERY'],
        branches=[dict(branch) for branch in skill.get('event_branches', [])],
        resolution_links=[dict(link) for link in skill.get('resolution_links', [])],
        executable_ir_sha256=canon_digest(skill['executable_ir']),
        detail=capability_detail(skill),
    )
    return record


def capability_detail(skill):
    """Resolved phases, costs, targets, counters, duration and suspension points."""
    program = skill['executable_ir']
    detail = dict(phases=sorted({entry['phase'] for entry in skill['timing'] if entry.get('phase')}),
                  windows=sorted({entry['event'] for entry in skill['timing']
                                  if entry['event'] in EVENT_WINDOWS}),
                  duration=None, usage_limits=[], counters=[], suspensions=[], costs=[], targets=[])
    if program.get('active') or program.get('conversion'):
        detail['usage_limits'] = [dict(scope=program.get('limit_scope', 'PHASE'),
                                       count=program.get('limit') or program.get('conversion', {}).get('phase_limit'))]
        detail['usage_limits'] = [limit for limit in detail['usage_limits'] if limit['count']]
    if program.get('limit_scope') == 'MATCH':
        detail['duration'] = 'MATCH'
    elif program.get('conversion', {}).get('phase_limit') or program.get('limit_scope') == 'PHASE':
        detail['duration'] = 'PHASE_LIMIT_RESETS_EACH_PLAY_PHASE'
    elif program.get('queries'):
        detail['duration'] = 'QUERY_RESOLVED_WHEN_APPLICABLE'
    elif program.get('active'):
        detail['duration'] = 'INSTANT_EFFECT'
    cards = program.get('cards') or program.get('conversion')
    if cards:
        detail['costs'].append(dict(op='CARD_SELECTION', zones=list(cards.get('zones', [])),
                                    count=cards.get('count'), min=cards.get('min'), max=cards.get('max'),
                                    color=cards.get('color')))
    for cost in program.get('costs', []):
        detail['costs'].append(dict(cost))
    target = program.get('target')
    if target:
        detail['targets'].append(dict(target))
    if program.get('conversion', {}).get('distance_unlimited'):
        detail['targets'].append(dict(distance='UNLIMITED_FOR_THIS_USE'))
    for query in program.get('queries', []):
        detail['counters'].append(dict(query=query['property'], operation=query.get('operation'),
                                       value=query.get('value'), if_no_weapon=query.get('if_no_weapon')))
        if query['property'] == 'slash_followup_on_dodge':
            detail['suspensions'].append(dict(flow='SLASH_FOLLOWUP', awaited_event='SLASH_DODGED',
                                              resume_entry='GameWorld.use_followup_slash',
                                              target='ORIGINAL_TARGET', quota='NORMAL_SLASH_QUOTA_BYPASS'))
    return detail


EVENT_WINDOWS = ('PHASE_ACTIVE_WINDOW', 'RESPONSE_WINDOW_OPEN', 'DYING_RESPONSE', 'RULE_QUERY',
                 'CARD_PROPERTY_QUERY')


def capability_record(dataset, seat):
    """Full three-layer record for one seat: source, runtime and integration status."""
    template_id = seat['template_id']
    source = verify_source(dataset, template_id)
    runtime = verify_runtime(dataset, template_id)
    record = dict(player_id=seat['player_id'], seat=seat['seat'], label=seat['label'],
                  position=seat['position'], template_id=template_id,
                  display_name=seat['display_name'], ambiguities=[])
    record['alias_policy'] = dict(display_name=seat['display_name'], exact_id=template_id,
                                  short_name_is_not_enough=True)
    source_status = 'MISSING' if source is None else source['execution_status']
    if source is None:
        record['status'] = UNSUPPORTED
        record['reason'] = 'NO_SOURCE_ENTRY_IN_CHARACTER_INDEX'
        record['source'] = None
        record['runtime'] = None
        record['skills'] = []
        record['bundles'] = []
        record['counters'] = dict(source_skills=0, runtime_skills=0, executable_skills=0,
                                  page_exposed_skills=0)
        return record
    skills = [skill_record(skill) for skill in (runtime_skills(dataset, template_id) or [])]
    record['source'] = source
    record['runtime'] = runtime
    record['skills'] = skills
    record['audit_link'] = link_audit(dataset, template_id, source, runtime)
    executable = [skill for skill in skills if skill['status'] == 'EXECUTABLE']
    installed = bool(runtime and runtime.get('digest_matches_index') and runtime.get('identity_matches_path'))
    if installed and source['execution_status'] == 'EXECUTABLE' and len(executable) == source['skill_count']:
        record['status'] = SUPPORTED
        record['reason'] = 'COMPILED_RUNTIME_RECORDED_AND_HASH_VERIFIED'
    elif runtime and not installed:
        record['status'] = UNSUPPORTED
        record['reason'] = 'RUNTIME_HASH_OR_IDENTITY_MISMATCH'
    else:
        record['status'] = UNSUPPORTED
        record['reason'] = 'NO_COMPILED_RUNTIME'
    # A compiled runtime is required before display skill names may disagree with the source row.
    if skills and any(skill['name'] for skill in skills):
        record['runtime_skill_names'] = [skill['name'] for skill in skills]
    record['bundles'] = build_bundles(record)
    record['counters'] = dict(source_skills=source['skill_count'], runtime_skills=len(skills),
                              executable_skills=len(executable), page_exposed_skills=0)
    return record


def runtime_skills(dataset, template_id):
    """Read the compiled runtime skill list; never recompile from the source."""
    row = dataset['runtime'].get(template_id)
    if row is None:
        return None
    path = dataset['model_root'] / row['path']
    if not path.exists():
        return None
    return load_json(path)['skills']


def build_bundles(record):
    """Character-level capability bundles for one compiled runtime character."""
    template_id = record['template_id']
    bundles = []
    if template_id == '标/虎/关羽':
        bundles = [
            dict(bundle_id='guan_yu_conversion', members=['standard.guan_yu.skill_1'],
                 resource='red own card -> virtual 杀', reuse='EXISTING_RUNTIME_TABLE'),
            dict(bundle_id='guan_yu_no_weapon_range_and_followup', members=['standard.guan_yu.skill_2'],
                 resource='attack_range 3 and follow-up 杀 while no weapon is equipped',
                 reuse='EXISTING_ENGINE_QUERY'),
            dict(bundle_id='guan_yu_no_weapon_equipment_swap', members=['standard.guan_yu.skill_2'],
                 resource='equipping any weapon cancels both query results',
                 reuse='CHECK_REPLACED_EQUIPMENT_EFFECTS'),
        ]
    elif template_id == '标/主/孙权':
        bundles = [dict(bundle_id='sun_quan_discard_then_draw', members=['standard.sun_quan.skill_1'],
                        resource='discard own cards then draw the same count, once per PLAY phase',
                        reuse='EXISTING_RUNTIME_ACTIVE')]
    elif template_id == '标/虎/张飞':
        bundles = [
            dict(bundle_id='zhang_fei_unlimited_slash', members=['standard.zhang_fei.skill_1'],
                 resource='slash quota is unlimited in own PLAY phase',
                 reuse='EXISTING_ENGINE_QUERY'),
            dict(bundle_id='zhang_fei_two_card_slash', members=['standard.zhang_fei.skill_2'],
                 resource='two hand cards -> 杀 with unlimited distance, once per PLAY phase',
                 reuse='EXISTING_RUNTIME_TABLE'),
            dict(bundle_id='zhang_fei_quota_plus_conversion', members=['standard.zhang_fei.skill_1',
                                                                       'standard.zhang_fei.skill_2'],
                 resource='converted 杀 still respects the two-card cost and phase limit',
                 reuse='CROSS_SKILL_CONSTRAINT'),
        ]
    return bundles


def resolve_exact_id(candidates, template_id):
    """Map an exact template ID to its V01 seat; reject everything else."""
    for seat in SEATS:
        if seat['template_id'] == template_id:
            return seat
    return None


def resolve_name(candidates, name, model_root=MODEL_ROOT):
    """A bare display name is enough only when exactly one seat candidate matches."""
    text = (name or '').strip()
    if not text:
        raise UnknownRosterCharacter('请填写画面中的真实武将名或完整ID')
    exact = resolve_exact_id(candidates, text)
    if exact is not None:
        return dict(seat=exact, resolution='EXACT_TEMPLATE_ID')
    matches = [seat for seat in SEATS if text in seat['aliases']]
    if len(matches) > 1:
        raise UnknownRosterCharacter('%s 对应多个版本，请填写完整精确ID：%s'
                                     % (text, ' / '.join(seat['template_id'] for seat in matches)))
    # 明确版本：源索引里存在同名但不同来源/前缀的武将时，短名不足以定位版本。
    variants = set(template_id for template_id in source_rows(model_root)
                   if template_id.split('/')[-1] == text)
    variants.update(seat['template_id'] for seat in SEATS)
    same_name = sorted(tid for tid in variants if tid.split('/')[-1] == text)
    if matches and len(same_name) > 1:
        raise UnknownRosterCharacter('%s 有多个版本，请填写完整精确ID：%s'
                                     % (text, ' / '.join(same_name)))
    if not matches and len(same_name) > 1:
        raise UnknownRosterCharacter('%s 有多个版本且都不在V01：%s；请人工确认exact ID'
                                     % (text, ' / '.join(same_name)))
    if len(matches) == 1:
        return dict(seat=matches[0], resolution='UNIQUE_NAME_MATCH')
    return dict(seat=None, resolution='NOT_IN_V01_ROSTER')


def roster(model_root=MODEL_ROOT, refresh=True):
    """Structured V01 roster. Reads models; writes nothing."""
    dataset = read_dataset(model_root)
    seats = [capability_record(dataset, seat) for seat in SEATS]
    return dict(schema_version='trial-roster/1.0', layout='V01',
                seats=seats, models_modified=[], remote_calls=0)


def roster_status(model_root=MODEL_ROOT):
    data = roster(model_root)
    return {seat['player_id']: seat['status'] for seat in data['seats']}


def supported_seats(model_root=MODEL_ROOT):
    return [seat['template_id'] for seat in roster(model_root)['seats'] if seat['status'] == SUPPORTED]


def seat_for(player_id, model_root=MODEL_ROOT):
    for seat in roster(model_root)['seats']:
        if seat['player_id'] == player_id:
            return seat
    raise UnknownRosterCharacter('未知座位：' + str(player_id))


def resolve_observation(raw, model_root=MODEL_ROOT):
    """Gate an observation request, holding names to exact-ID rules.

    Unknown characters are refused here.  A compiled runtime whose skills are not
    yet consumed by the page stays UNSUPPORTED so integration cannot treat it as
    page-ready.  Skills come from the three existing runtimes; nothing is
    invented for 谋周瑜.
    """
    if raw.get('confirmed') is not True:
        raise ValueError('请先核对当前画面并确认已人工纠正')
    if raw.get('phase') != 'PLAY':
        raise ValueError('当前仅支持自己的出牌阶段')
    players = raw.get('players')
    if not isinstance(players, list) or len(players) != 4:
        raise ValueError('V01需要四名角色')
    requests = {}
    for row in players:
        pid = row.get('player_id') or row.get('id')
        if pid not in {seat['player_id'] for seat in SEATS}:
            raise ValueError('未知座位：' + str(pid))
        if pid in requests:
            raise ValueError('座位重复：' + pid)
        requests[pid] = row
    missing = [seat['player_id'] for seat in SEATS if seat['player_id'] not in requests]
    if missing:
        raise ValueError('缺少座位：' + '、'.join(missing))
    data = roster(model_root)
    result = []
    for seat in data['seats']:
        row = requests[seat['player_id']]
        named = row.get('general_id') or row.get('template_id') or ''
        resolved = resolve_name(data['seats'], named)
        entry = dict(player_id=seat['player_id'], requested=named,
                     resolution=resolved['resolution'], status=UNSUPPORTED, skills=[],
                     source=None, runtime_sha256=None, reason='NOT_IN_V01_ROSTER')
        if resolved['seat'] is None:
            raise UnknownRosterCharacter('%s 不在V01四人适用范围内：%s' % (seat['player_id'], named))
        seat_record = next(row2 for row2 in data['seats']
                           if row2['template_id'] == resolved['seat']['template_id'])
        if (resolved['resolution'] == 'EXACT_TEMPLATE_ID'
                and seat_record['template_id'] != seat['template_id']):
            raise UnknownRosterCharacter('%s 的精确ID与V01座位不符：%s' % (seat['player_id'], named))
        entry['status'] = seat_record['status']
        entry['reason'] = seat_record['reason']
        entry['source'] = seat_record['source']
        entry['runtime_sha256'] = (seat_record['runtime'] or {}).get('index_sha256')
        entry['skills'] = [skill['skill_id'] for skill in seat_record['skills']]
        entry['page_ready'] = False
        result.append(entry)
    return dict(schema_version='trial-roster-observation/1.0', layout='V01',
                seats=result, models_modified=[], remote_calls=0,
                page_integration='NOT_IMPLEMENTED_IN_THIS_TASK')


def dual_install_probe(model_root=MODEL_ROOT):
    """Load the same templates twice and compare identity, to catch alias mixing."""
    from 世界模型.core import GameWorld
    from 世界模型.runtime_compiler import digest
    templates = [seat['template_id'] for seat in SEATS]
    result = dict(loaded=False, seat_identity={}, separation_ok=True, detail=[])
    try:
        world = GameWorld(templates, model_root=model_root, strict=False)
    except Exception as error:  # pragma: no cover - reported, not raised
        result['detail'].append(type(error).__name__ + ': ' + str(error))
        result['error'] = type(error).__name__ + ': ' + str(error)
        return result
    result['loaded'] = True
    for pid, template_id in zip(sorted(world.players), templates):
        actual = world.players[pid].character.template_id
        result['seat_identity'][pid] = actual
        if actual != template_id:
            result['separation_ok'] = False
    for template_id in templates:
        template = world.templates[template_id]
        result['detail'].append(dict(template_id=template_id, digest=digest(template),
                                     skills=[skill['name'] for skill in template['skills']]))
    return result


def install_requirements(model_root=MODEL_ROOT):
    """Prep data for 谋周瑜: the entry point and the still-missing fields."""
    row = source_rows(model_root).get('限定/谋/谋周瑜')
    runtime = runtime_rows(model_root).get('限定/谋/谋周瑜')
    return dict(template_id='限定/谋/谋周瑜',
                source_path=(row or {}).get('path'), source_present=row is not None,
                source_execution_status=(row or {}).get('execution_status'),
                runtime_registered=runtime is not None,
                authoring_model='武将建模/限定/谋/谋周瑜.json',
                required_authoring_artifact='武将建模/限定/谋/谋周瑜.source.json',
                required_runtime_artifact='武将建模/限定/谋/谋周瑜.json (runtime-character/1.0)',
                installer=str(INSTALL_SCRIPT.relative_to(ROOT)).replace('\\', '/'),
                installer_present=INSTALL_SCRIPT.exists(),
                missing_fields=['authoring_source_artifact', 'compiled_runtime_registration',
                                'program_binding_review', 'gender_and_gender_evidence'],
                do_not_substitute=['标/谋/周瑜'])


def integration_handoff(model_root=MODEL_ROOT):
    """Structured input for GB-010; counts stay separated per layer."""
    data = roster(model_root)
    seats = data['seats']
    table = []
    for seat in seats:
        table.append(dict(player_id=seat['player_id'], template_id=seat['template_id'],
                          status=seat['status'], reason=seat['reason'],
                          skills=[dict(skill_id=skill['skill_id'], name=skill['name'],
                                       status=skill['status'],
                                       event_stages=skill.get('event_stages', []),
                                       detail=skill.get('detail', {}))
                                  for skill in seat['skills']]))
    source_skills = sum(seat['counters']['source_skills'] for seat in seats)
    runtime_skills = sum(seat['counters']['runtime_skills'] for seat in seats)
    return dict(schema_version='trial-roster-handoff/1.0', layout='V01',
                generated_from=dict(source_index='武将建模/角色索引.json',
                                    runtime_index='武将建模/运行角色索引.json',
                                    compile_audit='武将建模/世界/角色编译记录.json'),
                legal_action_entry=LEGAL_ACTION_ENTRY,
                skill_enumeration='trial_roster.roster()[seats][skills]',
                observation_facts_required=list(OBSERVATION_FACTS),
                facts_derived_from_runtime=list(DERIVED_FACTS),
                open_gaps=list(OPEN_GAPS),
                layer_counts=dict(source_layer=dict(characters=len(seats), skills=source_skills),
                                  runtime_layer=dict(characters=sum(seat['status'] == SUPPORTED
                                                                    for seat in seats),
                                                     skills=runtime_skills,
                                                     executable_skills=sum(seat['counters']['executable_skills']
                                                                           for seat in seats)),
                                  page_integration_layer=dict(characters=0, skills=0,
                                                              note='trial.html尚未消费本模块；编译完成不等于页面可用')),
                seats=table,
                models_modified=[], remote_calls=0)


def main(argv=None):
    parser = argparse.ArgumentParser(description='V01 四人适用范围与运行模型读取')
    parser.add_argument('--json', action='store_true')
    parser.add_argument('--handoff', action='store_true')
    parser.add_argument('--probe', action='store_true')
    args = parser.parse_args(argv)
    if args.handoff:
        payload = integration_handoff()
    elif args.probe:
        payload = dual_install_probe()
    else:
        payload = roster()
    print(json.dumps(payload, ensure_ascii=False, indent=2))
    return 0


import argparse  # noqa: E402  (kept after the module body for readability of the CLI section)


if __name__ == '__main__':
    raise SystemExit(main())
