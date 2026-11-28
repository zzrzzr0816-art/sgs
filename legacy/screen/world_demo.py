"""Run the actual console against a local, non-clicking GameWorld demo."""
from datetime import datetime, timezone
from pathlib import Path
import time
import tkinter as tk
from tkinter import ttk

import cv2
import numpy as np
from PIL import Image, ImageDraw, ImageFont

from 决策引擎.offline_play_cases import base, give
from sgs_core.common.console_match import MatchTimeline
from sgs_core.common.greedy_bridge import build_action_plan, build_game_view
from sgs_core.app.live_app import LiveConsole
from sgs_core.common.trial_roster import source_rows
from sgs_core.common.world_adapter import LiveRuleWorld


SEAT_MAP={'P1':'P3','P2':'P4','P3':'P1','P4':'P2'}
ROLES={'P1':'TOP','P2':'LEFT','P3':'SELF','P4':'RIGHT'}


class DemoConsole(LiveConsole):
    def _toolbar(self):
        bar=tk.Frame(self.root,bg='#161d27')
        bar.pack(fill='x')
        tk.Label(bar,text='完整 GameWorld 本地演示',bg='#161d27',fg='#e6edf3',
                 font=('Microsoft YaHei UI',13,'bold')).pack(side='left',padx=14,pady=10)
        tk.Label(bar,text='本地构建的对局 · 仅执行规则引擎',bg='#161d27',fg='#9db1ca',
                 font=('Microsoft YaHei UI',9)).pack(side='left',padx=14)

    def refresh_windows(self):
        pass


class WorldDemo:
    def __init__(self,root):
        self.root=root
        self.console=DemoConsole(root,hand_only=True)
        root.title('三国杀 · 完整 GameWorld 本地演示')
        root.geometry(f'{root.winfo_screenwidth()-60}x{root.winfo_screenheight()-110}+25+20')
        self.root.protocol('WM_DELETE_WINDOW',self.console.close)
        self.timeline=MatchTimeline()
        bar=tk.Frame(self.console.dashboard_columns[0],bg='#161d27')
        bar.pack(side='bottom',fill='x',padx=8,pady=6)
        ttk.Button(bar,text='重放演示',command=self.reset).pack(side='left')
        self.step_button=ttk.Button(bar,text='执行世界动作',command=self.step)
        self.step_button.pack(side='right')
        self.names={key:row['name'] for key,row in source_rows().items()}
        self.console.status_left.configure(text='本地完整世界演示 · 微信窗口不参与')
        self.completed=False
        self.reset()

    def reset(self):
        self.world=base()
        give(self.world,'青龙偃月刀')
        self.link=LiveRuleWorld()
        self.link.bind(self.world,SEAT_MAP)
        self.timeline.reset()
        self.completed=False
        self.render()

    def _frame(self):
        observed=self.world.observe('P1')
        models=observed['players']
        board={}
        players={}
        for sid,wid in SEAT_MAP.items():
            model=models[wid]
            record={field:model[field] for field in ('hp','max_hp','armor','alive','hand_count','marks','equipment')}
            record.update(general_id=model['template_id'],general_name=self.names[model['template_id']],
                          judge_zone=model['judge'],
                          relationship=('SELF' if wid=='P1' else 'ALLY' if model['team']==models['P1']['team'] else 'ENEMY'))
            board[ROLES[sid]]=record
            players[sid]=record
        hand=[dict(card,status='RECOGNIZED',left=16+index*95,top=658,center=[27+index*95,723])
              for index,card in enumerate(models['P1']['hand'])]
        state={'players':players,'round':1,'current_turn_player':'P3','current_phase':'PLAY',
               'current_window':'PHASE_ACTIVE_WINDOW'}
        return {'stage':'PLAY','stage_zh':'本地世界演示','number':observed['revision'],
                'observed_at':datetime.now(timezone.utc).isoformat(),'source_sha256':self.world.digest(),
                'hand':hand,'hand_complete':True,'board':board,'own_seat':1,'turn_context':state,
                'state_sync':{'observable_state':state},'controls':[],
                'match_timeline':self.timeline.output}

    def _image(self,frame):
        image=Image.new('RGB',(431,788),'#151d2a')
        painter=ImageDraw.Draw(image)
        font_path=Path('C:/Windows/Fonts/msyh.ttc')
        font=ImageFont.truetype(str(font_path),19)
        small=ImageFont.truetype(str(font_path),15)
        title=ImageFont.truetype(str(font_path),27)
        painter.text((24,27),'完整世界演示',font=title,fill='#f0f5fc')
        painter.text((24,76),'本地模拟对局 · 无微信输入',font=small,fill='#9db1ca')
        for index,role in enumerate(('SELF','RIGHT','TOP','LEFT')):
            row=frame['board'][role]
            y=137+index*97
            painter.rounded_rectangle((22,y,409,y+75),radius=6,fill='#223146')
            painter.text((36,y+8),f"{index+1}号位 · {row['general_name']}",font=font,fill='#e6eefc')
            painter.text((36,y+43),f"体力 {row['hp']}/{row['max_hp']}   手牌 {row['hand_count']}",
                         font=small,fill='#9db1ca')
        text='已结算：武器从手牌移入装备区' if self.completed else '待执行：装备青龙偃月刀'
        painter.text((25,570),text,font=font,fill='#40d5ed')
        return cv2.cvtColor(np.asarray(image),cv2.COLOR_RGB2BGR)

    def render(self):
        frame=self._frame()
        decision=self.link.decide(frame)
        if self.completed:
            decision={'status':'WORLD_RESOLVED','reason':'本地世界已结算，右侧显示已装备的武器'}
        elif decision['status']=='WORLD_ACTION':
            decision=dict(decision,reason='点「执行世界动作」后，正式引擎将完成结算')
        frame['world_model']=decision
        frame['algorithm']='GameWorld.legal_actions → RealtimeSearch → GameWorld.step'
        frame['plan']={'kind':'WAIT','reason_zh':decision['reason']}
        view=build_game_view(frame)
        snapshot={'sequence':frame['number'],'monotonic_ns':time.monotonic_ns(),
                  'method':'本地 GameWorld','image':self._image(frame),'frame':frame,
                  'game_view':view,'action_plan':build_action_plan(frame,frame['plan']),
                  'hwnd':None,'auto':False,'clicks':0,'analysis':{}}
        self.console._draw(snapshot)
        self.console._seat_display.clear()
        self.console._update_status(snapshot)
        self.step_button.configure(state='disabled' if self.completed else 'normal')

    def step(self):
        frame=self._frame()
        decision=self.link.decide(frame)
        if decision['status']!='WORLD_ACTION':
            return
        self.world.step(decision['canonical_action'])
        equipment=self.world.observe('P1')['players']['P1']['equipment']
        if not equipment:
            return
        self.completed=True
        self.timeline.observe(frame,time.monotonic(),[
            dict(equipment[0],status='MATERIAL_LEFT_HAND_AFTER_CLIENT_INPUT')])
        self.render()


def main():
    root=tk.Tk()
    WorldDemo(root)
    root.mainloop()


if __name__=='__main__':
    main()
