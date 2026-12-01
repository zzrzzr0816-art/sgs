"""Visual console for the live screen loop.

Left: locked-window preview with recognition overlays.
Right: what was recognized, why the greedy pilot chose an action, and every
guarded click with its next-frame verification.
"""
from __future__ import annotations
from sgs_core.paths import PROJECT_ROOT  # noqa: E402

import json
import os
from datetime import datetime
from pathlib import Path
import time
import tkinter as tk
from tkinter import messagebox, ttk

import cv2
from PIL import Image, ImageTk

from .live_capture import WindowCaptureSession, WindowCaptureError, list_windows
from .live_input import ClickRefused
from .live_runner import LiveRunner
from sgs_core.common.console_match import SeatStatusDisplay

ROOT = PROJECT_ROOT
PROFILE_SIZE = (431, 788)
BG = '#0f141b'
PANEL = '#161d27'
CARD = '#1c2531'
BORDER = '#2a3646'
TEXT = '#e6edf3'
MUTED = '#8b98a9'
GREEN = '#35d07f'
RED = '#ff6b6b'
YELLOW = '#ffc857'
BLUE = '#5aa9ff'
CYAN = '#39d5ff'
SUIT = {'club': '♣', 'diamond': '♦', 'heart': '♥', 'spade': '♠'}
REL = {'SELF': ('自己', BLUE), 'ALLY': ('友', GREEN), 'ENEMY': ('敌', RED),
       'UNKNOWN': ('未知', MUTED)}
ACTION_ZH = {'USE_CARD': '出牌', 'DISCARD': '弃牌', 'RESPOND': '响应',
             'KEEP_HAND': '保留手牌', 'END_PHASE': '结束出牌', 'PASS': '放弃',
             'SELECT_GENERAL': '选将', 'BACK_ROOM': '返回房间', 'WAIT': '等待',
             'PICK_CARD': '选明牌', 'START_GAME': '开始游戏'}
STEP_ZH = {'SELECT_CARD': '选牌', 'SELECT_TARGET': '选目标', 'CONFIRM': '确定',
           'END_PHASE': '结束出牌', 'KEEP_HAND': '保留手牌', 'PASS': '放弃',
           'SELECT_GENERAL_CARD': '选武将', 'CONFIRM_GENERAL': '确认武将',
           'PICK_CARD': '选明牌', 'BACK_ROOM': '返回房间', 'WAIT': '等待',
           'START_GAME': '开始游戏'}
EXPECT_ZH = {'CARD_SELECTED': '牌已选中', 'TARGET_SELECTED': '目标已选中',
             'HAND_OR_STAGE_CHANGED': '手牌/阶段变化', 'STAGE_CHANGED': '阶段变化',
             'TURN_ENDED': '回合结束', 'GENERAL_SELECTED': '武将已选',
             'UNKNOWN': '未知'}


def _steady_hand_overlay(cards, previous):
    # Stabilize only 1–4 px of detector noise. Keep missing detections visible
    # and follow genuine raising/lowering immediately.
    if len(cards)!=len(previous):
        return cards
    aligned=[]
    for card,old in zip(cards,previous):
        dx=abs(card['left']-old['left'])
        dy=abs(card['top']-old['top'])
        if dx<=4 and dy<=4:
            aligned.append(dict(card,left=old['left'],top=old['top']))
        else:
            aligned.append(card)
    return aligned


def _canvas_point_to_client(canvas_x, canvas_y, scale):
    """Canvas event coordinates -> client-frame pixel target.

    Uses the canvas-drawn image origin and the current preview scale, so a
    scrolled/resized preview cannot introduce a constant offset. Rounding keeps
    the manual click on the nearest client pixel.
    """
    if not scale or scale <= 0:
        raise ValueError('预览缩放比例无效')
    return (int(round(canvas_x / scale)), int(round(canvas_y / scale)))


class LiveConsole:
    def __init__(self, root, *, hand_only=False, world_replay=None, timing_only=False,
                 ui_fallback=False, frame_policy='periodic', max_saved_frames=3000,
                 ai_suggestions=None):
        self.root = root
        self.hand_only = hand_only
        self.world_replay = world_replay
        self.timing_only = timing_only
        self.ai_suggestions = ai_suggestions
        self.ui_fallback_requested = bool(ui_fallback)
        self.frame_policy_requested = (frame_policy if frame_policy in
                                       ('periodic', 'all', 'match', 'off') else 'periodic')
        self.max_saved_frames = int(max_saved_frames)
        self.windows = []
        self.locked = None
        self.runner = None
        self.last_sequence = None
        self.photo = None
        self._image_id = None
        self._overlay_items = []
        self._overlay_signature = None
        self._previous_hand_overlay = []
        self.scale = min(0.82, (root.winfo_screenheight() - 230) / PROFILE_SIZE[1],
                         root.winfo_screenwidth() * .25 / PROFILE_SIZE[0])
        self.preview_size = (round(PROFILE_SIZE[0] * self.scale),
                             round(PROFILE_SIZE[1] * self.scale))
        self.manual_mode = tk.BooleanVar(value=False)
        self.auto_mode = tk.BooleanVar(value=False)
        self.ui_fallback_mode = tk.BooleanVar(value=self.ui_fallback_requested)
        self.frame_policy_mode = tk.StringVar(value=self.frame_policy_requested)
        self.max_clicks = tk.StringVar(value='100')
        self.template_mode = tk.StringVar(value='CPU')
        self.ops_offset = 0
        self.ops_rows = 0
        self._frame_times = []
        self._build()
        self.refresh_windows()
        self.root.after(80, self._poll)

    # ---- shell ----------------------------------------------------------
    def _build(self):
        self.root.title('三国杀小程序 · 识屏决策可视化' + (' · 时机观察' if self.timing_only else ' · 手牌框校验' if self.hand_only else ''))
        self.root.configure(bg=BG)
        style = ttk.Style()
        try:
            style.theme_use('clam')
        except tk.TclError:
            pass
        style.configure('.', font=('Microsoft YaHei UI', 9), background=BG, foreground=TEXT)
        style.configure('TFrame', background=BG)
        style.configure('TLabel', background=BG, foreground=TEXT)
        style.configure('Muted.TLabel', foreground=MUTED)
        style.configure('Title.TLabel', font=('Microsoft YaHei UI', 10, 'bold'))
        style.configure('Big.TLabel', font=('Microsoft YaHei UI', 13, 'bold'))
        style.configure('TButton', padding=(7, 4))
        style.configure('TNotebook.Tab', background='#243041', foreground=MUTED, padding=(10,5))
        style.map('TNotebook.Tab', background=[('selected','#35485e')],
                  foreground=[('selected',TEXT)])
        style.configure('Vertical.TScrollbar', background='#334155', troughcolor=PANEL)
        style.configure('TCheckbutton', background=BG, foreground=TEXT)
        style.configure('TCombobox', padding=3)
        style.configure('Treeview', background=CARD, fieldbackground=CARD,
                        foreground=TEXT, rowheight=24, borderwidth=0)
        style.configure('Treeview.Heading', background='#243041', foreground=TEXT,
                        padding=(4, 4))
        style.map('Treeview', background=[('selected', '#27476b')])

        self._toolbar()
        self._statusbar()
        body = tk.Frame(self.root, bg=BG)
        body.pack(fill='both', expand=True, padx=12, pady=(6, 8))
        self.dashboard_columns = []
        body.rowconfigure(0, weight=1)
        body.columnconfigure(0, weight=0, minsize=self.preview_size[0] + 30)
        body.columnconfigure(1, weight=1)
        body.columnconfigure(2, weight=2)
        for index in range(3):
            pane = tk.Frame(body, bg=BG)
            pane.grid(row=0,column=index,sticky='nsew',padx=4)
            pane.pack_propagate(False)
            self.dashboard_columns.append(pane)
        preview, decision, seats = self.dashboard_columns
        self._preview(preview)
        self._algorithm(decision)
        tabs = self.tabs = ttk.Notebook(decision)
        tabs.pack(fill='both', expand=True, padx=4, pady=(8,0))
        situation, history, operations, counter, flow = (tk.Frame(tabs,bg=PANEL),
                                                         tk.Frame(tabs,bg=PANEL),
                                                         tk.Frame(tabs,bg=PANEL),
                                                         tk.Frame(tabs,bg=PANEL),
                                                         tk.Frame(tabs,bg=PANEL))
        tabs.add(situation, text='局势')
        tabs.add(history, text='出牌记录')
        tabs.add(operations, text='点击日志')
        tabs.add(counter, text='记牌')
        tabs.add(flow, text='牌流')
        self.situation_head = tk.Label(situation, text='等待回合信息', anchor='w',
                                       justify='left', wraplength=380, bg=PANEL,
                                       fg='#ffd166', font=('Microsoft YaHei UI', 10, 'bold'))
        self.situation_head.pack(fill='x', padx=6, pady=(4, 0))
        self.situation_tree = self._match_table(situation, (
            ('time','时间',50), ('text','局势',380)))
        for tone, colour in (('ACTION','#e8eef6'), ('ATTACK','#ff9f68'),
                             ('FIRE','#ff7b72'), ('DUEL','#ff9f68'),
                             ('REVEAL','#ffd166'), ('RESPONSE','#67d5e8'),
                             ('DAMAGE','#ff6b6b'), ('EQUIP','#8ee6a0'),
                             ('LOST','#ff6b6b'), ('JUDGE','#c792ea'),
                             ('HEAL','#8ee6a0'), ('MUTED','#9aa6b2'),
                             ('TURN','#ffd166'), ('PHASE','#8b98a9'),
                             ('DRAW','#9aa6b2'), ('DISCARD','#9aa6b2'),
                             ('GOOD','#8ee6a0'), ('BAD','#ff6b6b'),
                             ('WARN','#ffb454'), ('INFO','#e8eef6')):
            self.situation_tree.tag_configure(tone, foreground=colour)
        self.situation_tree.insert('', 'end', values=('', '等待场上动作…'))
        self.history_tree = self._match_table(history, (
            ('time','时间',66), ('kind','来源',78), ('card','牌面',112), ('target','目标',65)))
        self._operations(operations)
        counts, self.count_tag = self._panel(counter, '记牌器', '同步台账')
        counts.pack(fill='both', expand=True, padx=4, pady=4)
        self.count_tree = self._match_table(counts, (
            ('name','牌名',88), ('total','总',32), ('unseen','未见',40),
            ('discard','弃牌堆',46), ('processing','处理中',48),
            ('known','已知',36), ('skill','技能',74)))
        self.count_tree.insert('', 'end', values=('等待台账', '', '', '', '', '', ''))
        self.flow_tree = self._match_table(flow, (
            ('frame','帧',48), ('card','牌面',96), ('face','花色点数',66),
            ('source','从',64), ('dest','到',64), ('clue','依据',104), ('state','置信度',64)))
        self.flow_tree.insert('', 'end', values=('', '等待牌流线索', '', '', '', '', ''))
        self._recognition(seats)
        self._match_key = None
        self._count_key = None
        self._event_cursor = 0
        self._flow_key = None
        self._situation_key = None
        self._situation_last_seq = None
        self._situation_revision = -1
        self._roles_key = None
        self._seat_display = SeatStatusDisplay()
        self._seat_detail_key = None
        self._seat_match_key = None

    def _match_table(self, parent, columns):
        keys = tuple(key for key,_,_ in columns)
        tree = ttk.Treeview(parent, columns=keys, show='headings', height=6)
        for key,title,width in columns:
            tree.heading(key,text=title)
            tree.column(key,width=width,minwidth=36,anchor='w',stretch=key in ('card','name','kind'))
        scrollbar = ttk.Scrollbar(parent, orient='vertical',command=tree.yview)
        tree.configure(yscrollcommand=scrollbar.set)
        scrollbar.pack(side='right',fill='y',padx=(0,4),pady=4)
        tree.pack(side='left',fill='both',expand=True,padx=(5,0),pady=4)
        return tree

    def _toolbar(self):
        top = tk.Frame(self.root, bg=PANEL, height=52)
        top.pack(fill='x')
        top.pack_propagate(False)
        tk.Label(top, text='识屏决策可视化', bg=PANEL, fg=TEXT,
                 font=('Microsoft YaHei UI', 12, 'bold')).pack(side='left', padx=(14, 16))
        tk.Label(top, text='窗口', bg=PANEL, fg=MUTED).pack(side='left')
        self.window_box = ttk.Combobox(top, state='readonly', width=24)
        self.window_box.pack(side='left', padx=8)
        ttk.Button(top, text='刷新', command=self.refresh_windows).pack(side='left')
        ttk.Button(top, text='锁定', command=self.lock_window).pack(side='left', padx=6)
        tk.Frame(top, bg=BORDER, width=1).pack(side='left', fill='y', padx=12, pady=12)
        self.start_button = ttk.Button(top, text='开始识别', command=self.start)
        self.start_button.pack(side='left')
        ttk.Button(top, text='停止', command=self.stop).pack(side='left', padx=(6, 0))

        more = tk.Menubutton(top, text='⋯', bg=PANEL, fg=TEXT, activebackground=CARD,
                             activeforeground=TEXT, relief='flat', cursor='hand2',
                             font=('Microsoft YaHei UI', 12), padx=10)
        menu = tk.Menu(more, tearoff=0)
        menu.add_command(label='单步执行', command=self.single_step)
        menu.add_checkbutton(label='预览取点', variable=self.manual_mode,
                             command=self.toggle_manual)
        menu.add_checkbutton(label='自动点击', variable=self.auto_mode, command=self.toggle_auto)
        menu.add_checkbutton(label='UI回退(实验)', variable=self.ui_fallback_mode,
                             command=self.toggle_ui_fallback)
        frames_menu = tk.Menu(menu, tearoff=0)
        for label, value in (('稀疏帧：默认(每60帧+点击前)', 'periodic'),
                             ('连续帧：每帧保存(有上限)', 'all'),
                             ('对局自动录制：识别到开局开始、结算停止', 'match'),
                             ('不保存画面', 'off')):
            frames_menu.add_radiobutton(label=label, variable=self.frame_policy_mode,
                                        value=value, command=self.toggle_frame_policy)
        menu.add_cascade(label='帧保存策略', menu=frames_menu)
        menu.add_separator()
        menu.add_command(label='导出快照', command=self.export)
        menu.add_command(label='输出目录', command=self.open_output)
        menu.add_separator()
        menu.add_radiobutton(label='模板处理 CPU', variable=self.template_mode, value='CPU',
                             command=self._change_template_mode)
        menu.add_radiobutton(label='模板处理 GPU', variable=self.template_mode, value='GPU',
                             command=self._change_template_mode)
        more.configure(menu=menu)
        more.pack(side='right', padx=(6, 12))

        self.one_click_button = tk.Button(
            top, text='一键自动打', command=self.one_click_auto, bg='#1f7a4d', fg='white',
            activebackground='#25945e', activeforeground='white', relief='flat',
            font=('Microsoft YaHei UI', 10, 'bold'), padx=18, pady=3, cursor='hand2')
        self.one_click_button.pack(side='right', padx=(6, 0))
        tk.Label(top, text=f'上限 {self.max_clicks.get()}', bg=PANEL, fg=MUTED).pack(
            side='right', padx=8)

    def _panel(self, parent, title, subtitle=''):
        wrapper = tk.Frame(parent, bg=PANEL, highlightbackground=BORDER, highlightthickness=1)
        header = tk.Frame(wrapper, bg=PANEL)
        header.pack(fill='x', padx=12, pady=(8, 2))
        tk.Label(header, text=title, bg=PANEL, fg=TEXT,
                 font=('Microsoft YaHei UI', 10, 'bold')).pack(side='left')
        tag = tk.Label(header, text=subtitle, bg=PANEL, fg=MUTED)
        tag.pack(side='right')
        return wrapper, tag

    # ---- preview --------------------------------------------------------
    def _preview(self, parent):
        box = tk.Frame(parent, bg=PANEL, highlightbackground=BORDER, highlightthickness=1)
        box.pack(fill='both', expand=True)
        header = tk.Frame(box, bg=PANEL)
        header.pack(fill='x', padx=10, pady=6)
        tk.Label(header, text='画面与识别位置', bg=PANEL, fg=TEXT,
                 font=('Microsoft YaHei UI', 10, 'bold')).pack(side='left')
        self.preview_tag = tk.Label(header, text='未开始', bg=PANEL, fg=MUTED)
        self.preview_tag.pack(side='right')
        self.canvas = tk.Canvas(box, width=self.preview_size[0], height=self.preview_size[1],
                                bg='#080b0f', highlightthickness=0)
        self.canvas.pack(padx=8)
        box.bind('<Configure>', self._fit_preview)
        self.canvas.bind('<Button-1>', self.on_preview_click)
        legend = tk.Frame(box, bg=PANEL)
        legend.pack(fill='x', padx=10, pady=(6, 8))
        for color, text in ((GREEN, '按钮/友方'), (RED, '敌方/建议点击'),
                            (YELLOW, '手牌'), (BLUE, '公开牌'), (CYAN, '已选牌')):
            tk.Label(legend, text='●', bg=PANEL, fg=color).pack(side='left')
            tk.Label(legend, text=text, bg=PANEL, fg=MUTED).pack(side='left', padx=(1, 5))

    @staticmethod
    def _bind_wrap(container, labels):
        """按容器实际宽度换行，避免宽面板里被窄宽度挤成多行。"""
        def fit(event):
            width=max(240,event.width-28)
            for label in labels:
                if int(float(label['wraplength']))!=width:
                    label.configure(wraplength=width)
        container.bind('<Configure>',fit,add='+')

    def _fit_preview(self, event):
        scale = min((event.width - 18) / PROFILE_SIZE[0],
                    (event.height - 75) / PROFILE_SIZE[1])
        if scale <= 0:
            return
        size = tuple(round(value * scale) for value in PROFILE_SIZE)
        if size != self.preview_size:
            self.scale, self.preview_size = scale, size
            self.canvas.configure(width=size[0],height=size[1])
            self._overlay_signature = None
            self.last_sequence = None

    # ---- recognition ----------------------------------------------------
    def _recognition(self, parent):
        wrapper, self.rec_tag = self._panel(parent, '武将')
        wrapper.pack(fill='both', expand=True,padx=5)
        self.turn_label=tk.Label(wrapper,bg=PANEL,fg=TEXT,anchor='nw',
                                justify='left',wraplength=370,height=2)
        self.turn_label.pack(fill='x',padx=9)
        self.judgment_label=tk.Label(wrapper,bg=PANEL,fg=CYAN,anchor='nw',
                                     justify='left',wraplength=370,height=1)
        self.judgment_label.pack(fill='x',padx=9)
        self._bind_wrap(wrapper,(self.turn_label,self.judgment_label))
        self._last_judgment_text=None
        self.seat_widgets = []
        self.active_seat = None
        self.seat_rows = []
        self.seat_stack = tk.Frame(wrapper,bg=PANEL)
        self.seat_stack.pack(fill='both',expand=True)
        for index in range(4):
            panel = tk.Frame(self.seat_stack,bg=CARD,highlightbackground=BORDER,highlightthickness=1)
            panel.pack(fill='both',expand=True,padx=8,pady=(0,6))
            head = tk.Frame(panel,bg=CARD)
            head.pack(fill='x',padx=9,pady=(4,0))
            header = tk.Label(head,bg=CARD,fg=TEXT,anchor='w',
                              font=('Microsoft YaHei UI',10,'bold'))
            header.pack(side='left')
            hp = tk.Label(head,bg=CARD,fg=TEXT,anchor='e',
                          font=('Microsoft YaHei UI',10,'bold'))
            hp.pack(side='right')
            count = tk.Label(head,bg=CARD,fg=TEXT,anchor='e',font=('Microsoft YaHei UI',9,'bold'))
            count.pack(side='right',padx=(0,12))
            hand = tk.Canvas(panel,bg=CARD,height=72,highlightthickness=0)
            hand.pack(fill='x',padx=9,pady=(2,0))
            hand.configure(scrollregion=(0,0,1,72))
            hand.bind('<ButtonPress-1>', lambda event, c=hand: c.scan_mark(event.x, event.y))
            hand.bind('<B1-Motion>', lambda event, c=hand: c.scan_dragto(event.x, event.y, gain=1))
            hand.bind('<MouseWheel>', lambda event, c=hand:
                      c.xview_scroll(-1 if event.delta > 0 else 1, 'units'))
            gear = tk.Label(panel,bg=CARD,fg=MUTED,anchor='nw',justify='left',
                            wraplength=340,height=3)
            gear.pack(fill='x',padx=9,pady=(1,4))
            self._bind_wrap(panel,(gear,))
            spacer = tk.Frame(panel,bg=CARD)
            spacer.pack(fill='both',expand=True)
            for widget in (head,header,hp,count,gear):
                widget.bind('<Button-1>', lambda event, i=index: self._open_seat(i))
            self.seat_widgets.append((header,hp,count,hand,gear))

        self.seat_detail = tk.Frame(wrapper,bg=CARD,highlightbackground=BORDER,highlightthickness=1)
        titlebar=tk.Frame(self.seat_detail,bg=CARD)
        titlebar.pack(fill='x',padx=9,pady=7)
        ttk.Button(titlebar,text='返回四席',command=self._close_seat).pack(side='right')
        self.seat_detail_title=tk.Label(titlebar,bg=CARD,fg=TEXT,
                                       font=('Microsoft YaHei UI',11,'bold'))
        self.seat_detail_title.pack(side='left')
        self.seat_detail_text=tk.Text(self.seat_detail,bg=CARD,fg=TEXT,wrap='word',
                                      padx=10,pady=6,borderwidth=0,state='disabled',
                                      font=('Microsoft YaHei UI',10))
        detail_scroll=ttk.Scrollbar(self.seat_detail,orient='vertical',command=self.seat_detail_text.yview)
        self.seat_detail_text.configure(yscrollcommand=detail_scroll.set)
        detail_scroll.pack(side='right',fill='y',padx=(0,4),pady=4)
        self.seat_detail_text.pack(side='left',fill='both',expand=True,padx=(0,3),pady=(0,5))
        self.seat_detail_text.tag_configure('heading', foreground=CYAN, spacing1=12, spacing3=4,
                                            font=('Microsoft YaHei UI',10,'bold'))

    def _open_seat(self, index):
        if index >= len(self.seat_rows):
            return
        self.active_seat = self.seat_rows[index]['pid']
        self.seat_stack.pack_forget()
        self.seat_detail.pack(fill='both',expand=True,padx=8,pady=(0,6))
        self._render_seat_detail()

    def _close_seat(self):
        self.active_seat = None
        self.seat_detail.pack_forget()
        self.seat_stack.pack(fill='both',expand=True)

    def _render_seat_detail(self):
        if self.active_seat is None:
            return
        row=next((item for item in self.seat_rows if item['pid']==self.active_seat),None)
        if row is None:
            self._close_seat()
            return
        detail_key=(self.active_seat,row['title'],row['color'],row['sections'])
        if detail_key==self._seat_detail_key:
            return
        self._seat_detail_key=detail_key
        box=self.seat_detail_text
        scroll=box.yview()[0]
        self.seat_detail_title.configure(text=row['title'],fg=row['color'])
        box.configure(state='normal')
        box.delete('1.0','end')
        for heading,content in row['sections']:
            box.insert('end',heading+'\n','heading')
            box.insert('end',content+'\n')
        box.configure(state='disabled')
        box.yview_moveto(scroll)

    # ---- algorithm ------------------------------------------------------
    def _algorithm(self, parent):
        wrapper, self.algo_tag = self._panel(parent, '算法决策', 'GREEDY · 非全局最优')
        wrapper.pack(fill='x', pady=(10, 0))
        self.action_label = tk.Label(wrapper, text='等待识别', bg=PANEL, fg=BLUE,
                                     font=('Microsoft YaHei UI', 13, 'bold'), anchor='w')
        self.action_label.pack(fill='x', padx=12)
        self.reason_label = tk.Label(wrapper, text='—', bg=PANEL, fg=TEXT, anchor='w',
                                     justify='left', wraplength=295)
        self.reason_label.pack(fill='x', padx=12, pady=(2, 2))
        self.steps_label = tk.Label(wrapper, text='下一步：—', bg=PANEL, fg=MUTED,
                                    anchor='w', justify='left', wraplength=295)
        self.steps_label.pack(fill='x', padx=12, pady=(0, 6))
        self.candidate_tree = ttk.Treeview(wrapper, columns=('card', 'target', 'score', 'why'),
                                           show='headings', height=3)
        for column, title, width in (('card', '候选牌', 84), ('target', '目标', 62),
                                     ('score', '分值', 49), ('why', '依据', 118)):
            self.candidate_tree.heading(column, text=title)
            self.candidate_tree.column(column, width=width, anchor='w')
        self.candidate_tree.pack(fill='x', padx=12, pady=(0, 8))
        self.candidate_tree.tag_configure('pick', background='#23405f', foreground=CYAN)

    # ---- operations -----------------------------------------------------
    def _operations(self, parent):
        wrapper, self.ops_tag = self._panel(parent, '操作记录', '0 次点击')
        wrapper.pack(fill='both', expand=True, pady=(10, 0))
        columns = ('time', 'op', 'step', 'point', 'result')
        self.ops_tree = ttk.Treeview(wrapper, columns=columns, show='headings', height=9)
        for column, title, width in (('time', '时间', 62), ('op', '操作', 62),
                                     ('step', '步骤', 54), ('point', '坐标', 49),
                                     ('result', '结果', 100)):
            self.ops_tree.heading(column, text=title)
            self.ops_tree.column(column, width=width, anchor='w')
        scroll = ttk.Scrollbar(wrapper, orient='vertical', command=self.ops_tree.yview)
        self.ops_tree.configure(yscrollcommand=scroll.set)
        self.ops_tree.pack(side='left', fill='both', expand=True, padx=(12, 0), pady=(0, 8))
        scroll.pack(side='right', fill='y', padx=(0, 8), pady=(0, 8))
        self.ops_tree.tag_configure('ok', foreground=GREEN)
        self.ops_tree.tag_configure('bad', foreground=RED)
        self.ops_tree.tag_configure('wait', foreground=YELLOW)
        self.ops_tree.tag_configure('muted', foreground=MUTED)

    def _statusbar(self):
        bar = tk.Frame(self.root, bg=PANEL, height=28)
        bar.pack(fill='x', side='bottom')
        bar.pack_propagate(False)
        self.status_left = tk.Label(bar, text='未锁定窗口', bg=PANEL, fg=MUTED)
        self.status_left.pack(side='left', padx=12)
        self.status_note = tk.Label(bar, text='锁定窗口后开始', bg=PANEL, fg=MUTED)
        self.status_note.pack(side='left', padx=12)
        self.status_right = tk.Label(bar, text='—', bg=PANEL, fg=MUTED)
        self.status_right.pack(side='right', padx=12)

    # ---- window control -------------------------------------------------
    def refresh_windows(self):
        try:
            self.windows = list_windows()
        except Exception as error:
            messagebox.showerror('窗口枚举失败', str(error))
            return
        labels = [row.label for row in self.windows]
        self.window_box['values'] = labels
        if not labels:
            self.window_box.set('')
            return
        favorite = next((i for i, row in enumerate(self.windows)
                         if row.title.strip() == '三国杀'), None)
        if favorite is None:
            favorite = next((i for i, row in enumerate(self.windows)
                             if '三国杀' in row.title and '可视化' not in row.title), 0)
        self.window_box.current(favorite)
        self.note(f'已枚举 {len(labels)} 个窗口，请选择三国杀小程序窗口。')

    def _change_template_mode(self, event=None):
        if self.runner:
            self.runner.worker.template_mode = self.template_mode.get()

    def auto_lock(self):
        if self.runner or not self.windows:
            return
        favorite = next((i for i, row in enumerate(self.windows)
                         if row.title.strip() == '三国杀'), None)
        if favorite is None:
            favorite = next((i for i, row in enumerate(self.windows)
                             if '三国杀' in row.title and '可视化' not in row.title), None)
        if favorite is None:
            return
        self.window_box.current(favorite)
        self.lock_window()

    def enable_auto_lock_loop(self):
        """等待三国杀窗口出现并自动锁定开始录制（只读，不点击）。"""
        self._auto_lock_enabled = True
        self.root.after(1500, self._auto_lock_tick)

    def _auto_lock_tick(self):
        if not getattr(self, '_auto_lock_enabled', False):
            return
        if self.runner and self.runner.running:
            return
        try:
            self.refresh_windows()
            self.auto_lock()
        except Exception as error:
            self.note(f'自动锁定失败：{type(error).__name__}: {error}')
        if self.runner and self.runner.running:
            self.note('窗口已自动锁定，开始录制')
            return
        self.root.after(1500, self._auto_lock_tick)

    def lock_window(self):
        index = self.window_box.current()
        if index < 0 or index >= len(self.windows):
            messagebox.showwarning('未选择窗口', '请先刷新并选择一个窗口')
            return
        info = self.windows[index]
        if self.runner:
            self.stop()
        try:
            try:
                session = WindowCaptureSession.lock(info.hwnd)
            except WindowCaptureError as lock_error:
                if '最小化' in str(lock_error) or '过小' in str(lock_error):
                    try:
                        from .live_capture import user32
                        user32.ShowWindow(int(info.hwnd), 9)  # SW_RESTORE
                        user32.SetForegroundWindow(int(info.hwnd))
                        user32.BringWindowToTop(int(info.hwnd))
                        import time as _time
                        _time.sleep(0.8)
                    except Exception:
                        pass
                    session = WindowCaptureSession.lock(info.hwnd)
                else:
                    raise
            output = ROOT / '对局记录' / ('实机识屏_' + datetime.now().strftime('%Y%m%d_%H%M%S'))
            self.runner = LiveRunner(session.window, output, max_clicks=int(self.max_clicks.get()),
                                     hand_only=self.hand_only, world_replay=self.world_replay,
                                     timing_only=self.timing_only,
                                     ui_fallback=bool(self.ui_fallback_mode.get()),
                                     frame_policy=self.frame_policy_mode.get(),
                                     max_saved_frames=self.max_saved_frames,
                                     ai_suggestions=self.ai_suggestions)
        except (WindowCaptureError, ValueError) as error:
            messagebox.showerror('锁定失败', str(error))
            return
        self._change_template_mode()
        self.locked = self.runner.window
        self._previous_hand_overlay = []
        self._overlay_signature = None
        self.last_sequence = None
        self.ops_offset = 0
        self.ops_rows = 0
        self._match_key = None
        self._roles_key = None
        self._seat_display.clear()
        self._seat_match_key = None
        self._last_judgment_text = None
        self.ops_tree.delete(*self.ops_tree.get_children())
        self.status_left.configure(text=f'已锁定 {self.locked.title} · {self.locked.client_width}x'
                                        f'{self.locked.client_height} · hwnd {self.locked.hwnd}')
        self._add_ui('锁定窗口', f'{self.locked.title} ({self.locked.process})')
        self.start()

    def start(self):
        if not self.runner:
            messagebox.showwarning('未锁定窗口', '请先刷新窗口并锁定目标')
            return
        if self.runner.clicks >= self.runner.max_clicks:
            messagebox.showinfo('需要重开', '本次已达到点击上限，请重新锁定窗口')
            return
        self.runner.start()
        self.start_button.configure(text='识别中…')
        self._add_ui('开始识别', '只读识别已启动，自动点击未开启')

    def stop(self):
        if self.runner:
            self.runner.stop()
            self.runner.set_auto(False)
        self._set_auto_ui(False)
        self.start_button.configure(text='开始识别')
        self._add_ui('停止识别', '采集已停止')

    def _set_auto_ui(self, enabled):
        self.auto_mode.set(bool(enabled))
        if enabled:
            self.one_click_button.configure(text='停止自动打', bg='#7a2e2e',
                                            activebackground='#9b3a3a')
        else:
            self.one_click_button.configure(text='一键自动打', bg='#1f7a4d',
                                            activebackground='#25945e')

    def one_click_auto(self):
        if self.hand_only or self.timing_only:
            self._set_auto_ui(False)
            self.manual_mode.set(False)
            self.note('当前为只读观察模式，点击输入已关闭。')
            return
        if self.runner and self.runner.auto:
            self.runner.set_auto(False)
            self._set_auto_ui(False)
            self._add_ui('停止自动打', '自动点击已关闭')
            return
        if not self.runner:
            self.auto_lock()
        if not self.runner:
            messagebox.showwarning('未找到窗口', '请先打开三国杀小程序窗口')
            return
        if not self.runner.running:
            self.runner.start()
        budget = int(self.max_clicks.get())
        if self.runner.clicks >= budget:
            messagebox.showinfo('需要重开', '本次已达到点击上限，请重新锁定窗口')
            return
        self.runner.max_clicks = budget
        self.runner.set_auto(True)
        self._set_auto_ui(True)
        self._add_ui('一键自动打', f'自动点击已开启，上限 {budget} 次')

    def toggle_auto(self):
        if self.hand_only or self.timing_only:
            self._set_auto_ui(False)
            self.manual_mode.set(False)
            self.note('当前为只读观察模式，点击输入已关闭。')
            return
        if not self.runner:
            self._set_auto_ui(False)
            messagebox.showwarning('未锁定窗口', '请先锁定目标窗口')
            return
        if self.auto_mode.get():
            budget = int(self.max_clicks.get())
            if not messagebox.askyesno(
                    '开启真实点击',
                    f'允许程序自动点击锁定窗口，最多 {budget} 次。\n'
                    '每次点击前校验窗口、前台和遮挡；识别不确定时只等待。\n\n继续？'):
                self._set_auto_ui(False)
                return
            self.runner.max_clicks = budget
            self.runner.set_auto(True)
            self._set_auto_ui(True)
            self._add_ui('开启自动点击', f'上限 {budget} 次')
        else:
            self.runner.set_auto(False)
            self._set_auto_ui(False)
            self._add_ui('关闭自动点击', '只保留识别')

    def toggle_manual(self):
        if self.hand_only or self.timing_only:
            self._set_auto_ui(False)
            self.manual_mode.set(False)
            self.note('当前为只读观察模式，点击输入已关闭。')
            return
        self.canvas.configure(cursor='crosshair' if self.manual_mode.get() else '')
        self.note('预览取点已开启：点击预览发送一次真实点击。' if self.manual_mode.get()
                  else '预览取点已关闭。')

    def toggle_ui_fallback(self):
        """仅把开关透传给 worker；是否真的回退由 worker 的稳定帧判定决定。"""
        enabled = bool(self.ui_fallback_mode.get())
        if self.runner is not None:
            self.runner.ui_fallback = enabled
            self.runner.worker.ui_fallback = enabled
        self.note('UI回退已开启：仅在世界未就绪且识别稳定时生成点击建议，自动点击仍需单独开启。'
                  if enabled else 'UI回退已关闭，仅使用世界模型计划。')

    def toggle_frame_policy(self):
        """帧保存策略即时生效；'all' 受会话帧数上限保护。"""
        policy = self.frame_policy_mode.get()
        if self.runner is not None:
            self.runner.frame_policy = policy
        text = {'periodic': '稀疏帧（每60帧+点击前），与旧行为一致',
                'all': f'连续帧（每帧保存，上限 {self.max_saved_frames} 帧）',
                'match': f'对局自动录制（识别到开局开始，结算停止，上限 {self.max_saved_frames} 帧）',
                'off': '不保存画面'}.get(policy, policy)
        self.note(f'帧保存策略：{text}')

    def single_step(self):
        if self.hand_only or self.timing_only:
            self._set_auto_ui(False)
            self.manual_mode.set(False)
            self.note('当前为只读观察模式，点击输入已关闭。')
            return
        if not self.runner:
            messagebox.showwarning('未锁定窗口', '请先锁定目标窗口')
            return
        self.runner.request_single()
        self._add_ui('请求单步', '当前帧有明确点击建议时执行一次')

    def on_preview_click(self, event):
        if not self.manual_mode.get():
            return
        if not self.runner:
            messagebox.showwarning('未锁定窗口', '请先锁定目标窗口')
            return
        try:
            x, y = _canvas_point_to_client(self.canvas.canvasx(event.x),
                                           self.canvas.canvasy(event.y), self.scale)
        except ValueError as error:
            self.note(f'预览取点无效：{error}')
            return
        try:
            self.runner.request_manual(x, y)
            self._add_ui('手动点击', f'窗口内 ({x},{y})')
        except ClickRefused as error:
            self.note(f'手动点击被拒绝：{error}')

    def export(self):
        snapshot = self.runner.snapshot() if self.runner else None
        if not snapshot:
            messagebox.showinfo('没有画面', '还没有可导出的识别结果')
            return
        row = {key: value for key, value in snapshot.items() if key not in ('image', 'frame')}
        row['frame'] = snapshot.get('frame')
        row['last_click'] = self.runner.last_click if self.runner else None
        row['exported_at'] = datetime.now().astimezone().isoformat(timespec='milliseconds')
        path = Path(self.runner.output) / ('export_' + datetime.now().strftime('%H%M%S') + '.json')
        path.write_text(json.dumps(row, ensure_ascii=False, indent=2, default=str),
                        encoding='utf-8')
        self._add_ui('导出快照', str(path))

    def open_output(self):
        if self.runner and Path(self.runner.output).exists():
            os.startfile(str(self.runner.output))
        else:
            messagebox.showinfo('没有输出', '开始识别后才会生成输出目录')

    # ---- refresh --------------------------------------------------------
    def _poll(self):
        # 稳定性：界面刷新/事件处理的任何异常都记录后继续，绝不让 Tk 回调链断掉。
        try:
            self._refresh()
        except Exception as error:  # noqa: BLE001
            self._gui_error(f'refresh: {type(error).__name__}: {error}')
        try:
            self._poll_events()
        except Exception as error:  # noqa: BLE001
            self._gui_error(f'events: {type(error).__name__}: {error}')
        finally:
            self.root.after(32, self._poll)

    def _gui_error(self, message):
        self._last_gui_error = message
        try:
            import traceback
            from pathlib import Path as _Path
            log = self.output if getattr(self, 'output', None) else \
                _Path(r'D:\sgs\临时文件')
            with (_Path(log) / 'gui_errors.log').open('a', encoding='utf-8') as f:
                f.write(message + '\n' + traceback.format_exc(limit=6) + '\n')
        except OSError:
            pass

    def _refresh(self):
        # --auto-click 模式：若 auto 被中途关掉（或没开起来），20 秒后自动恢复。
        if getattr(self, '_auto_click_requested', False) and self.runner is not None:
            now = time.monotonic()
            if (not self.runner.auto and self.runner.clicks < self.runner.max_clicks
                    and now - getattr(self, '_auto_reenable_at', 0.0) > 20.0):
                self._auto_reenable_at = now
                try:
                    self.runner.set_auto(True)
                    self._set_auto_ui(True)
                    self._add_ui('自动打恢复', '检测到自动点击被关闭，已重新开启')
                except Exception:
                    pass
        if self.runner:
            if not self.runner.running and self.start_button['text'] == '识别中…':
                self.start_button.configure(text='开始识别')
            if bool(self.runner.auto) != bool(self.auto_mode.get()):
                self._set_auto_ui(bool(self.runner.auto))
        snapshot = self.runner.snapshot() if self.runner else None
        if snapshot and snapshot['sequence'] != self.last_sequence:
            self.last_sequence = snapshot['sequence']
            now = time.monotonic()
            self._frame_times = (self._frame_times + [now])[-10:]
            self._draw(snapshot)
            self._update_status(snapshot)
        if snapshot and snapshot.get('error'):
            self.note('错误：' + snapshot['error'])

    def _draw(self, snapshot):
        image = snapshot['image']
        shown = cv2.cvtColor(image, cv2.COLOR_BGR2RGB)
        if self.scale != 1.0:
            shown = cv2.resize(shown, self.preview_size, interpolation=cv2.INTER_AREA)
        self.photo = ImageTk.PhotoImage(Image.fromarray(shown))
        if self._image_id is None:
            self._image_id = self.canvas.create_image(0, 0, image=self.photo, anchor='nw')
        else:
            self.canvas.itemconfigure(self._image_id, image=self.photo)
        frame = snapshot.get('frame') or {}
        hand=_steady_hand_overlay(frame.get('hand') or [],self._previous_hand_overlay)
        self._previous_hand_overlay=hand
        frame=dict(frame,hand=hand)
        if self.hand_only:
            frame = {'stage':frame.get('stage'),'stage_zh':frame.get('stage_zh'),
                     'hand':frame.get('hand', [])}
        scale = self.scale
        width, height = self.preview_size
        plan = frame.get('plan') or {}
        action = (snapshot.get('action_plan') or {}).get('action') or {}
        signature = (frame.get('stage'), frame.get('prompt'), frame.get('draft'),
                     tuple((tuple(card['bbox']), card.get('name'), card.get('rank'), card.get('suit'))
                           for card in frame.get('public_cards', ())),
                     tuple((card.get('left'), card.get('top'), card.get('name'), card.get('suit'), card.get('rank'),
                            card.get('status'), card.get('identity_status'), card.get('selected'))
                           for card in frame.get('hand') or []),
                     tuple((role, player.get('hp'), player.get('relationship'))
                           for role, player in sorted((frame.get('board') or {}).items())),
                     tuple((control.get('id'), tuple(control.get('center') or []))
                           for control in frame.get('controls') or []),
                     plan.get('kind'), tuple(plan.get('point') or []),
                     action.get('step'), action.get('step_index'))
        if signature == self._overlay_signature:
            return
        self._overlay_signature = signature
        for item in self._overlay_items:
            self.canvas.delete(item)
        before = set(self.canvas.find_all())

        for control in frame.get('controls') or []:
            center = control.get('center') or []
            if len(center) != 2:
                continue
            x, y = center[0] * scale, center[1] * scale
            self.canvas.create_oval(x - 10, y - 10, x + 10, y + 10,
                                    outline=GREEN, width=2)
            self._tag(x + 12, y - 8, control.get('label_zh', control.get('id', '')), GREEN)

        board = frame.get('board') or {}
        for role, player in board.items():
            point = player.get('target') or []
            if len(point) != 2:
                continue
            x, y = point[0] * scale, point[1] * scale
            relationship = player.get('relationship') or 'UNKNOWN'
            label, color = REL.get(relationship, ('未知', MUTED))
            if role == 'SELF':
                color = BLUE
            self.canvas.create_oval(x - 14, y - 14, x + 14, y + 14, outline=color, width=2)
            text = f"{role} {label} HP {player.get('hp') if player.get('hp') is not None else '?'}"
            self._tag(x + 17, y - 10, text, color)

        hand = sorted((card for card in frame.get('hand') or []
                       if card.get('left') is not None and card.get('top') is not None),
                      key=lambda card: card['left'])
        for index, card in enumerate(hand):
            left, top = card['left'], card['top']
            next_left = hand[index+1]['left'] if index+1<len(hand) else left+40
            right = min(left+40,next_left-2)
            x1, y1 = left * scale, top * scale
            x2, y2 = right * scale, min(top+110,PROFILE_SIZE[1]-17) * scale
            recognized = card.get('status') == 'RECOGNIZED'
            color = CYAN if card.get('selected') else (GREEN if recognized else YELLOW)
            self.canvas.create_rectangle(x1, y1, x2, y2, outline=color,
                                         width=3 if card.get('selected') else 2)
            name = card.get('name') or ('遮挡' if card.get('identity_status') == 'OCCLUDED' else '未识别')
            rank = card.get('rank')
            suit = SUIT.get(card.get('suit'), '')
            text = f'{name} {rank if rank is not None else ""}{suit}'
            label_y = min(y2+2, height-14) if index%2==0 else max(0,y1-15)
            self._tag(x1 + 2, label_y, text, color, anchor='nw', small=True)

        for card in frame.get('public_cards', ()):
            x1, y1, x2, y2 = (value * scale for value in card['bbox'])
            self.canvas.create_rectangle(x1, y1, x2, y2, outline=BLUE, width=2)
            rank, suit = card.get('rank'), SUIT.get(card.get('suit'), '')
            self._tag(x1 + 2, y1 + 2, f"公开 {card['name']} {suit}{rank}", BLUE, small=True)

        if self.hand_only:
            self._overlay_items = [item for item in self.canvas.find_all() if item not in before]
            return

        plan = frame.get('plan') or {}
        point = plan.get('point')
        action = (snapshot.get('action_plan') or {}).get('action') or {}
        if plan.get('kind') == 'CLICK' and isinstance(point, (list, tuple)) and len(point) == 2:
            x, y = point[0] * scale, point[1] * scale
            self.canvas.create_oval(x - 15, y - 15, x + 15, y + 15, outline=RED, width=3)
            self.canvas.create_line(x - 20, y, x + 20, y, fill=RED, width=2)
            self.canvas.create_line(x, y - 20, x, y + 20, fill=RED, width=2)
            step = action.get('step') or plan.get('step') or ''
            index = action.get('step_index')
            total = action.get('total_steps')
            prefix = f'{index}/{total} ' if index and total else ''
            self._tag(x + 19, y - 12, f'▶ {prefix}{STEP_ZH.get(step, step)}', RED)
        else:
            reason = (action.get('reason_zh') or plan.get('reason_zh') or '等待')[:18]
            self.canvas.create_rectangle(width - 160, 62, width - 8, 88,
                                         fill='#2b2a1a', outline=YELLOW)
            self.canvas.create_text(width - 12, 75, text='等待 · ' + reason, anchor='e',
                                    fill=YELLOW, font=('Microsoft YaHei UI', 8))

        stage = frame.get('stage_zh') or frame.get('stage') or '未识别'
        prompt = frame.get('prompt') or '—'
        self.canvas.create_rectangle(0, 0, width, 58, fill='#080b0f',
                                     outline='', stipple='gray50')
        self.canvas.create_text(10, 8, text=f'阶段  {stage}', anchor='nw', fill=TEXT,
                                font=('Microsoft YaHei UI', 10, 'bold'))
        self.canvas.create_text(10, 31, text=f'提示  {prompt}', anchor='nw', fill=MUTED,
                                font=('Microsoft YaHei UI', 8))
        self._overlay_items = [item for item in self.canvas.find_all()
                               if item not in before and item != self._image_id]

    def _tag(self, x, y, text, color, *, anchor='w', small=False):
        font = ('Microsoft YaHei UI', 8 if small else 9)
        temp = self.canvas.create_text(x, y, text=text, anchor=anchor, fill=color, font=font)
        box = self.canvas.bbox(temp)
        if box:
            back = self.canvas.create_rectangle(box[0] - 2, box[1] - 1, box[2] + 2, box[3] + 1,
                                                fill='#080b0f', outline='', stipple='gray50')
            self.canvas.tag_lower(back, temp)

    def _update_status(self, snapshot):
        frame = snapshot.get('frame') or {}
        view = snapshot.get('game_view') or {}
        plan = snapshot.get('action_plan') or {}
        action = plan.get('action') or {}
        age = max(0.0, time.monotonic() - snapshot['monotonic_ns'] / 1e9)
        stage = frame.get('stage_zh') or frame.get('stage') or '未识别'
        if (view.get('timing') or {}).get('current_turn_player')=='P3':
            stage += ' · 自身回合'
        self.rec_tag.configure(text=f"帧 #{snapshot['sequence']}")
        self.preview_tag.configure(text=(f"{len(frame.get('hand', []))} 个手牌框 · {age:.2f}s"
                                        if self.hand_only else f"{age:.2f}s · {snapshot.get('method', '')}"))
        self._update_seats(frame,view)
        # 只重绘当前可见页签：隐藏页签保留旧内容，切回时按键值整体重建。
        try:
            tab_index = self.tabs.index('current')
        except tk.TclError:
            tab_index = 0
        if tab_index in (1, 3):
            self._update_match(snapshot,frame)
        if tab_index == 4:
            self._update_flow(frame)
        self._update_situation(frame)

        algorithm = (plan.get('algorithm') or {}).get('name') or 'GREEDY_SCREEN_PILOT'
        self.algo_tag.configure(text=f"{algorithm} · 非全局最优")
        kind = action.get('kind') or 'WAIT'
        if kind == 'WAIT':
            world=view.get('world_model') or {}
            selected=world.get('canonical_action')
            if selected:
                label=world.get('action_label') or ACTION_ZH.get(selected['type'],selected['type'])
                self.action_label.configure(text=f'世界合法动作 · {label}',fg=CYAN)
                self.reason_label.configure(text=f"GameWorld 修订 {world['revision']} · {world['candidate_count']} 个合法动作")
                self.steps_label.configure(text=world.get('reason') or '等待界面动作映射')
            elif world.get('status')=='WORLD_RESOLVED':
                self.action_label.configure(text='世界动作已结算',fg=GREEN)
                self.reason_label.configure(text=world['reason'])
                self.steps_label.configure(text='可点「重放演示」查看结算前后')
            else:
                self.action_label.configure(text='等待 · 暂不操作', fg=YELLOW)
                self.reason_label.configure(text=action.get('reason_zh') or '当前没有可执行动作')
                self.steps_label.configure(text='下一步：等待识别到可执行窗口')
        else:
            card = action.get('card') or ''
            target = f" → {action['target']}" if action.get('target') else ''
            step = action.get('step') or ''
            index = action.get('step_index')
            total = action.get('total_steps')
            score = action.get('score')
            score_text = f'  分值 {score}' if isinstance(score, (int, float)) else ''
            kind_zh = ACTION_ZH.get(kind, kind)
            self.action_label.configure(text=f'{kind_zh}  {card}{target}', fg=CYAN)
            reason = action.get('reason_zh') or ''
            step_text = (f'步骤 {index}/{total} · {STEP_ZH.get(step, step)}'
                         if index and total else STEP_ZH.get(step, step))
            self.reason_label.configure(text=f'{step_text}{score_text}\n{reason}')
            steps = action.get('steps') or []
            if steps:
                step_row = steps[0]
                point = step_row.get('point') or []
                where = f'({point[0]},{point[1]})' if len(point) == 2 else '—'
                expect = step_row.get('expect') or 'UNKNOWN'
                self.steps_label.configure(
                    text=f"下一步：点击 {step_row.get('object_id') or '—'} @ {where}"
                         f" · 预期 {EXPECT_ZH.get(expect, expect)}")
            else:
                self.steps_label.configure(text='下一步：—')

        self.candidate_tree.delete(*self.candidate_tree.get_children())
        candidates = plan.get('candidates') or frame.get('plan_candidates') or []
        draft = frame.get('draft')
        if draft is not None:
            recommendation = draft.get('recommendation') or {}

            candidates = [{
                'card': row['name'] or row['raw_name'] or '未读准',
                'target': '自己将框' if row['row'] == 'SELF' else '队友将框',
                'score': round(row['score'], 4) if 'score' in row else '—',
                'reason': '当前高亮' if row.get('highlight') else row.get('template_id') or '待确认身份',
                'selected': row['slot'] == recommendation.get('slot'),
            } for row in draft['candidates']]
        for row in candidates:
            card = row.get('card') or '?'
            if row.get('rank') is not None:
                card += f" {row['rank']}{SUIT.get(row.get('suit'), '')}"
            self.candidate_tree.insert(
                '', 'end',
                values=(card, row.get('target') or '—', row.get('score', '—'),
                        row.get('reason') or row.get('rule_ref') or ''),
                tags=('pick',) if row.get('selected') else ())
        if not candidates:
            self.candidate_tree.insert('', 'end', values=('无可执行候选', '', '', ''))

        last = self.runner.last_click if self.runner else None
        self.ops_tag.configure(text=f'{snapshot.get("clicks", 0)} 次点击')
        fps = snapshot.get('fps') or 0.0
        self.status_right.configure(
            text=f"{stage} · {fps:.1f} fps · {snapshot.get('analysis', {}).get('analysis_ms', '?')} ms"
                 f" · {'前台' if snapshot.get('foreground') else '非前台'}")
        feedback = getattr(self.runner, 'last_action_feedback', None) if self.runner else None
        if feedback and feedback.get('text'):
            self.status_note.configure(text=f"动作反馈：{feedback['text']}")
        elif last:
            verified = last.get('effect_verified')
            state = ('待确认' if verified is None else '已确认' if verified else '未观察到')
            self.status_note.configure(
                text=f"最近点击 ({last.get('client_x')},{last.get('client_y')}) · {state}")

    def _update_seats(self, frame, view):
        sync = frame.get('state_sync') or {}
        states = (sync.get('observable_state') or {}).get('players') or {}
        issues = set(sync.get('issues') or ())
        own_seat = frame.get('own_seat')
        offsets = {'SELF':0,'RIGHT':1,'TOP':2,'LEFT':3}
        role_names = {'SELF':'自己','TOP':'上方','LEFT':'左侧','RIGHT':'右侧'}

        def names(items):
            return '、'.join(
                ((item.get('label') or item.get('name') or item.get('card_name')
                  or ('未知判定' if item.get('unknown') else '未知牌'))
                 + ('（推断）' if item.get('inferred') else ''))
                if isinstance(item,dict) else str(item) for item in items) or '空'

        def zone(items, field):
            if items is None:
                return '?'
            if field!='equipment':
                return names(items)
            return '、'.join(
                f"{SUIT.get(item.get('suit'),'？')}{item.get('rank') or ''} {item.get('name') or '未知牌'}"
                if isinstance(item,dict) else f'？ {item}' for item in items) or '空'

        GEAR_ORDER = (('weapon', '武器'), ('armor', '防具'),
                      ('offensive_mount', '进攻马'), ('defensive_mount', '防御马'))

        def gear_slots(items):
            """Always show all four equipment positions, not just occupied ones."""
            if items is None:
                return ' '.join(f'{label}?' for _, label in GEAR_ORDER)
            held = {item.get('slot'): item for item in items
                    if isinstance(item, dict) and item.get('slot')}
            parts = []
            for slot, label in GEAR_ORDER:
                item = held.get(slot)
                if item is None:
                    parts.append(f'{label}—')
                    continue
                suit = SUIT.get(item.get('suit'), '')
                mark = '（推断）' if item.get('inferred') else ''
                parts.append(f"{label}{suit}{item.get('rank') or ''}{item.get('name') or '?'}{mark}")
            return ' '.join(parts)

        timing=view.get('timing') or {}
        phases={'PREPARE':'准备','JUDGE':'判定','DRAW':'摸牌','PLAY':'出牌',
                'DISCARD':'弃牌','FINISH':'结束'}
        actor=next((p for p in view.get('players',()) if p['player_id']==timing.get('current_turn_player')),None)
        status=''
        if frame.get('turn_context'):
            who=(actor.get('general_name') or role_names.get(actor.get('seat_role'))) if actor else '回合归属未知'
            round_text=f"第 {timing['round']} 轮" if timing.get('round') else '轮次未知'
            phase=phases.get(timing.get('current_phase'),'阶段未知')
            response=' · 自己响应' if timing.get('response_actor')=='P3' else ''
            status=f"{round_text} · {who} · {phase}{response}"
            window=timing.get('current_window')
            if window:
                window_label={'PHASE_ACTIVE_WINDOW':'主动出牌窗口','DYING_RESPONSE':'濒死救援窗口'}.get(window,window)
                status+=f"\n{window_label}"
            elif timing.get('visible_event_hint')=='RESPONSE_WINDOW_OPEN':
                status+='\n响应窗口'
            if timing.get('response_actor')=='P3' and timing.get('requested_cards'):
                status+=' · 需要 '+ ' / '.join(timing['requested_cards'])
        gaps=frame.get('stable_critical_gaps') or []
        if gaps:
            status+=('\n' if status else '')+'识别未稳定：'+'、'.join(gaps[:3])+('等' if len(gaps)>3 else '')
        world=frame.get('world_session') or {}
        world_labels={'READY':'已同步','PARTIAL':'待补全','DESYNC':'与画面冲突',
                      'WAITING_IDENTITY':'等待武将确认','WAITING_SEAT':'等待座次',
                      'WAITING_TURN_ORDER':'等待行动顺序','UNSUPPORTED_TEMPLATE':'武将规则不可执行'}
        if world.get('status'):
            text='世界模型：'+world_labels.get(world['status'],world['status'])
            if world.get('revision'):
                text+=f" R{world['revision']}"
            if world.get('mismatches'):
                text+=' · '+str(world['mismatches'][0].get('field'))
            elif world.get('reason') and world['status']!='READY':
                text+=' · '+str(world['reason'])
            status+=('\n' if status else '')+text
        events=frame.get('events') or []
        if events:
            last=events[-1]
            status+=f"\n事件 {last.get('rule_event_id') or last.get('event_type')} · {last.get('actor') or '—'}"
        if status!=self.turn_label.cget('text'):
            self.turn_label.configure(text=status)
        timeline=frame.get('match_timeline') or {}
        match_key=timeline.get('revision')
        if match_key!=self._seat_match_key or frame.get('stage') in ('HUMAN_ROOM','SELECT_GENERAL','MATCH_RESULT'):
            self._seat_display.clear()
            self._seat_match_key=match_key
        panel=frame.get('judgment_panel') or {}
        if frame.get('stage') in ('HUMAN_ROOM','SELECT_GENERAL','MATCH_RESULT'):
            self._last_judgment_text=None
        elif panel.get('title'):
            card=panel.get('result_card') or {}
            result=(f" · {SUIT.get(card.get('suit'),'')}{card.get('rank') or ''} {card['name']}"
                    if card.get('name') else '')
            role=role_names.get(panel.get('seat_role'),'座位未确认')
            self._last_judgment_text=f"最近判定 {panel['title']} · {role}{result}"
        judgment_text=self._last_judgment_text or ''
        if judgment_text!=self.judgment_label.cget('text'):
            self.judgment_label.configure(text=judgment_text)
        now=time.monotonic()
        rows = []
        for player in view.get('players', ()):
            pid, role = player['player_id'],player['seat_role']
            observed = dict(states.get(pid) or {})
            observed.update({field:player[field] for field in
                             ('max_hp','armor','marks','equipment','judge_zone','hand_count')
                             if player.get(field) is not None})
            stable = ((frame.get('stable_state') or {}).get('players') or {}).get(pid) or {}
            stable_fields = stable.get('fields') or {}

            def stable_value(name, default=None):
                row = stable_fields.get(name) or {}
                return row.get('value') if row.get('status') == 'CONFIRMED' else default

            def stable_mark(name):
                status = (stable_fields.get(name) or {}).get('status')
                return {'STALE': '（过期）', 'CONFLICT': '（冲突）',
                        'CANDIDATE': '（待确认）', 'UNKNOWN': '（未识别）'}.get(status, '')
            seat = ((own_seat-1+offsets[role])%4+1) if own_seat else None
            title = f'{seat} 号位' if seat else role_names[role]
            general = (stable_value('general') or player.get('general_name')
                       or observed.get('general_name')
                       or player.get('general_id') or observed.get('general_id'))
            if role=='SELF':
                general = general or frame.get('own_general')
            general,previous_name=self._seat_display.update(pid,'general',general,now)
            dead=stable_value('alive') is False or player.get('alive') is False
            raw_player=(frame.get('board') or {}).get(role) or {}
            if dead:
                self._seat_display.remove_zones(pid)
                equipment,judgment=[],[]
            else:
                observed_gear=player.get('equipment')
                if observed_gear is None:
                    observed_gear=raw_player.get('equipment')
                stable_gear=stable_value('equipment')
                equipment=(stable_gear if stable_gear is not None
                           else self._seat_display.update(pid,'equipment',observed_gear,now)[0])
                observed_judge=player.get('judge_zone')
                if observed_judge is None:
                    observed_judge=raw_player.get('judge_zone')
                stable_judge=stable_value('judge_zone')
                judgment=(stable_judge if stable_judge is not None
                          else self._seat_display.update(pid,'judge_zone',observed_judge,now)[0])
                flow_zone=frame.get('card_flow') or {}
                for field_name, bucket in (('equipment', 'equipment'),
                                           ('judge_zone', 'judge')):
                    inferred=[item for item in (flow_zone.get(bucket) or {}).get(role, ())
                              if item.get('state') == 'INFERRED' and item.get('name')]
                    if not inferred:
                        continue
                    if field_name == 'equipment':
                        merged=list(equipment or ())
                        have={item.get('name') for item in merged if isinstance(item,dict)}
                    else:
                        merged=list(judgment or ())
                        have={item.get('name') for item in merged if isinstance(item,dict)}
                    for item in inferred:
                        if item.get('name') in have:
                            continue
                        merged.append({'name':item.get('name'),'suit':item.get('suit'),
                                       'rank':item.get('rank'),'slot':item.get('slot'),
                                       'inferred':True})
                        have.add(item.get('name'))
                    if field_name == 'equipment':
                        equipment=merged
                    else:
                        judgment=merged
                clue_gear=(frame.get('situation_equipment') or {}).get(role) or {}
                if clue_gear:
                    merged=list(equipment or ())
                    held={item.get('slot') for item in merged if isinstance(item,dict)}
                    for slot, entry in clue_gear.items():
                        if slot in held:
                            existing=next((item for item in merged
                                           if isinstance(item,dict)
                                           and item.get('slot')==slot),None)
                            if existing is not None and existing.get('name')==entry.get('name'):
                                if not existing.get('suit'):
                                    existing['suit']=entry.get('suit')
                                if existing.get('rank') is None:
                                    existing['rank']=entry.get('rank')
                            continue
                        merged.append({**entry,'slot':slot,'inferred':True})
                    equipment=merged
                if raw_player.get('judge_unknown'):
                    judgment=[*(judgment or []),{'unknown':True}]
            relationship, color = REL.get(player.get('relationship'),('未知',MUTED))
            header = f"{title} · {(general or '武将未知').rsplit('/',1)[-1]}{stable_mark('general')}"
            if timing.get('current_turn_player')==pid and not dead:
                header='▶ '+header
            if previous_name:
                header+=' · 最近识别'
            if dead:
                header+=' · 阵亡'
                color=MUTED
            hp = stable_value('hp', player.get('hp'))
            maximum = stable_value('max_hp')
            if maximum is None:
                maximum = observed.get('max_hp')
            if role=='SELF' and maximum is None:
                maximum = frame.get('own_max_hp')
            hp_text = f"{hp if hp is not None else '?'}/{maximum if maximum is not None else '?'}{stable_mark('hp')}"
            if role=='SELF':
                flow_hand=frame.get('flow_hand')
                cards=(flow_hand if flow_hand is not None else frame.get('hand', []))
            else:
                cards=observed.get('known_hand', [])
            count = stable_value('hand_count')
            if count is None:
                count = observed.get('hand_count')
            if role=='SELF':
                badge=frame.get('own_hand_count_badge')
                if badge is not None:
                    count=badge
                elif frame.get('hand_complete'):
                    count=len(cards)
            count_text = f"手牌 {count if count is not None else '?'}{stable_mark('hand_count')}"
            cards = [dict(card) for card in cards]
            armor = stable_value('armor')
            if armor is None:
                armor = player.get('armor')
            armor_text = '?' if armor is None or f'{pid}.armor' in issues else str(armor)
            marks = stable_value('marks')
            if marks is None:
                marks = player.get('marks')
            marking = '、'.join(f'{key}×{value}' for key,value in marks.items()) if marks else ('未知' if f'{pid}.marks' in issues or marks is None else '无')
            gear = (f"护甲 {armor_text}{stable_mark('armor')} · 装备 {gear_slots(equipment)}{stable_mark('equipment')}\n"
                    f"判定 {zone(judgment, 'judge_zone')}{stable_mark('judge_zone')} · 标记 {marking}{stable_mark('marks')}")
            virtual=player.get('virtual_equipment') or []
            skill_labels=player.get('skill_labels') or []
            special=[]
            if virtual:
                special.append('虚拟装备 '+names(virtual))
            if skill_labels:
                special.append('技能状态 '+'、'.join(f"{row['skill']}：{row['card']}" for row in skill_labels))
            if role=='SELF':
                previews=frame.get('equipped_previews') or []
                if previews:
                    special.append('已装备预览 '+names(previews))
                conversion=frame.get('conversion_observation')
                if isinstance(conversion, dict) and conversion:
                    material=(conversion.get('material_name') or conversion.get('material')
                              or conversion.get('card') or conversion.get('from') or '?')
                    result=(conversion.get('result_name') or conversion.get('result')
                            or conversion.get('as_card') or conversion.get('to') or '?')
                    special.append(f"转化提示 {material} → {result}")
            special_text=' · '.join(special)
            gear += '\n虚拟/技能 ' + (special_text or '无')
            hand_text = ' '.join(
                f"{SUIT.get(card.get('suit'),'')}{card.get('rank') or ''}{card.get('name') or '未读准'}"
                for card in cards) or ('无' if count == 0 else '明细未知')
            sections = (
                ('武将', (general or '未知').rsplit('/',1)[-1]),
                ('体力 / 阵营', f"{hp if hp is not None else '?'} / {maximum or '?'} · {relationship}"),
                ('护甲', armor_text),
                ('装备区', gear_slots(equipment)),
                ('虚拟装备 / 技能状态', '；'.join(special) or '无已识别条目'),
                ('判定区', zone(judgment, 'judge_zone')),
                ('标记', marking),
                (f"手牌 · {count if count is not None else '?'} 张", hand_text))
            rows.append({'order': seat or offsets[role]+1, 'title': header, 'color': color,
                         'hp': hp_text, 'count': count_text, 'cards': cards, 'gear': gear,
                         'pid': pid, 'sections': sections})
        rows.sort(key=lambda row: row['order'])
        if rows == self._roles_key:
            return
        previous_rows=self._roles_key or []
        self._roles_key = rows
        self.seat_rows = rows

        for index,(header, hp, count, hand, gear) in enumerate(self.seat_widgets):
            if index >= len(rows):
                header.configure(text='等待座位', fg=MUTED)
                hp.configure(text='', fg=MUTED)
                count.configure(text='')
                gear.configure(text='')
                hand.delete('all')
            else:
                row = rows[index]
                previous=previous_rows[index] if index<len(previous_rows) else {}
                if (row['title'],row['color'])!=(previous.get('title'),previous.get('color')):
                    header.configure(text=row['title'],fg=row['color'])
                if (row['hp'],row['color'])!=(previous.get('hp'),previous.get('color')):
                    hp.configure(text=row['hp'],fg=row['color'])
                if row['count']!=previous.get('count'):
                    count.configure(text=row['count'])
                if row['gear']!=previous.get('gear'):
                    gear.configure(text=row['gear'])
                if row['cards']!=previous.get('cards'):
                    self._draw_hand(hand,row['cards'])
        self._render_seat_detail()

    def _draw_hand(self, canvas, cards):
        """按游戏牌面视角绘制手牌，超出宽度可按住拖动查看。"""
        canvas.delete('all')
        height = int(canvas['height'])
        width = canvas.winfo_width() if canvas.winfo_width() > 10 else 620
        canvas.configure(scrollregion=(0,0,width,height))
        if not cards:
            canvas.create_text(6, height//2, anchor='w', text='明细未知', fill=MUTED,
                               font=('Microsoft YaHei UI', 9))
            return
        x, y = 6, 4
        card_w, card_h = 62, min(84, height - 10)
        for card in cards:
            suit = card.get('suit')
            symbol = SUIT.get(suit, '')
            rank = card.get('rank')
            name = card.get('name')
            selected = card.get('selected')
            ink = '#ff8a8a' if suit in ('heart','diamond') else '#dbe4ee'
            outline = CYAN if selected else '#33415a'
            canvas.create_rectangle(x, y, x + card_w, y + card_h, fill='#232e3f',
                                    outline=outline, width=2 if selected else 1)
            if name:
                canvas.create_text(x + 5, y + 3, anchor='nw',
                                   text=f'{symbol}{rank if rank is not None else ""}',
                                   fill=ink, font=('Microsoft YaHei UI', 10, 'bold'))
                canvas.create_text(x + card_w/2, y + card_h/2 + 9, text=name, fill=ink,
                                   width=card_w - 8, justify='center',
                                   font=('Microsoft YaHei UI', 9))
            else:
                canvas.create_text(x + 5, y + 3, anchor='nw', text='?', fill=YELLOW,
                                   font=('Microsoft YaHei UI', 10, 'bold'))
                canvas.create_text(x + card_w/2, y + card_h/2 + 9, text='未读准', fill=YELLOW,
                                   font=('Microsoft YaHei UI', 8))
            tag = {'RETAINED': '待确认', 'PENDING': '待确认',
                   'INFERRED': '推断'}.get(card.get('state'))
            if tag:
                canvas.create_text(x + card_w - 4, y + card_h - 6, anchor='se', text=tag,
                                   fill=YELLOW, font=('Microsoft YaHei UI', 7))
            x += card_w + 6
        total = x + 4
        canvas.configure(scrollregion=(0,0,max(total,width),height))
        if total > width:
            canvas.create_rectangle(width - 18, 0, width, height, fill=CARD, outline='')
            canvas.create_text(width - 7, height/2, text='›', fill=MUTED,
                               font=('Microsoft YaHei UI', 13, 'bold'))

    def _update_situation(self, frame):
        """局势：几号位对几号位做了什么、展示了什么牌。"""
        data = frame.get('situation') or {}
        rows = list(data.get('rows') or ())
        header = data.get('header') or '等待回合信息'
        revision = data.get('revision') or 0
        if self.situation_head.cget('text') != header:
            self.situation_head.configure(text=header)
        tree = self.situation_tree
        last = self._situation_last_seq
        first = rows[0].get('sequence') if rows else None
        reset = (last is None or revision < self._situation_revision
                 or (not rows and tree.get_children())
                 or (rows and rows[-1].get('sequence') is not None
                     and rows[-1]['sequence'] < last))
        if reset:
            tree.delete(*tree.get_children())
            self._situation_last_seq = None
            self._situation_revision = revision
            if not rows:
                tree.insert('', 'end', values=('', '等待场上动作…'))
                return
            fresh = rows
        else:
            self._situation_revision = revision
            if not rows or first is None or (last is not None and first > last + 1):
                tree.delete(*tree.get_children())
                fresh = rows
            else:
                fresh = [row for row in rows
                         if (row.get('sequence') or 0) > (last or 0)]
                if not fresh:
                    return
        for row in fresh:
            tree.insert('', 'end', values=(row.get('time') or '',
                                           row.get('text') or ''),
                        tags=(row.get('tone') or 'ACTION',))
            self._situation_last_seq = row.get('sequence')
        children = tree.get_children()
        while len(children) > 240:
            tree.delete(children[0])
            children = tree.get_children()
        if children:
            tree.see(children[-1])

    def _update_flow(self, frame):
        """展示『牌流』：每张实体牌的去向依据与置信度。"""
        flow = frame.get('card_flow') or {}
        rows = list(flow.get('transitions') or ())
        pending = list(flow.get('pending') or ())
        key = (len(rows), rows[-1].get('sequence') if rows else None,
               len(pending), pending[-1].get('frame') if pending else None)
        if key == self._flow_key:
            return
        self._flow_key = key
        tree = self.flow_tree
        tree.delete(*tree.get_children())
        zone_zh = {'HAND': '手牌', 'EQUIPMENT': '装备区', 'JUDGE': '判定区',
                   'DISCARD': '弃牌堆', 'DRAW': '牌堆', 'PROCESSING': '处理区',
                   'PENDING': '待确认', 'UNKNOWN': '未知'}
        state_zh = {'CONFIRMED': '识别', 'INFERRED': '推断', 'RETAINED': '待确认',
                    'PENDING': '待确认', 'UNKNOWN': '未知'}
        if not rows and not pending:
            tree.insert('', 'end', values=('', '等待牌流线索', '', '', '', '', ''))
            return
        for row in rows[-60:]:
            card = row.get('card') or {}
            rank = card.get('rank')
            tree.insert('', 'end', values=(
                f"#{row.get('frame') or ''}", card.get('name') or '?',
                f"{SUIT.get(card.get('suit'), '?')}{rank if rank is not None else ''}",
                zone_zh.get(row.get('from'), row.get('from') or '?'),
                zone_zh.get(row.get('to'), row.get('to') or '?'),
                row.get('clue') or '', state_zh.get(row.get('state'), row.get('state') or '')))
        for row in pending[-12:]:
            rank = row.get('rank')
            tree.insert('', 'end', values=(
                f"#{row.get('frame') or ''}", row.get('name') or '?',
                f"{SUIT.get(row.get('suit'), '?')}{rank if rank is not None else ''}",
                zone_zh.get(row.get('from'), row.get('from') or '?'), '待确认',
                row.get('clue') or '', '待确认'))

    def _update_match(self, snapshot, frame):
        data = frame.get('match_timeline') or {}
        key = (snapshot.get('hwnd'), data.get('revision'))
        if key != self._match_key:
            self._match_key = key
            self._event_cursor = 0
            self._count_key = None
            self.history_tree.delete(*self.history_tree.get_children())
            self.history_tree.insert('', 'end', iid='empty', values=('', '等待观测', '', ''))
        self._update_counts(frame)
        events = [event for event in data.get('events', ()) if event['sequence']>self._event_cursor]
        if not events:
            return
        follow = self.history_tree.yview()[1]>=.99
        if self.history_tree.exists('empty'):
            self.history_tree.delete('empty')
        for event in events:
            card = f"{SUIT.get(event['suit'],'')}{event['rank'] or ''} {event['name']}".strip()
            label = '公开亮牌' if event['kind']=='PUBLIC_APPEARANCE' else '自身材料离手'
            self.history_tree.insert('', 'end', values=(self._clock(event['time']),label,card,
                                                        event.get('target') or '—'))
        for item in self.history_tree.get_children()[:-300]:
            self.history_tree.delete(item)
        if follow:
            self.history_tree.yview_moveto(1)
        self._event_cursor = events[-1]['sequence']

    def _update_counts(self, frame):
        """记牌器：优先用实体牌台账，没有台账时才退回公开亮牌次数。"""
        inventory = frame.get('card_inventory') or {}
        rows = inventory.get('rows') or ()
        if rows:
            key = tuple((row['name'], row['total'], row['unseen'], row['discard'],
                         row['processing'], row['known'], row['skill'])
                        for row in rows)
        else:
            counts = (frame.get('match_timeline') or {}).get('counts') or ()
            key = ('timeline',) + tuple((row['name'], row['suit'], row['total'])
                                        for row in counts)
        if key == getattr(self, '_count_key', None):
            return
        self._count_key = key
        self.count_tree.delete(*self.count_tree.get_children())
        if rows:
            for row in rows:
                self.count_tree.insert('', 'end', values=(
                    row['name'], row['total'], row['unseen'], row['discard'],
                    row['processing'], row['known'], row.get('skill_note') or ''))
            self.count_tag.configure(text=f"同步台账 · {inventory.get('total', 0)} 张")
            return
        counts = (frame.get('match_timeline') or {}).get('counts') or ()
        if not counts:
            self.count_tree.insert('', 'end', values=('等待台账', '', '', '', '', '', ''))
            return
        for row in counts:
            self.count_tree.insert('', 'end', values=(
                row['name'], '', '', '', '', '', '公开亮牌计数'))
        self.count_tag.configure(text=f"公开牌 · 共 {sum(row['total'] for row in counts)} 次")

    # ---- event timeline -------------------------------------------------
    def _poll_events(self):
        if not self.runner:
            return
        path = Path(self.runner.output) / 'inputs.jsonl'
        if not path.exists():
            return
        try:
            size = path.stat().st_size
            if size < self.ops_offset:
                self.ops_offset = 0
            with path.open('rb') as stream:
                stream.seek(self.ops_offset)
                data = stream.read()
                self.ops_offset = stream.tell()
        except OSError:
            return
        for line in data.decode('utf-8', errors='replace').splitlines():
            try:
                self._add_event(json.loads(line))
            except json.JSONDecodeError:
                continue

    def _add_event(self, row):
        kind = row.get('kind') or ''
        plan = row.get('plan') or {}
        receipt = row.get('receipt') or {}
        stamp = self._clock(row.get('time'))
        step = ''
        point = ''
        result = ''
        tag = 'muted'
        if kind in ('AUTO_CLICK', 'SINGLE_CLICK', 'MANUAL_CLICK'):
            op = {'AUTO_CLICK': '自动点击', 'SINGLE_CLICK': '单步点击',
                  'MANUAL_CLICK': '手动点击'}[kind]
            step = STEP_ZH.get(plan.get('step'), plan.get('step') or '')
            x = receipt.get('client_x', row.get('x'))
            y = receipt.get('client_y', row.get('y'))
            point = f'({x},{y})' if x is not None and y is not None else ''
            result = plan.get('reason_zh') or '点击已发送'
            tag = 'wait'
        elif kind == 'EFFECT_VERIFICATION':
            op = '效果确认'
            step = EXPECT_ZH.get(row.get('expect'), row.get('expect') or '')
            result = ('已由下一帧确认' if row.get('verified') else '未观察到变化') + \
                     f" · {row.get('elapsed_ms', '?')} ms"
            tag = 'ok' if row.get('verified') else 'bad'
        elif kind in ('CLICK_REFUSED', 'MANUAL_REFUSED'):
            op = '点击拒绝'
            code = row.get('reason_code') or 'UNKNOWN'
            result = f'[{code}] {row.get("reason") or ""}'
            tag = 'bad'
        elif kind == 'ERROR':
            op = '错误'
            seq = row.get('sequence')
            result = (f'#{seq} ' if seq is not None else '') + (row.get('reason') or '')
            tag = 'bad'
        elif kind == 'CLICK_BUDGET_REACHED':
            op = '点击上限'
            result = f"已点击 {row.get('clicks', '?')} 次"
            tag = 'bad'
        else:
            op = kind or '事件'
            result = json.dumps({k: v for k, v in row.items() if k not in ('time', 'kind')},
                                ensure_ascii=False)[:160]
        self.ops_tree.insert('', 'end', values=(stamp, op, step, point, result), tags=(tag,))
        self.ops_rows += 1
        if self.ops_rows > 300:
            first = self.ops_tree.get_children()[0]
            self.ops_tree.delete(first)
            self.ops_rows -= 1
        self.ops_tree.see(self.ops_tree.get_children()[-1])

    def _add_ui(self, op, result):
        stamp = datetime.now().strftime('%H:%M:%S')
        self.ops_tree.insert('', 'end', values=(stamp, op, '', '', result), tags=('muted',))
        self.ops_rows += 1
        self.ops_tree.see(self.ops_tree.get_children()[-1])
        self.status_note.configure(text=result)

    def _clock(self, value):
        if not value:
            return datetime.now().strftime('%H:%M:%S')
        try:
            return datetime.fromisoformat(value).strftime('%H:%M:%S')
        except ValueError:
            return str(value)[-13:]

    def note(self, text):
        self.status_note.configure(text=text)

    def close(self):
        if self.runner:
            self.runner.stop()
        self.root.destroy()


def main():
    import argparse

    parser = argparse.ArgumentParser()
    parser.add_argument('--auto-draft', action='store_true', help='自动开人机房并运行选将，入局后仅识别')
    parser.add_argument('--hand-only', action='store_true', help='只校验手牌框，不发送操作')
    parser.add_argument('--world-replay', type=Path, help='经过摘要校验的完整本地世界回放')
    parser.add_argument('--timing-only', action='store_true', help='只观察轮次、回合、阶段和响应窗口')
    parser.add_argument('--ui-fallback', action='store_true',
                        help='世界未就绪时回退 UI 计划（实验，默认关闭；自动点击仍需单独开启）')
    parser.add_argument('--save-frames', choices=('periodic', 'all', 'match', 'off'),
                        default='periodic',
                        help='画面保存策略：periodic=稀疏(默认，每60帧+点击前)；'
                             'all=连续帧(受上限保护)；match=识别到开局后连续录制、结算停止；off=不保存')
    parser.add_argument('--max-saved-frames', type=int, default=3000,
                        help='--save-frames all 时单会话最多保存的帧数（默认 3000）')
    parser.add_argument('--ai-suggestions', type=Path, default=None,
                        help='AI 建议 jsonl 路径（默认 <会话输出目录>/AI建议.jsonl）')
    parser.add_argument('--auto-click', action='store_true',
                        help='启动后自动开启点击（无人值守验收用；默认关闭，需用户显式指定）')
    parser.add_argument('--max-clicks', type=int, default=100,
                        help='--auto-click 时的点击上限（默认 100）')
    parser.add_argument('--auto-start', action='store_true',
                        help='启动后自动开始只读识别（不发送点击），用于边打边录日志')
    args = parser.parse_args()
    root = tk.Tk()
    console = LiveConsole(root, hand_only=args.hand_only, world_replay=args.world_replay,
                          timing_only=args.timing_only, ui_fallback=args.ui_fallback,
                          frame_policy=args.save_frames,
                          max_saved_frames=args.max_saved_frames,
                          ai_suggestions=args.ai_suggestions)
    root.protocol('WM_DELETE_WINDOW', console.close)
    width = root.winfo_screenwidth()-40
    height = min(root.winfo_screenheight()-100, max(console.preview_size[1] + 164, 760))
    x = max(0, root.winfo_screenwidth() - width - 20)
    root.geometry(f'{width}x{height}+{x}+20')
    def start_console():
        console.auto_lock()
        if args.auto_start and not args.auto_click:
            # 窗口可能晚于程序打开：持续刷新并自动锁定，锁定后自动开始录制
            console.enable_auto_lock_loop()
        if (args.auto_start and not args.auto_click and console.runner is not None
                and not console.runner.running):
            console.runner.start()
        if args.auto_draft and not (args.hand_only or args.timing_only) and console.runner is not None:
            console.runner.draft_only = True
            console.one_click_auto()
        if args.auto_click and not (args.hand_only or args.timing_only):
            console.max_clicks.set(str(args.max_clicks))
            console._auto_click_requested = True
            console.one_click_auto()

    root.after(500, start_console)
    root.mainloop()


if __name__ == '__main__':
    main()
