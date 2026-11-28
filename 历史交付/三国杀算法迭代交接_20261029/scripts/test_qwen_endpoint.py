"""Bounded endpoint discovery. Keys stay in process memory and are never logged."""
from pathlib import Path
import json, os, re, sys
import requests

ROOT = Path(__file__).resolve().parents[1]
ENDPOINT = 'https://maas.qianwenaiapi.com/compatible-mode/v1'


def load_key():
    key = os.environ.get('QWEN_TEST_API_KEY')
    if key:
        return key
    # Only this chat's explicit user messages; do not inspect unrelated chats.
    directory = Path('C:/Users/Administrator/.codex/sessions/2026/10/06')
    paths = list(directory.glob('*01a1100f-b2ad-73e0-b16c-a6b7bd98422a.jsonl'))
    if len(paths) != 1:
        raise RuntimeError('set_QWEN_TEST_API_KEY')
    for line in reversed(paths[0].read_text(encoding='utf-8').splitlines()):
        obj = json.loads(line)
        p = obj.get('payload', {})
        if obj.get('type') != 'response_item' or p.get('type') != 'message' or p.get('role') != 'user':
            continue
        text = '\n'.join(c.get('text', '') for c in p.get('content', []) if isinstance(c, dict))
        if ENDPOINT not in text:
            continue
        match = re.search(r'\bsk-ws-[A-Za-z0-9._-]+', text)
        if match:
            return match.group(0)
    raise RuntimeError('set_QWEN_TEST_API_KEY')


def run():
    out = ROOT / 'logs/qwen_endpoint_20261006'
    out.mkdir(exist_ok=True)
    if (out / 'discovery.json').exists():
        raise RuntimeError('discovery_exists_no_repeat')
    result = {'base_url': ENDPOINT, 'scope': 'One models discovery request, TLS verification enabled, redirects disabled, no retries.'}
    try:
        response = requests.get(ENDPOINT + '/models', headers={'Authorization': 'Bearer ' + load_key()}, timeout=(8, 15), allow_redirects=False)
        result['http_status'] = response.status_code
        if response.status_code == 200:
            body = response.json()
            result['models'] = [row['id'] for row in body.get('data', []) if isinstance(row, dict) and isinstance(row.get('id'), str)]
        else:
            result['error'] = 'models_discovery_rejected'
    except Exception as error:
        result['error_type'] = type(error).__name__
    (out / 'discovery.json').write_text(json.dumps(result, ensure_ascii=False, indent=2), encoding='utf-8')
    print(json.dumps(result, ensure_ascii=True))


if __name__ == '__main__':
    run()
