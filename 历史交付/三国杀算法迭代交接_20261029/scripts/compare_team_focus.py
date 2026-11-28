"""Paired, same-seed team-policy comparison; saves every completed match."""
import argparse
import json
from pathlib import Path
import sys
ROOT=Path(__file__).resolve().parents[1]
sys.path[:0]=[str(ROOT),str(ROOT/'experiments/winrate')]
from selfplay import build,play_match,DEFAULT_LINEUP

def main():
    p=argparse.ArgumentParser();p.add_argument('--pairs',type=int,default=1);p.add_argument('--seed',type=int,default=17)
    p.add_argument('--output',default='experiments/winrate/team_focus_v1_comparison.json');args=p.parse_args()
    output=ROOT/args.output;output.parent.mkdir(parents=True,exist_ok=True)
    report=dict(policy='team_focus_v1',baseline='play_policy',evidence='PAIRED_LOCAL_SIMULATION_NOT_REAL_GAME_WIN_RATE',matches=[])
    for seed in range(args.seed,args.seed+args.pairs):
        for team in (0,1):
            names=['team_focus_v1','play_policy'] if team==0 else ['play_policy','team_focus_v1']
            row=play_match(tuple(build(n) for n in names),lineup=DEFAULT_LINEUP,seed=seed)
            row['experimental_team']=team;row['experimental_won']=row['status']=='COMPLETED' and row['winner_team']==team
            report['matches'].append(row)
            done=[m for m in report['matches'] if m['status']=='COMPLETED']
            report['summary']=dict(completed=len(done),aborted=len(report['matches'])-len(done),experimental_wins=sum(m['experimental_won'] for m in done),baseline_wins=sum(not m['experimental_won'] for m in done))
            output.write_text(json.dumps(report,ensure_ascii=False,indent=2),encoding='utf-8')
            print(json.dumps(dict(seed=seed,experimental_team=team,**report['summary']),ensure_ascii=False),flush=True)
if __name__=='__main__':main()
