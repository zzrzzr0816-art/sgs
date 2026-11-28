"""Six Qwen probes using identical prior Zhi messages, no retries or game execution."""
from pathlib import Path
import sys
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from scripts.test_qwen_endpoint import ROOT, ENDPOINT, load_key
from scripts.test_zhi_zhangjiao_reasoning import fixtures
from threading import Event, Thread
import hashlib, json, time, statistics
import requests


def run(model='qwen3.8-flash', output='qwen_zhi_pilot_20261006', modes=('none', 'budget1024'), case_ids=None, thinking_budget=1024):
    if not modes or len(set(modes)) != len(modes) or any(mode not in {'none', 'budget' + str(thinking_budget)} for mode in modes):
        raise ValueError('invalid_modes')
    if not 1 <= thinking_budget <= 8192:
        raise ValueError('invalid_thinking_budget')
    if Path(output).name != output:
        raise ValueError('output_must_be_directory_name')
    out = ROOT / 'logs' / output
    out.mkdir(exist_ok=True)
    if (out / 'report.json').exists():
        raise RuntimeError('report_exists_no_repeat_spending')
    discovery = json.loads((ROOT / 'logs/qwen_endpoint_20261006/discovery.json').read_text(encoding='utf-8'))
    if model not in discovery.get('models', []):
        raise RuntimeError('model_not_advertised')
    source = json.loads((ROOT / 'generals/zhi.张角.json').read_text(encoding='utf-8'))
    prior = json.loads((ROOT / 'logs/zhi_zhangjiao_reasoning_20261006/report.json').read_text(encoding='utf-8'))
    key = load_key()
    cases = [case for case in fixtures() if case_ids is None or case['case_id'] in case_ids]
    if not cases:
        raise ValueError('unknown_case_ids')
    report = {'requested_model': model, 'base_url': ENDPOINT, 'max_calls': len(cases) * len(modes),
        'scope': 'User-supplied compatible endpoint, ownership and billing not verified; self-reported model. Curated fixtures, no skill engine or actual match. Same messages as prior DeepSeek tests; expected labels withheld. No retries.',
        'thinking_control': 'enable_thinking false vs true with thinking_budget=' + str(thinking_budget) + '. Budget is not equivalent to DeepSeek low reasoning_effort.',
        'cost_scope': 'Token usage only, endpoint actual prices not verified.', 'rows': []}
    def save():
        (out / 'report.json').write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding='utf-8')
    save()
    system = ('你是三国杀2v2玩家，按技能原文和可见信息比较团队收益。当前候选由人工提供，只选择其中一个。'
              '可以考虑后续一两步，但只输出当前动作。已用技能及牌名次数必须核查，已结算伤害不得追溯改动。'
              '未知牌堆不得当作确定资源，公开转交后仍持有的敌方牌可以使用该公开信息。'
              '返回JSON，仅含candidate_id、reason_short、team_intent三个字符串字段。后两个各不超过120字，说明关键机制和下一步条件。')
    for index, case in enumerate(cases):
        messages = [{'role': 'system', 'content': system}, {'role': 'user', 'content': json.dumps({
            'skill_source': source['source']['raw_text'], 'visible_state': case['visible'],
            'card_rules': {'决斗': '目标先打出杀，然后双方轮流打出杀；先不出杀者受到另一方1点伤害。',
                           '天启牌区': '按原文这些牌置于武将牌上期间不在手牌中，不能作为手牌响应；具体下一次伤害的回收细时机未验证，本次不推断额外效果。'},
            'legal_candidates': case['candidates']}, ensure_ascii=False, separators=(',', ':'))}]
        digest = hashlib.sha256(json.dumps(messages, ensure_ascii=False, sort_keys=True).encode()).hexdigest()
        if digest != next(r['messages_sha256'] for r in prior['rows'] if r['case_id'] == case['case_id']):
            raise RuntimeError('prior_messages_changed_stop_before_call')
        for mode in (modes if index != 1 else tuple(reversed(modes))):
            thinking = mode != 'none'
            payload = {'model': model, 'messages': messages, 'stream': False,
                       'response_format': {'type': 'json_object'}, 'enable_thinking': thinking,
                       'max_completion_tokens': 8192 if thinking else 350}
            if thinking:
                payload['thinking_budget'] = thinking_budget
            else:
                payload['temperature'] = 0.2
            row = {'case_id': case['case_id'], 'mode': mode, 'requested_model': model, 'messages_sha256': digest,
                   'matches_prior_messages': True, 'requested_parameters': {k: v for k, v in payload.items() if k != 'messages'}}
            started, done = time.monotonic(), Event()
            def choose():
                try:
                    response = requests.post(ENDPOINT + '/chat/completions', json=payload,
                        headers={'Authorization': 'Bearer ' + key}, timeout=(8, 55), allow_redirects=False)
                    row['http_status'] = response.status_code
                    if response.status_code != 200:
                        raise RuntimeError('provider_http_' + str(response.status_code))
                    body = response.json()
                    row['usage'] = body.get('usage')
                    row['returned_model'] = body.get('model')
                    choice = body['choices'][0]
                    row['finish_reason'] = choice.get('finish_reason')
                    row['reasoning_observed'] = bool(choice['message'].get('reasoning_content') or choice['message'].get('reasoning'))
                    if choice.get('finish_reason') != 'stop':
                        raise RuntimeError('model_output_incomplete')
                    content = choice['message'].get('content')
                    row['final_content_type'] = type(content).__name__
                    if not isinstance(content, str):
                        raise RuntimeError('invalid_content_type')
                    answer = json.loads(content)
                    expected = {'candidate_id', 'reason_short', 'team_intent'}
                    row['schema_observation'] = {'json_type': type(answer).__name__,
                        'present_expected_fields': sorted(expected.intersection(answer)) if isinstance(answer, dict) else [],
                        'extra_field_count': len(set(answer) - expected) if isinstance(answer, dict) else None}
                    if not isinstance(answer, dict) or set(answer) != expected or any(not isinstance(v, str) for v in answer.values()):
                        raise RuntimeError('invalid_schema')
                    if answer['candidate_id'] not in {a['candidate_id'] for a in case['candidates']}:
                        raise RuntimeError('invalid_candidate')
                    if any(not answer[k].strip() or len(answer[k]) > 250 for k in ('reason_short', 'team_intent')):
                        raise RuntimeError('invalid_explanation')
                    row.update(source='llm', decision=answer, candidate_id=answer['candidate_id'])
                except Exception as error:
                    row.update(source='error', error_type=type(error).__name__)
                    if isinstance(error, RuntimeError):
                        row['error'] = str(error)
                finally:
                    row['elapsed_ms'] = round((time.monotonic() - started) * 1000)
                    done.set()
            Thread(target=choose, daemon=True).start()
            if not done.wait(7):
                print(json.dumps({'case': case['case_id'], 'mode': mode, 'status': 'pending_after_7s'}), flush=True)
                if not done.wait(60):
                    raise RuntimeError('pending_request_stop')
            row['valid_7s'] = row['source'] == 'llm' and row['elapsed_ms'] <= 7000
            for label in ('recommended', 'acceptable', 'severe'):
                row[label] = row['source'] == 'llm' and row.get('candidate_id') in case[label]
            report['rows'].append(row)
            save()
            print(json.dumps({k: row[k] for k in ('requested_model', 'case_id', 'mode', 'source', 'elapsed_ms', 'recommended', 'severe')}, ensure_ascii=True), flush=True)
            if row.get('http_status') in (401, 403, 429):
                report['stopped_reason'] = 'auth_or_capacity_error_do_not_repeat'
                save()
                return
    report['summary'] = {}
    for mode in modes:
        rows = [r for r in report['rows'] if r['mode'] == mode]
        report['summary'][mode] = {'samples': len(rows), 'valid': sum(r['source'] == 'llm' for r in rows),
            'valid_7s': sum(r['valid_7s'] for r in rows),
            **{label: sum(r[label] for r in rows) for label in ('recommended', 'acceptable', 'severe')},
            'median_ms': statistics.median(r['elapsed_ms'] for r in rows),
            'prompt_tokens': sum((r.get('usage') or {}).get('prompt_tokens', 0) for r in rows),
            'completion_tokens': sum((r.get('usage') or {}).get('completion_tokens', 0) for r in rows),
            'reasoning_tokens': sum(((r.get('usage') or {}).get('completion_tokens_details') or {}).get('reasoning_tokens', 0) for r in rows),
            'usage_unknown': sum(r.get('usage') is None for r in rows)}
    save()
    print(json.dumps(report['summary']), flush=True)


if __name__ == '__main__':
    import argparse
    parser = argparse.ArgumentParser()
    parser.add_argument('--model', default='qwen3.8-flash')
    parser.add_argument('--output', default='qwen_zhi_pilot_20261006')
    args = parser.parse_args()
    run(args.model, args.output)
