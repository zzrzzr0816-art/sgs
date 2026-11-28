"""Baseline matrix: existing decision routes head-to-head over fixed seeds.

Both teams use the same policy ("mirror") for a calibration row, then each
candidate route is paired against a fixed reference to get a readable win rate.
Writes raw JSON per row plus a CSV summary.
"""
import argparse
import csv
import json
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))

from selfplay import DEFAULT_LINEUP, build, play_match  # noqa: E402

REFERENCE = 'play_policy'
CANDIDATES = ('random', 'keep', 'play_policy', 'fast_focus', 'resource')


def run_cell(team_a_name, team_b_name, seeds, lineup, out_dir, decision_ms, notes=''):
    rows = []
    a = build(team_a_name, decision_ms=decision_ms)
    b = build(team_b_name, decision_ms=decision_ms)
    for seed in seeds:
        # Fresh instances: some policies carry counters and state across games.
        a = build(team_a_name, decision_ms=decision_ms)
        b = build(team_b_name, decision_ms=decision_ms)
        row = play_match((a, b), lineup=lineup, seed=seed)
        row.update(team_a=team_a_name, team_b=team_b_name, notes=notes)
        rows.append(row)
        print(json.dumps({'cell': team_a_name + ' vs ' + team_b_name, 'seed': seed,
                          'status': row['status'], 'winner_team': row['winner_team'],
                          'steps': row['steps'], 'elapsed_s': row['elapsed_s'],
                          'errors': row['errors'][:1]}, ensure_ascii=True), flush=True)
    name = '%s_vs_%s.json' % (team_a_name, team_b_name)
    (out_dir / name).write_text(json.dumps(rows, ensure_ascii=False, indent=2), encoding='utf8')
    return rows


def summarize(rows):
    played = [r for r in rows if r['status'] == 'COMPLETED']
    a_wins = sum(1 for r in played if r['winner_team'] == 0)
    b_wins = sum(1 for r in played if r['winner_team'] == 1)
    return {'games': len(rows), 'completed': len(played), 'a_wins': a_wins, 'b_wins': b_wins,
            'aborted': len(rows) - len(played),
            'a_rate': round(a_wins / len(played), 4) if played else None,
            'median_steps': sorted(r['steps'] for r in rows)[len(rows) // 2] if rows else None,
            'median_elapsed_s': round(sorted(r['elapsed_s'] for r in rows)[len(rows) // 2], 2) if rows else None}


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--seeds', type=int, default=8)
    parser.add_argument('--seed-start', type=int, default=17)
    parser.add_argument('--lineup', nargs=4, default=list(DEFAULT_LINEUP))
    parser.add_argument('--decision-ms', type=int, default=1000)
    parser.add_argument('--out', default='raw')
    parser.add_argument('--only', nargs='*', default=None)
    args = parser.parse_args()
    out_dir = HERE / args.out
    out_dir.mkdir(parents=True, exist_ok=True)
    seeds = [args.seed_start + i for i in range(args.seeds)]
    candidates = args.only or list(CANDIDATES)

    summary = []
    # Reference plays both seats so a route's seat-0 result is comparable.
    for name in candidates:
        rows = run_cell(name, REFERENCE, seeds, args.lineup, out_dir, args.decision_ms,
                        notes='team A = %s (seats P1/P4), team B = %s' % (name, REFERENCE))
        s = summarize(rows)
        s.update(team_a=name, team_b=REFERENCE, matchup=name + ' vs ' + REFERENCE)
        summary.append(s)
    # Mirror rows: same policy both sides, to measure seat/lineup bias.
    for name in candidates:
        rows = run_cell(name, name, seeds, args.lineup, out_dir, args.decision_ms, notes='mirror')
        s = summarize(rows)
        s.update(team_a=name, team_b=name, matchup=name + ' mirror')
        summary.append(s)

    path = out_dir / 'summary.csv'
    with path.open('w', newline='', encoding='utf8') as handle:
        writer = csv.DictWriter(handle, fieldnames=list(summary[0]))
        writer.writeheader()
        writer.writerows(summary)
    (out_dir / 'summary.json').write_text(json.dumps(summary, ensure_ascii=False, indent=2), encoding='utf8')
    for row in summary:
        print(json.dumps(row, ensure_ascii=True), flush=True)


if __name__ == '__main__':
    main()
