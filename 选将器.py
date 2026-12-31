# -*- coding: utf-8 -*-
"""选将器 v1.0：粘贴 2–10 个武将名，输出框内最优两将。

用法：
    python 选将器.py
    python 选将器.py 极貂蝉 志徐氏 ... 10个
    python 选将器.py --json "极貂蝉 志徐氏 ..."
    python 选将器.py --file 框.txt
    python 选将器.py --check
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from 决策核心 import VERSION, health_check, recommend
from 决策核心.__main__ import _print_draft


def _one(text, top=5, as_json=False):
    result = recommend(text, top=top)
    result['alternatives'] = result['alternatives'][:max(0, top - 1)]
    if as_json:
        print(json.dumps(result, ensure_ascii=False, indent=1, default=str))
    else:
        _print_draft(result)
    return result


def _file(path, top=5, as_json=False):
    boxes = []
    for line in Path(path).read_text(encoding='utf-8-sig').splitlines():
        line = line.strip()
        if line and not line.startswith('#'):
            boxes.append(line)
    if not boxes:
        print('文件里没有可用的框（每行一组，空行/# 注释跳过）')
        return 1
    for index, line in enumerate(boxes, 1):
        if as_json:
            result = recommend(line, top=top)
            print(json.dumps({'line': index, 'input': line, 'best': result['best'],
                              'alternatives': result['alternatives'][:max(0, top - 1)],
                              'missing': result['missing'], 'duplicates': result['duplicates']},
                             ensure_ascii=False, default=str))
        else:
            print(f'\n===== 第 {index} 框 =====')
            _one(line, top=top)
    return 0


def main(argv=None):
    parser = argparse.ArgumentParser(description=f'选将器 v{VERSION}（框内相对评估）')
    parser.add_argument('names', nargs='*', help='武将名，空格/逗号/顿号分隔')
    parser.add_argument('--json', action='store_true', help='输出 JSON')
    parser.add_argument('--top', type=int, default=5, help='显示前 N 对（默认 5）')
    parser.add_argument('--file', help='批量文件：每行一组 10 框')
    parser.add_argument('--check', action='store_true', help='自检数据/已知用例/性能')
    parser.add_argument('--version', action='version', version=f'选将器 {VERSION}')
    args = parser.parse_args(argv)

    if args.check:
        result = health_check()
        print(json.dumps(result, ensure_ascii=False, indent=1))
        return 0 if result.get('ok') else 1
    if args.file:
        return _file(args.file, top=max(1, args.top), as_json=args.json)
    if args.names:
        try:
            _one(' '.join(args.names), top=max(1, args.top), as_json=args.json)
            return 0
        except Exception as error:
            print(f'选将失败：{error}', file=sys.stderr)
            return 2

    print(f'== 选将器 v{VERSION} ==')
    print('粘贴 2–10 个武将名（空格/逗号/顿号/换行都行），空行退出。')
    print('例：极貂蝉 志徐氏 极孙尚香 志孙权 谋诸葛亮 神吕布 极刘备 华佗 界黄盖 界张角')
    while True:
        try:
            line = input('\n> ').strip()
        except (EOFError, KeyboardInterrupt):
            print()
            break
        if not line:
            break
        if line.lower() in ('q', 'quit', 'exit'):
            break
        try:
            _one(line, top=max(1, args.top), as_json=args.json)
        except Exception as error:
            print(f'选将失败：{error}', file=sys.stderr)
    return 0


if __name__ == '__main__':
    sys.exit(main())
