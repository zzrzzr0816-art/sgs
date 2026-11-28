"""Local pure-algorithm decision CLI. Never loads model-provider configuration."""
import argparse
import json
from pathlib import Path
import sys

from .offline_guard import no_network
from .maximum_gain_search import MaximumGainSearch, SearchIncomplete


def replay_request(request):
    from world_model import GameWorld
    if request.get('schema_version') != 'world-search-request/1.0':
        raise ValueError('expected_world_search_request_1_0')
    world = GameWorld(request['templates'], seed=request.get('seed', 17))
    for command in request.get('commands', []):
        world.command(command['operation'], **command['arguments'])
    return world, request['actor']


def main(argv=None):
    parser = argparse.ArgumentParser(description='纯算法最大收益搜索；默认公开信息采样，不调用模型')
    source = parser.add_mutually_exclusive_group()
    source.add_argument('--input', help='world-search-request/1.0 JSON；省略时从 stdin 读取')
    source.add_argument('--case', help='离线固定局面ID')
    parser.add_argument('--fixture-complete-state', action='store_true', help='仅用于离线诊断：使用测试局面完整状态')
    parser.add_argument('--extra-actions', type=int, default=None, help='额外主动动作深度；默认搜索到出牌结束并结算弃牌')
    parser.add_argument('--samples', type=int, default=3)
    parser.add_argument('--max-nodes', type=int, default=20000)
    parser.add_argument('--max-seconds', type=float)
    parser.add_argument('--output', help='另存完整决策报告JSON')
    args = parser.parse_args(argv)
    if args.fixture_complete_state and not args.case:
        parser.error('--fixture-complete-state 仅允许内置离线固定局面')
    with no_network() as network:
        if args.case:
            from .offline_play_cases import cases
            case = next((c for c in cases() if c['case_id'] == args.case), None)
            if case is None:
                parser.error('unknown_case')
            world, actor = case['world'], case['actor']
        else:
            payload = Path(args.input).read_text(encoding='utf-8-sig') if args.input else sys.stdin.read()
            world, actor = replay_request(json.loads(payload))
        search = MaximumGainSearch(extra_actions=args.extra_actions, samples=args.samples, max_nodes=args.max_nodes,
                                   max_seconds=args.max_seconds,
                                   information_mode='FIXTURE_COMPLETE_STATE' if args.fixture_complete_state else 'PUBLIC_SAMPLES')
        try:
            action, report = search.choose(world, actor)
            result = {'status': 'ACTION', 'action': action, 'search': report}
        except SearchIncomplete as exc:
            result = {'status': 'SEARCH_INCOMPLETE', 'action': None, 'search': exc.report}
        result['network'] = network
    encoded = json.dumps(result, ensure_ascii=False, indent=2)
    if args.output:
        Path(args.output).write_text(encoded, encoding='utf8')
    print(encoded)
    return 0 if result['status'] == 'ACTION' else 2


if __name__ == '__main__':
    raise SystemExit(main())
