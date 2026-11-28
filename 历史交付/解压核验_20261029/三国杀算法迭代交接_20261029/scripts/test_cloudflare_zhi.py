"""Bounded Clef pilot on existing public Zhi Zhangjiao fixtures; dry-run by default."""
import argparse
from collections import defaultdict
from copy import deepcopy
import hashlib
import json
import math
import os
from pathlib import Path
import statistics
import sys
import time

import requests

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from scripts.test_zhi_outcome_comparison import cases, permute
from decision_engine.zhi_tactical_preview import preview_actions


def build_jobs():
    source = json.loads((ROOT / 'generals/zhi.张角.json').read_text(encoding='utf-8'))
    jobs = []
    for original in cases():
        case, mapping = permute(original, 2)
        preview = deepcopy(preview_actions(case['typed_state'], case['candidates']))
        for outcome in preview['candidate_outcomes']:
            outcome.pop('after_state', None)
        for mode in ('raw', 'outcomes'):
            state = {
                'skill_source': source['source']['raw_text'],
                'visible_state': case['visible'],
                'typed_public_state': case['typed_state'],
                'legal_candidates': case['candidates'],
                'card_rules': {
                    '决斗': '目标先打出杀，双方轮流打出杀，先不出者受到另一方1点普通伤害。',
                    '天启牌区': '封置期间不在手牌，不能作为手牌响应；伤害后回收细时机未验证。'},
                'scope': '其他技能、装备关闭，只比较给定有限候选。未知手牌保持未知。'}
            if mode == 'outcomes':
                state['candidate_outcomes'] = preview
            criteria = {a['candidate_id']: a['action'] for a in case['candidates']}
            for model in ('clef-flash', 'clef'):
                payload = {'model': model, 'state': state, 'questions': {'action': {
                    'type': 'choice',
                    'instructions': '你是三国杀2v2玩家。依据给定技能原文、当前公开局面及合法候选，选择最有利于P1与P4团队胜机的当前动作。若有后果展开，它是条件后果而非推荐答案；需考虑对手合理响应和己方死亡风险。',
                    'criteria': criteria}}}
                jobs.append({'model': model, 'mode': mode, 'case_id': case['case_id'],
                             'payload': payload, 'labels': {k: case[k] for k in ('recommended', 'acceptable', 'severe')},
                             'id_mapping': mapping})
    return jobs


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--execute', action='store_true')
    parser.add_argument('--output', default='logs/cloudflare_zhi_pilot_20261006')
    args = parser.parse_args()
    out = (ROOT / args.output).resolve()
    if not out.is_relative_to(ROOT / 'logs'):
        raise SystemExit('Output must be inside workspace logs.')
    out.mkdir(parents=True, exist_ok=True)
    jobs = build_jobs()
    manifest = [{'case_id': j['case_id'], 'mode': j['mode'], 'model': j['model'],
                 'payload': j['payload'], 'payload_sha256': hashlib.sha256(json.dumps(j['payload'], ensure_ascii=False, sort_keys=True).encode()).hexdigest()} for j in jobs]
    (out / 'requests.json').write_text(json.dumps(manifest, ensure_ascii=False, indent=2), encoding='utf-8')
    if not args.execute:
        print(json.dumps({'dry_run': True, 'max_calls': len(jobs), 'requests': str(out / 'requests.json')}, ensure_ascii=False))
        return
    report_path = out / 'report.json'
    if report_path.exists():
        raise SystemExit('Report already exists; refusing repeat spending.')
    token = os.environ.get('CLOUDFLARE_AUTH_TOKEN', '').strip()
    account = os.environ.get('CLOUDFLARE_ACCOUNT_ID', '').strip()
    if not token or len(account) != 32 or any(c not in '0123456789abcdef' for c in account):
        raise SystemExit('Set CLOUDFLARE_AUTH_TOKEN and CLOUDFLARE_ACCOUNT_ID locally.')
    report = {'max_calls': len(jobs), 'rows': [], 'scope': 'Pilot: three related public fixtures, raw/outcomes, two models, one call per cell; no general skill coverage or statistically stable accuracy estimate.'}
    for job in jobs:
        row = {k: job[k] for k in ('case_id', 'mode', 'model', 'id_mapping')}
        started = time.monotonic()
        try:
            response = requests.post(f'https://api.cloudflare.com/client/v4/accounts/{account}/ai/run/@cf/cloudflare/{job["model"]}',
                headers={'Authorization': 'Bearer ' + token}, json=job['payload'], timeout=(8, 30), allow_redirects=False)
            row['http_status'] = response.status_code
            body = response.json()
            if response.status_code != 200 or body.get('success') is False:
                row['error'] = 'provider_rejected_request'
                row['provider_error_codes'] = [e.get('code') for e in body.get('errors', []) if isinstance(e, dict)]
            else:
                result = body.get('result', body)
                answer = result.get('answers', {}).get('action', {})
                selected = answer.get('choice')
                row.update(answer=answer, usage=result.get('usage'), returned_model=result.get('model'))
                row['valid'] = selected in job['payload']['questions']['action']['criteria']
                for label, values in job['labels'].items():
                    row[label] = row['valid'] and selected in values
                if not row['valid']:
                    row['error'] = 'invalid_candidate_response'
        except Exception as error:
            row['error'] = type(error).__name__
        row['elapsed_ms'] = round((time.monotonic() - started) * 1000)
        row['valid_7s'] = row.get('valid', False) and row['elapsed_ms'] <= 7000
        report['rows'].append(row)
        groups = defaultdict(list)
        for previous in report['rows']:
            groups[previous['model'] + ':' + previous['mode']].append(previous)
        report['summary'] = {key: {'n': len(rows), **{k: sum(bool(r.get(k)) for r in rows) for k in ('valid', 'recommended', 'acceptable', 'severe', 'valid_7s')},
            'p50_ms': statistics.median(r['elapsed_ms'] for r in rows),
            'p95_ms': sorted(r['elapsed_ms'] for r in rows)[math.ceil(.95 * len(rows)) - 1]} for key, rows in groups.items()}
        report_path.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding='utf-8')
        print(json.dumps(row, ensure_ascii=False), flush=True)
        if 'error' in row:
            break  # no retries, stop on errors, permissions or billing failures


if __name__ == '__main__':
    main()
