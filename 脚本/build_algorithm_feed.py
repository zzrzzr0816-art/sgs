"""生成 <会话目录>/算法输入.jsonl。

用法：
    python -X utf8 脚本/build_algorithm_feed.py 对局记录/实机识屏_20261128_145022
    python -X utf8 脚本/build_algorithm_feed.py            # 默认三局
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from 屏幕桥接.algorithm_feed import (  # noqa: E402
    DEFAULT_FEED_NAME, build_session_feed,
)

DEFAULT_SESSIONS = (
    '对局记录/实机识屏_20261128_145022',
    '对局记录/实机识屏_20261128_142223',
    '对局记录/实机识屏_20261128_005549',
)


def main(argv=None):
    parser = argparse.ArgumentParser(description='会话录屏 -> 算法输入.jsonl')
    parser.add_argument('sessions', nargs='*', default=list(DEFAULT_SESSIONS),
                        help='会话目录（默认三局实测）')
    parser.add_argument('--output-name', default=DEFAULT_FEED_NAME)
    parser.add_argument('--json', action='store_true', help='只输出 JSON 摘要')
    args = parser.parse_args(argv)
    summaries = []
    for session in args.sessions:
        path = Path(session)
        if not path.is_absolute():
            path = ROOT / path
        if not (path / 'observations.jsonl').exists():
            summaries.append({'session': str(session), 'error': 'missing observations.jsonl'})
            continue
        summary = build_session_feed(path, output=args.output_name)
        summaries.append(summary)
        if not args.json:
            print(f"[ok] {summary['session']}: {summary['records']} 帧 -> {summary['output']}")
    if args.json:
        print(json.dumps(summaries, ensure_ascii=False, indent=1))
    return 0 if all('error' not in item for item in summaries) else 1


if __name__ == '__main__':
    raise SystemExit(main())
