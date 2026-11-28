"""W00 基线快照：只读现有世界模型与基线策略，生成固定局面和基线对局结果。

本脚本不修改 世界模型、牌库、技能模型或模拟器；仅调用
GameWorld.observe / legal_actions / step 与现有 play_policy。
输出：
  文档资料/2v2纯算法规范_20261111/baseline/W00_scenarios.json
  文档资料/2v2纯算法规范_20261111/baseline/W00_inventory.json
"""
import hashlib
import json
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
OUT = ROOT / '文档资料' / '2v2纯算法规范_20261111' / 'baseline'

from 世界模型 import GameWorld
from 决策引擎.play_policy import choose_action

# 座次与队伍：P1/P4 为队伍A，P2/P3 为队伍B（与 simulator/sim_gui.py 一致）。
SCENARIOS = [
    ('S01', '极/武/极关羽', '极/武/极马超', '极/才/极蔡文姬', '极/智/极郭嘉', 17),
    ('S02', '极/武/极赵云', '极/智/极陆逊', '极/智/极鲁肃', '极/武/极孙尚香', 23),
    ('S03', '极/智/极诸葛亮', '极/智/极周瑜', '极/智/极鲁肃', '极/智/极郭嘉', 31),
    ('S04', '极/武/极张飞', '极/武/极典韦', '极/武/极吕布', '极/武/极许褚', 41),
    ('S05', '极/才/极大乔', '极/才/极貂蝉', '极/才/极甄姬', '极/才/极小乔', 53),
    ('S06', '极/权/极曹操', '极/权/极董卓', '极/权/极何太后', '极/权/极袁绍', 61),
    ('S07', '极/武/极孙策', '极/武/极祝融', '极/武/极马超', '极/武/极太史慈', 71),
    ('S08', '极/武/极关羽', '极/武/极赵云', '极/武/极马超', '极/武/极张飞', 83),
    ('S09', '极/智/极周瑜', '极/智/极诸葛亮', '极/智/极郭嘉', '极/智/极陆逊', 97),
    ('S10', '极/才/极蔡文姬', '极/才/极大乔', '极/才/极曹植', '极/才/极甄姬', 103),
]

WATCHED = [
    '世界模型/core.py',
    '世界模型/agent_api.py',
    '世界模型/card_models.py',
    '世界模型/runtime_compiler.py',
    '世界模型/card_needs.py',
    '模拟器/sim_gui.py',
    '模拟器/replay.py',
    '决策引擎/play_policy.py',
    '决策引擎/maximum_gain_search.py',
    '决策引擎/realtime_search.py',
    '决策引擎/joint_search_policy.py',
    '武将建模/运行角色索引.json',
]


def canonical(value):
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(',', ':'))


def sha256_text(text):
    return hashlib.sha256(text.encode('utf-8')).hexdigest()


def file_sha256(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def inventory():
    rows = []
    for rel in WATCHED:
        path = ROOT / rel
        rows.append({
            'path': rel,
            'exists': path.exists(),
            'bytes': path.stat().st_size if path.exists() else None,
            'sha256': file_sha256(path) if path.exists() else None,
        })
    index = json.loads((ROOT / '武将建模' / '运行角色索引.json').read_text(encoding='utf-8'))
    ids = [r['template_id'] for r in index['characters']]
    series = {}
    for tid in ids:
        series[tid.split('/')[0]] = series.get(tid.split('/')[0], 0) + 1
    return {
        'captured_at': time.strftime('%Y-%m-%d %H:%M:%S'),
        'python': sys.version.split()[0],
        'executable_character_count': len(ids),
        'executable_series_counts': series,
        'files': rows,
        'policy': {
            'baseline': '决策引擎.play_policy.choose_action',
            'simulator_default_a': 'fast_focus',
            'simulator_default_b': 'play_policy',
        },
    }


def reach_fixed_position(w):
    """推进到 P1 主动出牌阶段的第一个多动作决策点。"""
    for _ in range(4000):
        if w.match_state['ended']:
            return False
        for pid in w.players:
            actions = w.legal_actions(pid)
            if not actions:
                continue
            obs = w.observe(pid)
            if (pid == 'P1' and obs['phase']['phase'] == 'PLAY'
                    and any(a['type'] == 'END_PLAY_PHASE' for a in actions)):
                return True
            selected = actions[0] if len(actions) == 1 else choose_action(obs, actions)[0]
            w.step(selected)
            break
        else:
            return False
    return False


def capture_position(lineup, seed):
    w = GameWorld(list(lineup), seed=seed)
    if not reach_fixed_position(w):
        raise RuntimeError('无法到达固定决策点')
    obs = w.observe('P1')
    actions = w.legal_actions('P1')
    selected, packet = choose_action(obs, actions)
    return {
        'seed': seed,
        'lineup': list(lineup),
        'teams': {'A': ['P1', 'P4'], 'B': ['P2', 'P3']},
        'turn': w.turn_state['number'],
        'phase': obs['phase']['phase'],
        'actor': 'P1',
        'revision': obs.get('revision'),
        'state_digest': w.digest(),
        'observation_hash': sha256_text(canonical(obs)),
        'observation': obs,
        'legal_action_count': len(actions),
        'legal_actions': actions,
        'baseline_selected': {
            'action_id': selected['action_id'],
            'type': selected['type'],
            'parameters': selected.get('parameters'),
            'policy': packet.get('policy'),
        },
        'position_replay_equal': w.digest() == w.replay().digest(),
    }


def run_match(lineup, seed, max_steps=600, max_seconds=60.0):
    start = time.perf_counter()
    w = GameWorld(list(lineup), seed=seed)
    steps = 0
    stop_reason = 'STEP_LIMIT'
    for _ in range(max_steps):
        if w.match_state['ended']:
            stop_reason = 'TERMINAL'
            break
        if time.perf_counter() - start > max_seconds:
            stop_reason = 'TIME_LIMIT'
            break
        acted = False
        for pid in w.players:
            actions = w.legal_actions(pid)
            if not actions:
                continue
            obs = w.observe(pid)
            selected = actions[0] if len(actions) == 1 else choose_action(obs, actions)[0]
            w.step(selected)
            steps += 1
            acted = True
            break
        if not acted:
            stop_reason = 'NO_LEGAL_ACTION'
            break
    elapsed = time.perf_counter() - start
    winner = w.match_state.get('winner')
    return {
        'seed': seed,
        'lineup': list(lineup),
        'ended': w.match_state['ended'],
        'stop_reason': stop_reason,
        'winner': winner,
        'winner_team': {0: 'A', 1: 'B'}.get(winner),
        'turns': w.turn_state['number'],
        'steps': steps,
        'replay_equal': w.digest() == w.replay().digest(),
        'final_digest': w.digest(),
        'elapsed_seconds': round(elapsed, 3),
    }


def main():
    OUT.mkdir(parents=True, exist_ok=True)
    inv = inventory()
    (OUT / 'W00_inventory.json').write_text(
        json.dumps(inv, ensure_ascii=False, indent=2), encoding='utf-8')

    rows = []
    for sid, p1, p2, p3, p4, seed in SCENARIOS:
        lineup = (p1, p2, p3, p4)
        row = {'scenario_id': sid}
        started = time.perf_counter()
        print('position-start', sid, flush=True)
        try:
            row['position'] = capture_position(lineup, seed)
            row['status'] = 'OK'
        except Exception as exc:
            row['position'] = None
            row['status'] = 'ERROR'
            row['error'] = f'{type(exc).__name__}: {exc}'
        print('position-done', sid, round(time.perf_counter() - started, 2), flush=True)
        try:
            row['match'] = run_match(lineup, seed)
        except Exception as exc:
            row['match'] = None
            row['match_error'] = f'{type(exc).__name__}: {exc}'
        row['elapsed_seconds'] = round(time.perf_counter() - started, 2)
        rows.append(row)
        (OUT / 'W00_scenarios.partial.json').write_text(
            json.dumps({'scenarios': rows}, ensure_ascii=False, indent=2), encoding='utf-8')
        print(sid, row['status'],
              (row.get('match') or {}).get('winner_team'),
              (row.get('match') or {}).get('steps'), row['elapsed_seconds'], flush=True)

    payload = {
        'schema': 'sgs-v2-baseline-scenarios/1.0',
        'instruction': 'W00：固定局面 + 基线策略（play_policy）对局结果，用于后续回归对照。',
        'team_layout': {'A': ['P1', 'P4'], 'B': ['P2', 'P3']},
        'scenario_count': len(rows),
        'inventory_file': 'W00_inventory.json',
        'scenarios': rows,
    }
    (OUT / 'W00_scenarios.json').write_text(
        json.dumps(payload, ensure_ascii=False, indent=2), encoding='utf-8')
    print('saved', OUT)


if __name__ == '__main__':
    main()
