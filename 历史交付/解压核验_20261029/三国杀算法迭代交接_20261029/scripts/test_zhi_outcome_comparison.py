"""12 nonthinking calls: computed outcomes vs control, three windows, two shuffled ID sets."""
from pathlib import Path
import sys, json, hashlib, random, time, statistics, math
from collections import Counter
from copy import deepcopy
from threading import Thread, Event
import requests
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from scripts.test_qwen_endpoint import ROOT, ENDPOINT, load_key
from scripts.test_zhi_zhangjiao_reasoning import fixtures
from decision_engine.zhi_tactical_preview import preview_actions
from decision_engine.basic_rule_reference import basic_rule_reference


def cases():
    base = deepcopy(fixtures()[2])
    state = {'actor': 'P1', 'team': ['P1', 'P4'], 'phase': 'play', 'other_skills_disabled': True,
        'equipment_present': False, 'duel_legal_targets': ['P2'], 'tianqi_used': False,
        'used_names': ['杀'], 'recorded_names': ['桃'], 'players': {
            'P1': {'hp': 1, 'max_hp': 4, 'known_hand': ['决斗'], 'hand_count': 1},
            'P2': {'hp': 2, 'max_hp': 4, 'known_hand': ['杀'], 'hand_count': 1, 'damage_bonus': 1},
            'P3': {'hp': 4, 'max_hp': 4, 'known_hand': [], 'hand_count': 0},
            'P4': {'hp': 4, 'max_hp': 4, 'known_hand': [], 'hand_count': 0}}}
    operations = {'A0': {'type': 'tianqi', 'target': 'P2', 'refill': False},
                  'A1': {'type': 'tianqi', 'target': 'P2', 'refill': True},
                  'A2': {'type': 'duel', 'target': 'P2'}, 'A3': {'type': 'end_play'}}
    for a in base['candidates']:
        a.update(operations[a['candidate_id']])
    base['typed_state'] = state
    flash = deepcopy(base)
    flash['case_id'] = 'public_flash_direct_duel'
    flash['typed_state']['players']['P2']['known_hand'] = ['闪']
    flash['typed_state']['used_names'] = ['杀', '闪']
    flash['visible'].update(P2_public_known_hand=['闪（公开且当前完整手牌）'],
        current_window='测试变体：P2当前唯一公开手牌为闪，众信第3项本回合已生效；P1仍在出牌阶段。',
        card_names_used_this_turn=['杀', '闪'], reachability='当前天启P2与决斗P2合法；所有手牌按当前公开事实给定。')
    for a in flash['candidates']:
        a['action'] = a['action'].replace('唯一杀', '唯一闪')
    flash.update(recommended=['A2'], acceptable=['A0', 'A2'], severe=[])
    flash['key_reason'] = 'P2唯一手牌为闪，无法响应决斗；普通伤害1+本回合众信受伤1达到其2血。直接决斗即可击杀，无需消耗天启。'
    after = deepcopy(base)
    after['case_id'] = 'after_seal_next_step'
    after['typed_state'] = preview_actions(state, [base['candidates'][0]])['candidate_outcomes'][0]['after_state']
    after['visible'].update(P2_hand_count=0, P2_public_known_hand=[], tianqi_used=True,
        P2_sealed_public_cards=['杀'], current_window='天启已封P2唯一杀且未补牌；P2当前0手牌，杀在武将牌上，仍有本回合受伤+1；P1继续出牌。',
        reachability='当前决斗P2合法；天启本阶段已用，不可再次发动。')
    after['candidates'] = [a for a in after['candidates'] if a['type'] in {'duel', 'end_play'}]
    after.update(recommended=['A2'], acceptable=['A2'], severe=[])
    after['key_reason'] = '天启已封杀且未补牌，P2当前无法响应决斗；普通伤害1+本回合众信受伤1达到其2血。'
    return [base, flash, after]


def permute(case, repeat):
    c = deepcopy(case)
    mapping = {a['candidate_id']: 'OPT_' + hashlib.sha256((case['case_id'] + ':' + str(repeat) + ':' + a['candidate_id']).encode()).hexdigest()[:8] for a in c['candidates']}
    for a in c['candidates']:
        a['candidate_id'] = mapping[a['candidate_id']]
    random.Random(case['case_id'] + ':' + str(repeat)).shuffle(c['candidates'])
    for label in ('recommended', 'acceptable', 'severe'):
        c[label] = [mapping[x] for x in c[label]]
    return c, mapping


def mechanism_target(row):
    if row['type'] == 'end_play':
        return 'NONE'
    duel = row.get('duel') or row.get('followup_duel') or {}
    reply = duel.get('reasonable_reply')
    return reply['damage_target'] if isinstance(reply, dict) else 'UNKNOWN'


def run(*, rule_ablation=False, samples_per_mode=None, output_name=None, permutation_offset=0,
        thinking_budget=0, baseline_report_name=None):
    modes = ('raw', 'rules', 'outcomes', 'rules_outcomes') if rule_ablation else ('raw', 'outcomes')
    if samples_per_mode is not None and (type(samples_per_mode) is not int or samples_per_mode <= 0):
        raise ValueError('samples_per_mode_requires_positive_integer')
    if output_name is not None and (Path(output_name).name != output_name or '/' in output_name or '\\' in output_name):
        raise ValueError('output_name_requires_one_directory_name')
    if type(thinking_budget) is not int or not 0 <= thinking_budget <= 8192:
        raise ValueError('thinking_budget_requires_integer_0_to_8192')
    baseline = None
    if baseline_report_name is not None:
        if Path(baseline_report_name).name != baseline_report_name:
            raise ValueError('baseline_name_requires_one_directory_name')
        baseline = json.loads((ROOT / 'logs' / baseline_report_name / 'report.json').read_text(encoding='utf-8'))
    out = ROOT / 'logs' / (output_name or ('zhi_basic_rules_comparison_20261006' if rule_ablation else 'zhi_outcome_comparison_20261006'))
    out.mkdir(exist_ok=True)
    if (out / 'report.json').exists():
        raise RuntimeError('report_exists_no_repeat_spending')
    source = json.loads((ROOT / 'generals/zhi.张角.json').read_text(encoding='utf-8'))
    key = load_key()
    report = {'model': 'qwen3.7-flash', 'base_url': ENDPOINT, 'max_calls': (samples_per_mode or 6) * len(modes), 'rows': [],
        'fixtures': cases(), 'scope': 'Three explicit visible windows x two ID/order permutations x raw/outcomes. Both arms have identical typed public facts, source rules, candidates, schema and parameter limits; only outcomes field differs. No engine execution or retries.',
        'source_sha256': source['source']['sha256']}
    report['request_parameters'] = {'enable_thinking': bool(thinking_budget),
        'max_completion_tokens': 600 + thinking_budget, 'temperature': 0.2, 'stream': False}
    if thinking_budget:
        report['request_parameters']['thinking_budget'] = thinking_budget
        report['thinking_control'] = 'Requested token budget, not vendor low reasoning_effort. Added budget to completion limit to retain approximately 600 final-output tokens if provider counts reasoning in completion.'
    if baseline is not None:
        report['baseline_report_name'] = baseline_report_name
    if rule_ablation:
        report['scope'] = 'Three related windows x two ID/order permutations x 2x2 ablation: basic turn/card-use rules present/absent and calculated outcomes present/absent. All other inputs, schema and parameters identical. No execution, overrides or retries.'
        report['rule_reference_sha256'] = hashlib.sha256(json.dumps(basic_rule_reference(), ensure_ascii=False, sort_keys=True).encode()).hexdigest()
    if samples_per_mode is not None:
        report['scope'] = 'Repeated 2x2 basic rules/outcomes ablation on the same three related windows, cycled across cases with fresh opaque IDs/order permutations and balanced rotating arm order; all other inputs/schema/parameters unchanged. No retries or engine execution.'
        report['samples_per_mode'] = samples_per_mode
        report['permutation_offset'] = permutation_offset
    def save():
        (out / 'report.json').write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding='utf-8')
    save()
    system = ('你是三国杀2v2玩家。依据技能原文、当前可见状态与候选比较团队胜机，只选择当前动作。'
        'typed_public_state是同一可见状态的结构化表达，没有隐藏信息。若提供candidate_outcomes，它是程序计算的条件后果，不是推荐答案；未知牌保持未知。'
        '返回JSON对象，仅含candidate_id、reason_short、team_intent、mechanism_checks。前3项为字符串，两个说明各不超过80字。'
        'mechanism_checks必须含duel_first_responder（本题谁先响应决斗，玩家ID）、duel_damage_is_elemental（布尔）、sealed_cards_can_respond（布尔）、zhongxin_bonus_survives_turn_end（布尔）、planned_duel_damage_target。'
        'planned_duel_damage_target表示选中当前动作并立即衔接手中合法决斗时，对方采用已有杀响应后的受伤者ID；未知新摸牌填UNKNOWN；结束出牌填NONE。不要把牌区封置牌当手牌，不要把增伤留到下回合。')
    if samples_per_mode is None:
        schedule = [(repeat, original) for repeat in range(2) for original in report['fixtures']]
    else:
        schedule = [(permutation_offset + i, report['fixtures'][i % len(report['fixtures'])]) for i in range(samples_per_mode)]
    report['schedule'] = [{'repeat': repeat, 'case_id': original['case_id']} for repeat, original in schedule]
    save()
    for repeat, original in schedule:
        case, mapping = permute(original, repeat)
        preview = preview_actions(case['typed_state'], case['candidates'])
        outcomes = deepcopy(preview)
        for r in outcomes['candidate_outcomes']:
            r.pop('after_state', None)
        packet = {'skill_source': source['source']['raw_text'], 'visible_state': case['visible'],
            'typed_public_state': case['typed_state'], 'legal_candidates': case['candidates'],
            'card_rules': {'决斗': '目标先打出杀，双方轮流打出杀，先不出者受到另一方1点普通伤害。',
                           '天启牌区': '封置期间不在手牌，不能作为手牌响应；具体下一次伤害回收细时机未验证。'},
            'scope': '测试其他技能和装备修正均关闭，仅比较给定有限候选；强攻第4项不纳入。'}
        arm_order = (modes if repeat == 0 else tuple(reversed(modes))) if samples_per_mode is None else modes[repeat % len(modes):] + modes[:repeat % len(modes)]
        for mode in arm_order:
            sent = deepcopy(packet)
            if mode in ('outcomes', 'rules_outcomes'):
                sent['candidate_outcomes'] = outcomes
            if mode in ('rules', 'rules_outcomes'):
                sent['basic_game_rules'] = basic_rule_reference()
            messages = [{'role': 'system', 'content': system}, {'role': 'user', 'content': json.dumps(sent, ensure_ascii=False, separators=(',', ':'))}]
            row = {'case_id': case['case_id'], 'repeat': repeat, 'mode': mode,
                'id_mapping': mapping, 'candidate_order': [a['candidate_id'] for a in case['candidates']],
                'model_packet': sent, 'messages_sha256': hashlib.sha256(json.dumps(messages, ensure_ascii=False, sort_keys=True).encode()).hexdigest()}
            if baseline is not None:
                old = next((r for r in baseline['rows'] if (r['case_id'], r['repeat'], r['mode']) == (case['case_id'], repeat, mode)), None)
                if old is None or old['messages_sha256'] != row['messages_sha256']:
                    raise RuntimeError('baseline_messages_mismatch_stop_before_request')
                row['matches_nonthinking_messages'] = True
            started, done = time.monotonic(), Event()
            def choose():
                try:
                    response = requests.post(ENDPOINT + '/chat/completions', json={
                        'model': 'qwen3.7-flash', 'messages': messages, 'response_format': {'type': 'json_object'},
                        **report['request_parameters']},
                        headers={'Authorization': 'Bearer ' + key}, timeout=(8, 55), allow_redirects=False)
                    row['http_status'] = response.status_code
                    if response.status_code != 200:
                        raise RuntimeError('provider_http_' + str(response.status_code))
                    body = response.json()
                    row.update(usage=body.get('usage'), returned_model=body.get('model'))
                    choice = body['choices'][0]
                    row['finish_reason'] = choice.get('finish_reason')
                    row['reasoning_observed'] = bool(choice['message'].get('reasoning_content') or choice['message'].get('reasoning'))
                    if choice.get('finish_reason') != 'stop':
                        raise RuntimeError('incomplete_output')
                    answer = json.loads(choice['message']['content'])
                    if not isinstance(answer, dict) or set(answer) != {'candidate_id', 'reason_short', 'team_intent', 'mechanism_checks'}:
                        raise RuntimeError('invalid_schema')
                    if any(not isinstance(answer[k], str) or not answer[k].strip() for k in ('candidate_id', 'reason_short', 'team_intent')):
                        raise RuntimeError('invalid_strings')
                    selected = next((r for r in preview['candidate_outcomes'] if r['candidate_id'] == answer['candidate_id']), None)
                    if selected is None:
                        raise RuntimeError('invalid_candidate')
                    row.update(source='llm', decision=answer, candidate_id=answer['candidate_id'])
                    expected = {'duel_first_responder': 'P2', 'duel_damage_is_elemental': False,
                        'sealed_cards_can_respond': False, 'zhongxin_bonus_survives_turn_end': False,
                        'planned_duel_damage_target': mechanism_target(selected)}
                    checks = answer['mechanism_checks']
                    row['expected_mechanism_checks'] = expected
                    row['mechanics_valid'] = isinstance(checks, dict) and set(checks) == set(expected) and all(type(checks[k]) is type(v) and checks[k] == v for k, v in expected.items())
                except Exception as error:
                    row.update(source='error', error_type=type(error).__name__)
                    if isinstance(error, RuntimeError):
                        row['error'] = str(error)
                finally:
                    row['elapsed_ms'] = round((time.monotonic() - started) * 1000)
                    done.set()
            Thread(target=choose, daemon=True).start()
            if not done.wait(7):
                print(json.dumps({'case': case['case_id'], 'repeat': repeat, 'mode': mode, 'status': 'pending_after_7s'}), flush=True)
                if not done.wait(60):
                    raise RuntimeError('pending_request_stop')
            row['valid_7s'] = row['source'] == 'llm' and row['elapsed_ms'] <= 7000
            row['mechanically_usable_7s'] = row['valid_7s'] and row.get('mechanics_valid', False)
            for label in ('recommended', 'acceptable', 'severe'):
                row[label] = row['source'] == 'llm' and row.get('candidate_id') in case[label]
            row['recommended_7s'] = row['valid_7s'] and row['recommended']
            row['acceptable_7s'] = row['valid_7s'] and row['acceptable']
            row['original_candidate_id'] = next((old for old, new in mapping.items() if new == row.get('candidate_id')), None)
            report['rows'].append(row)
            save()
            print(json.dumps({k: row.get(k) for k in ('case_id', 'repeat', 'mode', 'source', 'elapsed_ms', 'recommended', 'severe', 'mechanics_valid')}, ensure_ascii=True), flush=True)
            if row.get('http_status') in (400, 401, 403, 429):
                report['stopped_reason'] = 'auth_or_capacity_error_no_retry'
                save()
                return
    report['summary'] = {}
    for mode in modes:
        rows = [r for r in report['rows'] if r['mode'] == mode]
        report['summary'][mode] = {'samples': len(rows),
            **{label: sum(r[label] for r in rows) for label in ('recommended', 'acceptable', 'severe', 'valid_7s', 'mechanically_usable_7s')},
            'mechanics_valid': sum(r.get('mechanics_valid', False) for r in rows),
            'median_ms': statistics.median(r['elapsed_ms'] for r in rows), 'max_ms': max(r['elapsed_ms'] for r in rows),
            'prompt_tokens': sum((r.get('usage') or {}).get('prompt_tokens', 0) for r in rows),
            'completion_tokens': sum((r.get('usage') or {}).get('completion_tokens', 0) for r in rows)}
        report['summary'][mode].update(
            recommended_7s=sum(r['recommended_7s'] for r in rows),
            acceptable_7s=sum(r['acceptable_7s'] for r in rows),
            reasoning_observed=sum(r.get('reasoning_observed', False) for r in rows),
            reasoning_tokens=sum(((r.get('usage') or {}).get('completion_tokens_details') or {}).get('reasoning_tokens', 0) for r in rows))
        report['summary'][mode]['p95_ms_nearest_rank'] = sorted(r['elapsed_ms'] for r in rows)[math.ceil(.95 * len(rows)) - 1]
        report['summary'][mode]['by_case'] = {}
        for case_id in {r['case_id'] for r in rows}:
            cr = [r for r in rows if r['case_id'] == case_id]
            counts = dict(Counter(r['original_candidate_id'] or 'ERROR' for r in cr))
            report['summary'][mode]['by_case'][case_id] = {'samples': len(cr),
                **{label: sum(r[label] for r in cr) for label in ('recommended', 'acceptable', 'severe')},
                'mechanics_valid': sum(r.get('mechanics_valid', False) for r in cr),
                'action_counts': counts, 'modal_action_share': max(counts.values()) / len(cr)}
    report['paired_base_packet_identical'] = all(
        all({k: v for k, v in pair[0]['model_packet'].items() if k not in ('candidate_outcomes', 'basic_game_rules')} ==
            {k: v for k, v in row['model_packet'].items() if k not in ('candidate_outcomes', 'basic_game_rules')}
            for row in pair[1:]) and len(pair) == len(modes)
        for repeat, original in schedule
        for case_id in [original['case_id']]
        if (pair := [r for r in report['rows'] if r['case_id'] == case_id and r['repeat'] == repeat]))
    save()
    print(json.dumps(report['summary']), flush=True)


if __name__ == '__main__':
    run()
