"""命令行入口：python -m 武将SDK <命令>。"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def _out(text: str = '') -> None:
    try:
        sys.stdout.reconfigure(encoding='utf-8')
    except Exception:
        pass
    print(text)


def cmd_validate(args) -> int:
    from .validate import validate_all, validate_general, op_registries, write_report

    model_root = Path(args.model_root or ROOT / '武将建模')
    if args.all:
        report = validate_all(model_root, args.levels)
        if args.out:
            write_report(report, args.out)
        _out(json.dumps({'summary': report['summary'],
                         'executable_characters': report['executable_characters'],
                         'executable_skills': report['executable_skills'],
                         'uncompiled_characters': report['uncompiled_characters'],
                         'op_registry': report['op_registry']},
                        ensure_ascii=False, indent=2))
        blocked = [row for row in report['characters'] if row['status'] == 'BLOCKED']
        if blocked:
            _out('BLOCKED: ' + ', '.join(row['template_id'] for row in blocked))
        invalid = [row for row in report['characters'] if row['status'] == 'INVALID']
        if invalid:
            _out('INVALID: ' + ', '.join(row['template_id'] for row in invalid))
        return 1 if invalid else 0
    if not args.tid:
        _out('需要 --tid 或 --all')
        return 2
    registries = op_registries()
    result = validate_general(model_root, args.tid, registries, args.levels)
    _out(json.dumps(result, ensure_ascii=False, indent=2))
    return 0 if result['status'] in ('COMPLETE', 'PARTIAL') else 1


def cmd_ops(args) -> int:
    from .validate import op_registries

    registries = op_registries()
    if args.list:
        _out(json.dumps({key: value for key, value in registries.items() if isinstance(value, list)},
                        ensure_ascii=False, indent=2))
    else:
        _out(json.dumps({key: len(value) for key, value in registries.items() if isinstance(value, list)},
                        ensure_ascii=False, indent=2))
    return 0


def cmd_inspect(args) -> int:
    from .models import load_definition

    model_root = Path(args.model_root or ROOT / '武将建模')
    definition = load_definition(model_root, args.tid)
    payload = {
        'template_id': definition.template_id,
        'general_id': definition.general_id,
        'execution_status': definition.execution_status,
        'base_state': {'initial_hp': definition.initial_hp, 'max_hp': definition.max_hp,
                       'initial_armor': definition.initial_armor,
                       'gender': definition.gender, 'faction': definition.faction},
        'problems': definition.problems(),
        'skills': [{'skill_id': s.skill_id, 'name': s.name, 'status': s.status,
                    'activation_type': s.activation_type, 'timing': s.timing}
                   for s in definition.skills],
    }
    _out(json.dumps(payload, ensure_ascii=False, indent=2))
    return 0


def cmd_context(args) -> int:
    from 世界模型 import GameWorld
    from .context import MatchSkillContext

    world = GameWorld([args.tid] * 4, seed=args.seed, strict=True, card_rules=True)
    world.command('start_match')
    context = MatchSkillContext(world)
    payload = {player: context.active_skills(player) for player in world.players}
    _out(json.dumps(payload, ensure_ascii=False, indent=2))
    return 0


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(prog='武将SDK', description='通用武将模型 SDK')
    parser.add_argument('--model-root', default=None)
    sub = parser.add_subparsers(dest='command', required=True)

    validate = sub.add_parser('validate', help='A–E 验收')
    validate.add_argument('--all', action='store_true')
    validate.add_argument('--tid', default=None)
    validate.add_argument('--levels', default='ABCD')
    validate.add_argument('--out', default=None)
    validate.set_defaults(func=cmd_validate)

    ops = sub.add_parser('ops', help='打印算子清单')
    ops.add_argument('--list', action='store_true')
    ops.set_defaults(func=cmd_ops)

    inspect = sub.add_parser('inspect', help='查看武将 SDK 表示')
    inspect.add_argument('--tid', required=True)
    inspect.set_defaults(func=cmd_inspect)

    context = sub.add_parser('context', help='打印对局技能上下文')
    context.add_argument('--tid', required=True)
    context.add_argument('--seed', type=int, default=7)
    context.set_defaults(func=cmd_context)

    args = parser.parse_args(argv)
    return args.func(args)


if __name__ == '__main__':
    raise SystemExit(main())
