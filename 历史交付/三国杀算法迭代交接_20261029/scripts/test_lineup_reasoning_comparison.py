"""Six-call thinking comparison; external deadline observation, no game execution."""
from pathlib import Path
import sys
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from scripts.test_lineup_knowledge_latency import mixed_cases
from scripts.test_ji_background_pilot import ROOT, AIConfig, RuleLibrary, ModelPolicy, ChatProvider, transport
from dataclasses import replace
from copy import deepcopy
from threading import Event, Thread
import json, time, hashlib, statistics


def run():
    out = ROOT / 'logs/lineup_reasoning_comparison_20261006'
    out.mkdir(exist_ok=True)
    if (out / 'report.json').exists():
        raise RuntimeError('report_exists_no_repeat_spending')
    base = AIConfig.from_env(max_calls=1)
    library = RuleLibrary(ROOT / 'generals')
    report = {'model': base.model, 'max_calls': 6, 'rows': [],
              'scope': 'Two fixed four-general windows, one sample per mode per window. Window knowledge enabled in all modes. No retries or game execution. Late answers only observed.',
              'thinking_generation_cap': 8192, 'request_timeout_seconds': 55,
              'deadline_seconds': 7, 'cost_scope': 'Reported tokens only; no billing estimate.'}

    def save():
        (out / 'report.json').write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding='utf-8')

    save()
    for index, case in enumerate(mixed_cases()):
        for mode in (('none', 'low', 'high') if index == 0 else ('high', 'none', 'low')):
            captured, provider_done, worker_done = {}, Event(), Event()
            cfg = replace(base, lean_decisions=True, compact_decisions=True,
                          knowledge_augmented=True, knowledge_scope='window',
                          realtime_actions=False, review_counterattacks=False,
                          hand_utilization_trial=False, max_output_tokens=350,
                          reasoning_effort='high' if mode == 'high' else 'low',
                          reasoning_max_tokens=8192, reasoning_timeout_seconds=55,
                          timeout_seconds=55)
            original_transport = transport(cfg, captured, provider_done)

            def observe(payload):
                encoded = json.dumps(payload['messages'], ensure_ascii=False, sort_keys=True).encode('utf-8')
                captured['messages_sha256'] = hashlib.sha256(encoded).hexdigest()
                return original_transport(payload)

            policy = ModelPolicy(ChatProvider(cfg, observe), library, planning=False, reasoning=mode != 'none')
            row = {'case_id': case['case_id'], 'mode': mode}
            started = time.monotonic()

            def choose():
                try:
                    action, metadata = policy.choose(deepcopy(case['snapshot']), 'P1', deepcopy(case['legal_candidates']), [])
                    row.update(source=metadata['source'], candidate_id=action['candidate_id'], decision=metadata)
                except Exception as error:
                    row.update(source='error', error=str(error))
                finally:
                    row['elapsed_ms'] = round((time.monotonic() - started) * 1000)
                    worker_done.set()

            Thread(target=choose, daemon=True).start()
            row['completed_at_7s_checkpoint'] = worker_done.wait(7)
            if not worker_done.is_set():
                print(json.dumps({'case_id': case['case_id'], 'mode': mode, 'status': 'pending_after_7s'}), flush=True)
                if not worker_done.wait(60):
                    raise RuntimeError('pending_request_stop_no_overlap')
            row['provider_observation'] = deepcopy(captured)
            row['valid_7s'] = row['source'] == 'llm' and row['elapsed_ms'] <= 7000
            row['eventual_valid'] = row['source'] == 'llm'
            row['recommended'] = row['eventual_valid'] and row.get('candidate_id') in case['recommended']
            row['severe'] = row['eventual_valid'] and row.get('candidate_id') in case['severe']
            if policy.audit:
                row['model_packet'] = policy.audit[-1].get('visible_request')
            report['rows'].append(row)
            save()
            print(json.dumps({k: row[k] for k in ('case_id', 'mode', 'source', 'elapsed_ms', 'valid_7s', 'recommended', 'severe')}), flush=True)
    report['summary'] = {}
    for mode in ('none', 'low', 'high'):
        rows = [r for r in report['rows'] if r['mode'] == mode]
        usages = [r['provider_observation'].get('usage') for r in rows]
        report['summary'][mode] = {
            'samples': len(rows), 'valid_7s': sum(r['valid_7s'] for r in rows),
            'eventual_valid': sum(r['eventual_valid'] for r in rows),
            'recommended': sum(r['recommended'] for r in rows), 'severe': sum(r['severe'] for r in rows),
            'median_ms': statistics.median(r['elapsed_ms'] for r in rows),
            'elapsed_ms': [r['elapsed_ms'] for r in rows],
            'prompt_tokens': sum((u or {}).get('prompt_tokens', 0) for u in usages),
            'completion_tokens': sum((u or {}).get('completion_tokens', 0) for u in usages),
            'reasoning_tokens': sum(((u or {}).get('completion_tokens_details') or {}).get('reasoning_tokens', 0) for u in usages),
            'usage_unknown': sum(u is None for u in usages)}
    report['identical_messages_per_case'] = all(len({r['provider_observation']['messages_sha256'] for r in report['rows'] if r['case_id'] == c}) == 1 for c in {r['case_id'] for r in report['rows']})
    save()
    print(json.dumps(report['summary']), flush=True)


if __name__ == '__main__':
    run()
