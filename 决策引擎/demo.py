"""Generate a fresh, explicitly synthetic four-general observation."""
import argparse
from datetime import datetime, timezone
import json
from pathlib import Path

def build_demo():
    assignments={'P1':'sun_quan','P2':'zhang_fei','P3':'huang_gai','P4':'huang_zhong'}
    players={pid:{'alive':True,'hp':3,'max_hp':4,'equipment':[],'judgment':[],
                  'general_id':'standard.'+general,'skill_state':'user_text_enabled',
                  'skill_revision':'user_text_20261005','hand_count':2}
             for pid,general in assignments.items()}
    players['P1']['hand_count']=3
    return {'contract_version':'sgs-bridge/0.1','message_type':'observation','request_id':'synthetic-skill-demo',
        'match_id':'synthetic-not-real-replay','session_id':'A','observer_player_id':'P1','observation_revision':1,
        'observed_at':datetime.now(timezone.utc).isoformat(),
        'payload':{'input_mode':'matchinfo','snapshot_kind':'full','matchinfo':{
            'fixture_only':True,'players':players,
            'my_hand':[{'uid':'C1','name':'杀','suit':'club','rank':8},
                       {'uid':'C2','name':'酒','suit':'spade','rank':3},
                       {'uid':'C3','name':'闪','suit':'heart','rank':2}],
            'seat_order':['P1','P2','P3','P4'],'teams':[['P1','P4'],['P2','P3']],
            'current_player':'P1','current_phase':'play','phase_id':'play-1','slash_used':1,'alcohol_used':0,
            'skill_counters':{'zhiheng':0,'shemao':0},'response_window':{'active':False}}}}

def main():
    parser=argparse.ArgumentParser();parser.add_argument('--output');args=parser.parse_args()
    text=json.dumps(build_demo(),ensure_ascii=False,indent=2)+'\n'
    if args.output:Path(args.output).write_text(text,encoding='utf-8')
    else:
        import sys
        if hasattr(sys.stdout,'reconfigure'):sys.stdout.reconfigure(encoding='utf-8')
        print(text,end='')

if __name__=='__main__':main()
