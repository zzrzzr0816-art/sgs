# -*- coding: utf-8 -*-
"""三国杀 2v2 对局模拟启动器。

纯本地规则引擎；本地算法不联网、不耗 API 额度（LLM 策略除外，显式选择才调 API）。

- 手动选将（EXECUTABLE 武将；新增/修改武将后点"刷新武将"）
- 算法可导入：把 .py 放进 D:\\sgs\\simulator\\policies\\ 点"刷新算法"即出现
- LLM 模型策略：设好 SGS_AI_API_KEY / SGS_AI_BASE_URL / SGS_AI_MODEL 环境变量后可选
- 详细日志：阶段头全员状态、每步动作、伤害/体力/阵亡事件、手牌装备增减
- 牌带花色点数与实体编号（如 雷杀♠7 #42-3），对应 golden.card_42.copy_03，
  同名牌可由实体号区分、全程流转可溯源
- 战报自动保存到 D:\\sgs\\对局记录\\GUI对局_时间戳.md

无界面自测：
    python sim_gui.py --headless --a fast_focus --b play_policy
"""
import argparse
import importlib
import json
import queue
import re
import sys
import threading
import time
import tempfile
import importlib.util
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]            # D:\sgs
WINRATE = ROOT / '实验' / 'winrate'
POLICY_DIR = Path(__file__).resolve().parent / 'policies'
for _p in (str(ROOT), str(WINRATE)):
    if _p not in sys.path:
        sys.path.insert(0, _p)

from 世界模型 import GameWorld                     # noqa: E402
from 决策引擎.offline_guard import no_network  # noqa: E402
from 决策引擎.play_policy import choose_action  # noqa: E402  降级用
from selfplay import build as build_builtin           # noqa: E402  内置策略集
from 模拟器.replay import ReplayTrace, action_category
from 模拟器.imports import import_policy, import_character, imported_characters, prepare_model_root

TEAM_SEATS = ((0, 3), (1, 2))      # P1/P4 = 队伍A, P2/P3 = 队伍B
JI_DEFAULT_LINEUP=('极/武/极关羽','极/武/极马超','极/才/极蔡文姬','极/智/极郭嘉')


def validate_active_lineup(lineup,allow_any_package=False):
    if len(lineup)!=4:
        raise ValueError('阵容必须是四名角色。')
    if not allow_any_package and any(not tid.startswith('极/') for tid in lineup):
        raise ValueError('当前策略测试仅开放极系列；标将及其他系列已封存，源码与历史记录仍保留。'
                         '若要验证其他系列已安装角色的规则结算，请显式加 --allow-any-package。')

PHASE_CN = {'PREPARE': '准备', 'JUDGE': '判定', 'DRAW': '摸牌',
            'PLAY': '出牌', 'DISCARD': '弃牌', 'FINISH': '结束'}
SUIT_CN = {'spade': '♠', 'heart': '♥', 'club': '♣', 'diamond': '♦'}
NATURE_CN = {'THUNDER': '雷', 'NORMAL': '普通', 'FIRE': '火'}
ALGO_NAMES = {
    'play_policy': 'play_policy（启发式）',
    'fast_focus': 'fast_focus（快速聚焦，现生产默认）',
    'resource': 'resource（资源搜索）',
    'maximum': 'maximum（满宽增益搜索）',
    'random': 'random（随机基线）',
    'keep': 'keep（只留牌不出牌）',
}


def load_characters():
    idx = json.loads((ROOT / '武将建模' / '角色索引.json').read_text(encoding='utf8'))
    found = {r['template_id']:r['name'] for r in idx['characters'] if r['execution_status']=='EXECUTABLE' and r['template_id'].startswith('极/')}
    for tid in imported_characters():
        if tid.startswith('极/'):found[tid] = tid.split('/')[-1]+'（导入）'
    # Include package and category so ordinary/谋 versions cannot collide.
    return [(name+' · '+tid,tid) for tid,name in found.items()]


def load_plugins():
    """扫描 policies/ 目录，返回 {显示名: build函数}。"""
    found = {}
    if not POLICY_DIR.exists():
        return found
    if str(POLICY_DIR) not in sys.path:
        sys.path.insert(0, str(POLICY_DIR))
    for f in sorted(POLICY_DIR.glob('*.py')):
        if f.name.startswith('_'):
            continue
        try:
            # Load by file path, avoiding name collisions with installed modules.
            spec = importlib.util.spec_from_file_location('sgs_policy_'+f.stem, f)
            mod = importlib.util.module_from_spec(spec)
            sys.modules[spec.name]=mod
            exec(compile(f.read_text(encoding='utf-8-sig'),str(f),'exec'),mod.__dict__)
            builder = getattr(mod, 'build', None)
            label = getattr(mod, 'NAME', None) or f.stem
            if callable(builder):
                found['📥 ' + str(label)] = builder
        except Exception as exc:                       # noqa: BLE001
            def _fail(e=exc):
                raise e
            found['✗ ' + f.stem + f'（加载失败: {type(exc).__name__}）'] = _fail
    return found


# ---------- 牌显示：花色 + 点数 + 实体短码（溯源） ----------
def card_tag(world, uid):
    """桃♥6 —— 牌名+花色+点数。"""
    c = world.cards.get(uid) if uid is not None else None
    if c is None:
        return str(uid)
    s = SUIT_CN.get(getattr(c, 'printed_suit', None), '')
    return f"{c.printed_name}{s}{c.printed_rank}"


def card_ref(world, uid):
    """桃♥6 #4-5 —— 加实体短码，golden.card_04.copy_05 的缩写，可溯源。"""
    tag = card_tag(world, uid)
    m = re.match(r'golden\.card_(\d+)\.copy_(\d+)', str(uid or ''))
    if m:
        return f'{tag} #{m[1]}-{m[2]}'
    return tag


class MatchRunner:
    """驱动一局/多局对局，把详细日志通过 emit(line) 发出。"""

    def __init__(self, emit, stop_event, record_emit=None, model_root=None):
        self.emit = emit
        self.stop = stop_event
        self.lines = []
        self.plugin_builders = {}
        self.trace = ReplayTrace(record_emit)
        self.model_root = model_root

    def L(self, s, **extra):
        self.emit(s)
        self.lines.append(s)
        return self.trace.log(s, **extra)

    # ---------- 渲染 ----------
    def status_line(self, world, names):
        parts = []
        for pid in world.seat_order:
            p = world.players[pid]
            hand = world.cards_in(pid, '手牌')
            equips = world.cards_in(pid, '装备区的牌')
            judges = world.cards_in(pid, '判定区的牌')
            bits = [f"{pid}{names[pid]} HP{p.hp}/{p.max_hp} 手牌{len(hand)}"]
            if equips:
                bits.append('装:' + ','.join(card_tag(world, u) for u in equips))
            if judges:
                bits.append('判:' + ','.join(card_tag(world, u) for u in judges))
            if not p.alive:
                bits.append('阵亡')
            parts.append(' | '.join(bits))
        return '  ' + '  ‖  '.join(parts)

    def fmt_action(self, world, action, names=None):
        names = names or {}
        t = action.get('type', '?')
        op = action.get('operation', '')
        p = action.get('parameters', {}) or {}

        def tgt_str(tg):
            tg = tg if isinstance(tg, list) else [tg]
            return ','.join(f'{x}{names.get(x, "")}' for x in tg) if tg else ''

        if t == 'USE_CARD':
            s = f"使用【{card_ref(world, p.get('uid'))}】"
            tg = tgt_str(p.get('targets'))
            return s + (f' → {tg}' if tg else '')
        if t == 'RESPOND':
            return f"响应出牌【{card_ref(world, p.get('uid'))}】" if p.get('uid') else '响应出牌'
        if t in ('USE_SKILL_CARD','ACTIVATE_SKILL'):
            sid=p.get('skill','')
            skill=next((s['name'] for template in world.templates.values() for s in template['skills'] if s['skill_id']==sid),sid)
            materials=p.get('cards') or []
            faces='、'.join(card_ref(world,c) if isinstance(c,str) else json.dumps(c,ensure_ascii=False) for c in materials)
            targets=tgt_str(p.get('targets') or p.get('target')) if (p.get('targets') or p.get('target')) else ''
            output=p.get('name')
            return f'发动技能【{skill}】'+(f' 转化为【{output}】' if output else '')+(f' 材料：{faces}' if faces else '')+(f' → {targets}' if targets else '')
        if t=='DISCARD':
            return '弃牌：'+'、'.join(card_ref(world,c) for c in p.get('cards',[]) if isinstance(c,str))
        if t in ('CHOOSE','SELECT_CARD','USE_EQUIPMENT','REVEAL_CARD','PAY_COST'):
            label={'CHOOSE':'技能/效果选择','SELECT_CARD':'选择效果牌','USE_EQUIPMENT':'装备效果选择','REVEAL_CARD':'展示手牌','PAY_COST':'支付费用'}[t]
            return label+' '+json.dumps(p,ensure_ascii=False)
        if t == 'ADVANCE_PHASE':
            if op == 'start_phase':
                return f"进入{PHASE_CN.get(p.get('phase'), p.get('phase', '?'))}阶段"
            return '结束当前阶段'
        if t == 'PASS':
            return '不响应' if p.get('window_id') else '跳过'
        if t == 'RESCUE':
            return f"求桃救援【{card_ref(world, p.get('uid'))}】→ {p.get('target', '')}"
        if t == 'START_MATCH':
            return '开局发牌'
        if t == 'START_TURN':
            pl = p.get('player', '')
            return f"{pl}{names.get(pl, '')} 回合开始"
        if t == 'END_PLAY_PHASE':
            return '结束出牌阶段'
        if t == 'END_TURN':
            return '结束回合'
        if t == 'CONTINUE':
            return '继续'
        extra = json.dumps(p, ensure_ascii=False)
        if len(extra) > 80:
            extra = extra[:80] + '…'
        return (t + (' ' + extra if p else '')).strip()

    def fmt_event(self, e, names):
        t = e.event_type
        p = e.payload or {}
        who = lambda x: f"{x}{names.get(x, '')}" if x else '?'          # noqa: E731
        if t in ('CARD_MOVE', 'DRAW', 'PHASE_START', 'PHASE_END',
                 'MATCH_START', 'TURN_START', 'TURN_END', 'TARGET',
                 'WINE_STATE', 'COUNTER', 'EQUIP', 'RESPONSE_WINDOW',
                 'CARD_USE', 'CARD_PLAY', 'CARD_RESPONSE'):
            return None
        if t == 'DAMAGE':
            if p.get('history_only'):return f"伤害历史：{who(e.source)} 视为对 {who(e.target)} 造成过 {p['final_amount']} 点伤害（不扣体力、不触发伤害事件）"
            amt = p.get('final_amount', p.get('amount'))
            nat = NATURE_CN.get(p.get('nature'), p.get('nature') or '')
            s = f"💥 {who(e.source)} → {who(e.target)} 受到 {amt} 点{nat}伤害"
            if getattr(e, 'skill', None):
                s += f"（技能:{e.skill}）"
            return s
        if t == 'HP_CHANGE':
            d = p.get('actual_delta')
            return f"❤ {who(e.target)} 体力 {d:+d}" if d is not None else f"❤ {who(e.target)} 体力变化"
        if t == 'JUDGMENT':
            return f"🎲 {who(e.source)} 判定【{p.get('name') or '?'}】"
        if t == 'SHUFFLE':
            return '🔀 牌堆洗牌'
        if t == 'RECOVER':
            return f"➕ {who(e.target)} 回复 {p.get('amount')} 点体力"
        if t == 'DEATH':
            return f"☠ {who(e.target)} 阵亡"
        extra = {k: v for k, v in p.items() if k in ('name', 'count', 'amount', 'reason') and v is not None}
        s = f"{t}"
        if extra:
            s += ' ' + json.dumps(extra, ensure_ascii=False)
        if e.source:
            s += f"（{who(e.source)}）"
        return s

    # ---------- 主循环 ----------
    def play(self, lineup, algos, seed, games, algo_display=None):
        algo_display = algo_display or {}
        self.L('溯源说明：牌显示为 名字花色点数 #牌号-实体号，'
               '对应标准牌堆 golden.card_牌号.copy_实体号；'
               '同名实体牌全程流转可由实体号追踪。')
        if len(algos) not in (2,4):
            raise ValueError('算法配置应为2个队伍算法或4个角色算法')
        self.L('算法配置：'+', '.join(algo_display.get(a,a) for a in algos))
        for g in range(games):
            if self.stop.is_set():
                self.L('⛔ 已手动停止')
                break
            try:
                with no_network():
                    self.play_one(lineup, algos, seed + g, g + 1)
            except Exception as exc:                       # noqa: BLE001
                self.L(f'❌ 对局异常中止：{type(exc).__name__}: {exc}')
        self.L('\n════════ 全部对局结束 ════════')

    def play_one(self, lineup, algos, seed, game_no):
        def build(name):
            if name in ALGO_NAMES:
                kw = {'decision_ms': 1000}
                if name == 'random':
                    kw['seed'] = seed
                return build_builtin(name, **kw)
            b = self.plugin_builders.get(name)
            if b is None:
                raise ValueError(f'未知算法：{name}')
            policy=b()
            if not callable(getattr(policy,'choose',None)) or not isinstance(getattr(policy,'name',None),str):
                raise ValueError('导入算法 build() 必须返回提供 name 和 choose(world, player, actions) 的策略对象')
            return policy

        names = {'P%d' % (i + 1): lineup[i].split('/')[-1] for i in range(4)}
        world = GameWorld(list(lineup), seed=seed, model_root=self.model_root)
        self.trace.frame(world,names,game_no)
        self.L('')
        self.L(f'════════ 第 {game_no} 局（seed={seed}）════════')
        self.L(f'阵容：P1 {names["P1"]} ＋ P4 {names["P4"]}（队伍A）  vs  '
               f'P2 {names["P2"]} ＋ P3 {names["P3"]}（队伍B）')

        pol_by_seat = {}
        for seat in range(4):
            key = algos[seat] if len(algos)==4 else algos[0 if seat in (0,3) else 1]
            pol_by_seat[f'P{seat+1}'] = build(key)

        started = time.perf_counter()
        errors = []
        degraded = {}
        with no_network():
            prev_hand = {p: set(world.cards_in(p, '手牌')) for p in world.seat_order}
            prev_equip = {p: set(world.cards_in(p, '装备区的牌')) for p in world.seat_order}
            last_key = None
            steps = 0
            while not world.match_state['ended'] and steps < 4000:
                if self.stop.is_set():
                    self.L('⛔ 已手动停止')
                    return
                chosen = None
                decision = None
                legal_ms=0
                for pid in world.seat_order:
                    legal_started=time.perf_counter()
                    actions = world.legal_actions(pid)
                    legal_ms+=(time.perf_counter()-legal_started)*1000
                    if not actions:
                        continue
                    key = (world.turn_state['number'], world.turn_state['actor'], world.phase_state['phase'])
                    if key != last_key:
                        last_key = key
                        ph = world.phase_state['phase'] or ''
                        ph = PHASE_CN.get(ph, ph) if ph else '过渡'
                        self.L(f'\n── 回合{world.turn_state["number"]} · {ph} · '
                               f'回合所属 {world.turn_state["actor"] or "未开始"} ──')
                        self.L(self.status_line(world, names))
                    choice_started=time.perf_counter()
                    if len(actions) == 1:
                        action, driver = actions[0], '唯一合法'
                    else:
                        try:
                            action, decision = pol_by_seat[pid].choose(world, pid, actions)
                            if action not in actions:
                                raise ValueError('算法返回的动作不在世界模型合法动作列表中')
                            driver = pol_by_seat[pid].name
                        except Exception as exc:            # noqa: BLE001
                            # 搜索未完成/超时 → 降级启发式，保证对局继续
                            try:
                                obs = world.observe(pid)
                                action, _ = choose_action(obs, actions)
                                driver = pol_by_seat[pid].name + '→降级启发'
                                degraded[pid] = degraded.get(pid, 0) + 1
                            except Exception:                # noqa: BLE001
                                errors.append(f'{pid}: {exc}')
                                chosen = None
                                break
                        chosen = (pid, action, driver)
                        break
                    chosen = (pid, action, driver)
                    break
                if chosen is None:
                    if errors:
                        self.L(f'❌ 策略出错，本局中止：{errors[-1]}')
                        break
                    raise RuntimeError(f'第{steps}步：非终局状态无合法动作')
                choice_ms=(time.perf_counter()-choice_started)*1000
                pid, action, driver = chosen
                n_ev = len(world.events)
                category = action_category(world,pid,action)
                before = len(self.trace.frames)-1
                record_id = self.L(f"  ▶ [{category}] {pid} {names[pid]}[{driver}] {self.fmt_action(world, action, names)}")
                step_started=time.perf_counter()
                world.step(action)
                timing=dict(legal_actions_ms=round(legal_ms,3),decision_ms=round(choice_ms,3),
                            settlement_ms=round((time.perf_counter()-step_started)*1000,3),
                            game_elapsed_ms=round((time.perf_counter()-started)*1000,3))
                after = self.trace.frame(world, names, game_no)
                self.trace.bind_action(record_id,before,after,action,category,world.events[n_ev:],driver,decision=decision,timing=timing)
                steps += 1
                for e in world.events[n_ev:]:
                    if getattr(e, 'cancelled', False):
                        continue
                    try:
                        line = self.fmt_event(e, names)
                    except Exception:                        # noqa: BLE001
                        line = e.event_type
                    if line:
                        self.L('    · ' + line)
                for p in world.seat_order:
                    cur = set(world.cards_in(p, '手牌'))
                    plus = cur - prev_hand[p]
                    minus = prev_hand[p] - cur
                    if plus:
                        self.L(f"    · {p}{names[p]} 获得 {','.join(card_ref(world, u) for u in sorted(plus))}")
                    if minus:
                        self.L(f"    · {p}{names[p]} 失去 {','.join(card_ref(world, u) for u in sorted(minus))}")
                    prev_hand[p] = cur
                    ce = set(world.cards_in(p, '装备区的牌'))
                    on = ce - prev_equip[p]
                    if on:
                        self.L(f"    · {p}{names[p]} 装备 {','.join(card_ref(world, u) for u in sorted(on))}")
                    prev_equip[p] = ce
        elapsed = time.perf_counter() - started
        winner = world.match_state['winner']
        if winner is None:
            self.L(f'\n⏹ 本局未分胜负（步数 {steps}，回合 {world.turn_state["number"]}）')
        else:
            self.L(f'\n🏆 队伍{"A" if winner == 0 else "B"} 获胜！'
                   f'（P{TEAM_SEATS[winner][0]+1}{names["P%d" % (TEAM_SEATS[winner][0]+1)]} & '
                   f'P{TEAM_SEATS[winner][1]+1}{names["P%d" % (TEAM_SEATS[winner][1]+1)]}）')
        self.L(f'总计 {steps} 步 / {world.turn_state["number"]} 回合 / {elapsed:.1f} 秒')
        if degraded:
            self.L('搜索降级次数（搜索未完成→启发式接管）：'
                   + '，'.join(f'{k}{names.get(k, "")}:{v}' for k, v in degraded.items()))
        self.L('终局状态：' + self.status_line(world, names).strip())


# ------------------------- GUI -------------------------
def run_gui():
    import tkinter as tk
    from tkinter import ttk, messagebox, filedialog, scrolledtext
    import webbrowser
    root = tk.Tk()
    root.title('三国杀 · 世界模型算法模拟器')
    root.geometry('1460x920')
    root.minsize(1050,650)
    chars, plugins = load_characters(), load_plugins()
    q, stop_event = queue.Queue(), threading.Event()
    frames, records, rows = {}, {}, {}
    latest_replay = None
    selected_side = tk.StringVar(value='after')
    status = tk.StringVar(value=f'当前仅极系列：{len(chars)}名可执行。默认阵容为四名不同极将，点击记录查看动作前后的完整状态。')
    clock_text=tk.StringVar(value='本次运行：00:00.0 · 尚未开始')
    clock_started=None
    clock_running=False
    latest_timing=''
    outer=ttk.Frame(root,padding=12);outer.pack(fill='both',expand=True)
    ttk.Label(outer,text='世界模型负责合法性与结算，算法负责选择；全知观战状态用于回放。',font=('Microsoft YaHei UI',13,'bold')).pack(anchor='w')
    setup=ttk.Frame(outer);setup.pack(fill='x',pady=8)
    selectors=[]
    defaults=JI_DEFAULT_LINEUP
    def algorithm_values():return list(ALGO_NAMES.values())+list(plugins)
    def algorithm_keys():return {**{v:k for k,v in ALGO_NAMES.items()},**{v:v for v in plugins}}
    for i in range(4):
        team='A' if i in (0,3) else 'B'
        ttk.Label(setup,text=f'P{i+1} · 队伍{team}').grid(row=i,column=0,padx=6,pady=3,sticky='e')
        char=ttk.Combobox(setup,state='readonly',width=38,values=[n for n,t in chars])
        char.set(next((n for n,t in chars if t==defaults[i]),chars[0][0]))
        char.grid(row=i,column=1,sticky='ew',padx=6)
        ttk.Label(setup,text='出牌算法').grid(row=i,column=2,padx=6)
        algo=ttk.Combobox(setup,state='readonly',width=38,values=algorithm_values())
        trial=next((label for label in plugins if '联合试打搜索 v1' in label),ALGO_NAMES['play_policy'])
        algo.set(trial if team=='A' else ALGO_NAMES['play_policy']);algo.grid(row=i,column=3,sticky='ew',padx=6)
        selectors.append((char,algo))
    setup.columnconfigure(1,weight=1);setup.columnconfigure(3,weight=1)
    controls=ttk.Frame(outer);controls.pack(fill='x',pady=(0,8))
    seed_var,games_var=tk.StringVar(value='17'),tk.StringVar(value='1')
    ttk.Label(outer,textvariable=clock_text,font=('Microsoft YaHei UI',11,'bold')).pack(anchor='w',pady=4)
    ttk.Label(controls,text='种子').pack(side='left');ttk.Entry(controls,textvariable=seed_var,width=6).pack(side='left',padx=5)
    ttk.Label(controls,text='局数').pack(side='left');ttk.Entry(controls,textvariable=games_var,width=5).pack(side='left',padx=5)
    pane=ttk.Panedwindow(outer,orient='horizontal');pane.pack(fill='both',expand=True)
    left,right=ttk.Frame(pane),ttk.Frame(pane);pane.add(left,weight=4);pane.add(right,weight=6)
    ttk.Label(left,text='完整对局记录 · 点击查看该条对应状态').pack(anchor='w')
    tree=ttk.Treeview(left,columns=('step','kind','text'),show='headings',selectmode='browse')
    for key,title,width in [('step','记录',48),('kind','类别',90),('text','动作 / 事件',430)]:
        tree.heading(key,text=title);tree.column(key,width=width,stretch=key=='text')
    scroll=ttk.Scrollbar(left,orient='vertical',command=tree.yview);tree.configure(yscrollcommand=scroll.set)
    scroll.pack(side='right',fill='y');tree.pack(fill='both',expand=True)
    tree.tag_configure('response',foreground='#855b12');tree.tag_configure('action',foreground='#205e47')
    detail_controls=ttk.Frame(right);detail_controls.pack(fill='x',padx=(12,0))
    detail=scrolledtext.ScrolledText(right,wrap='word',font=('Microsoft YaHei UI',10),state='disabled');detail.pack(fill='both',expand=True,padx=(12,0))
    def put_detail(text):
        detail.configure(state='normal');detail.delete('1.0','end');detail.insert('1.0',text);detail.configure(state='disabled')
    def show_record(event=None):
        selection=tree.selection()
        if not selection:return
        rec=records.get(int(selection[0]))
        if not rec:return
        side=selected_side.get();fid=rec.get('before_id' if side=='before' else 'after_id',rec.get('state_id'))
        frame=frames.get(fid)
        if not frame:put_detail(rec['text']+'\n\n配置记录，尚未建立牌局状态。');return
        st=frame['state'];turn=st['turn_state'];lines=[rec['text'],'',f'第{frame["game_no"]}局 · 回合{turn["number"]} · 回合所属 {turn["actor"] or "未开始"} · {PHASE_CN.get(st["phase_state"]["phase"],st["phase_state"]["phase"]) or "过渡"}']
        lines+=['动作'+('前' if side=='before' and 'before_id' in rec else '结算后')+'状态；同一动作产生的事件共享结算后状态。','全知观战：显示全部具体手牌；不是给算法额外输入的观察。','']
        if rec.get('timing'):
            t=rec['timing'];lines.insert(2,f'耗时：合法动作 {t["legal_actions_ms"]:.1f} ms · 算法决策 {t["decision_ms"]:.1f} ms · 结算 {t["settlement_ms"]:.1f} ms · 本局累计 {t["game_elapsed_ms"]/1000:.1f} 秒')
        if st.get('_agent_pending'):lines.append('规则挂起待选择：以下是已提交角色状态，待选观察见完整状态 _agent_pending.frames。')
        for pid in st['seats']:
            player=st['players'][pid]
            lines += [f'━━ {pid} {player["name"]} / 队伍'+('A' if player['team']==0 else 'B')+' ━━',f'体力 {player["hp"]}/{player["max_hp"]} · 护甲 {player["armor"]} · '+('存活' if player['alive'] else '阵亡')+' · '+('正面' if player['face_up'] else '背面')+' · '+('横置' if player['chained'] else '未横置')]
            for zone,cards in player['zones'].items():
                label={'HAND':'手牌','EQUIPMENT':'装备','JUDGE':'判定区','SPECIAL_ZONE':'特殊区'}.get(zone,zone)
                faces=[f'{c["name"]}{SUIT_CN.get(c["suit"],"")}{c["rank"] or ""} ({c["uid"]})' for c in cards]
                lines.append(f'{label}（{len(cards)}）：'+('，'.join(faces) or '无'))
            lines+=['技能：'+'、'.join(skill['name'] for skill in player['skills']),'标记 / 技能状态：'+json.dumps(player['character'],ensure_ascii=False),'']
        lines += ['━━ 本条动作及事件 ━━',json.dumps({k:rec.get(k) for k in ('category','driver','action','decision','events')},ensure_ascii=False,indent=2),'','━━ 完整世界状态 ━━',json.dumps(st,ensure_ascii=False,indent=2)]
        put_detail('\n'.join(lines))
    for title,val in [('动作前','before'),('动作后','after')]:ttk.Radiobutton(detail_controls,text=title,variable=selected_side,value=val,command=show_record).pack(side='left',padx=6)
    tree.bind('<<TreeviewSelect>>',show_record)
    ttk.Label(outer,textvariable=status,wraplength=1350).pack(anchor='w',pady=(7,0))
    def refresh_chars():
        nonlocal chars
        chars=load_characters();values=[n for n,t in chars]
        for char,algo in selectors:
            old=char.get();char['values']=values;char.set(old if old in values else values[0])
        status.set(f'已刷新：{len(chars)} 个可执行角色。未实现的技能不会伪装为可用角色。')
    def refresh_algos():
        nonlocal plugins
        plugins=load_plugins();values=algorithm_values()
        for char,algo in selectors:
            old=algo.get();algo['values']=values;algo.set(old if old in values else ALGO_NAMES['play_policy'])
        status.set(f'已刷新：{len(ALGO_NAMES)} 个内置算法，{len(plugins)} 个导入算法。')
    def add_policy():
        path=filedialog.askopenfilename(title='导入出牌算法',filetypes=[('Python 算法','*.py')])
        if not path:return
        try:target=import_policy(path);refresh_algos();status.set(f'算法已导入：{target}。请在对应角色旁选择该算法。')
        except Exception as exc:messagebox.showerror('算法导入失败',str(exc))
    def add_character():
        path=filedialog.askopenfilename(title='导入可执行角色 Skill IR',filetypes=[('结构化角色','*.json')])
        if not path:return
        try:tid,target=import_character(path);refresh_chars();status.set(f'角色已导入并通过世界模型安装验证：{tid}。')
        except Exception as exc:messagebox.showerror('角色尚不能执行',f'{type(exc).__name__}: {exc}\n\n需使用已实现并可编译的 Skill IR；纯文字或未实现技能不能直接模拟。')
    def open_replay():
        if latest_replay:webbrowser.open(latest_replay.as_uri())
        else:messagebox.showinfo('尚无回放','请先完成或停止一次模拟，完整状态回放会自动保存。')
    def start():
        nonlocal latest_replay,clock_started,clock_running,latest_timing
        try:
            seed,games=int(seed_var.get()),int(games_var.get())
            if games<1:raise ValueError()
            lookup=dict(chars);lineup=[lookup[c.get()] for c,a in selectors];keys=algorithm_keys();algos=[keys[a.get()] for c,a in selectors]
            validate_active_lineup(lineup)
            if any(a.startswith('✗') for a in algos):raise ValueError('有算法加载失败')
        except (ValueError,KeyError):messagebox.showerror('无法开始','请检查角色、算法、整数种子和正整数局数。');return
        frames.clear();records.clear();rows.clear();tree.delete(*tree.get_children());put_detail('正在模拟，请点击新出现的记录查看状态。');latest_replay=None;stop_event.clear();btn_start.configure(state='disabled');btn_stop.configure(state='normal');btn_replay.configure(state='disabled')
        frozen_plugins=dict(plugins)
        clock_started=time.perf_counter();clock_running=True;latest_timing=''
        def worker():
            with tempfile.TemporaryDirectory(prefix='sgs_sim_models_') as tmp:
                runner=MatchRunner(lambda line:None,stop_event,record_emit=q.put)
                runner.plugin_builders=frozen_plugins
                try:
                    runner.model_root=prepare_model_root(tmp)
                    runner.play(lineup,algos,seed,games,algo_display={**ALGO_NAMES,**{v:v for v in frozen_plugins}})
                except Exception as exc:runner.L(f'模拟失败：{type(exc).__name__}: {exc}')
                finally:
                    out=ROOT/'对局记录'/f'GUI对局_{time.strftime("%Y%m%d_%H%M%S")}_{time.time_ns()%1000000}.md';out.parent.mkdir(parents=True,exist_ok=True)
                    try:
                        out.write_text('\n'.join(runner.lines)+'\n',encoding='utf-8');html=runner.trace.export(out);q.put(('__SAVED__',html))
                    except Exception as exc:q.put(('__ERROR__',str(exc)))
                    q.put(('__DONE__',None))
        threading.Thread(target=worker,daemon=True).start();status.set('模拟进行中；每条记录可点开。回合所属与响应者分开显示。')
    def poll():
        nonlocal latest_replay,clock_running,latest_timing
        follow=not tree.get_children() or tree.yview()[1]>=.999
        for _ in range(600):
            try:kind,item=q.get_nowait()
            except queue.Empty:break
            if kind=='__FRAME__':frames[item['id']]=item
            elif kind in ('__RECORD__','__UPDATE__'):
                records[item['id']]=item;rid=str(item['id']);category=item.get('category','事件 / 状态');values=(item['id']+1,category,item['text'].replace('\n',' ').strip());tags=('response',) if '响应' in category else ('action',) if item.get('action') else ()
                if item.get('timing'):
                    t=item['timing'];latest_timing=f'最近动作 {item["action"]["actor"]}：合法动作 {t["legal_actions_ms"]:.1f} ms / 决策 {t["decision_ms"]:.1f} ms / 结算 {t["settlement_ms"]:.1f} ms'
                if tree.exists(rid):tree.item(rid,values=values,tags=tags)
                else:tree.insert('', 'end',iid=rid,values=values,tags=tags)
                if tree.selection()==(rid,):show_record()
            elif kind=='__SAVED__':latest_replay=item;btn_replay.configure(state='normal');status.set(f'已保存完整回放：{item}；原始状态JSON与文字战报同目录。')
            elif kind=='__ERROR__':status.set('回放保存失败：'+item)
            elif kind=='__DONE__':
                clock_running=False
                elapsed=time.perf_counter()-clock_started if clock_started is not None else 0
                clock_text.set(f'本次运行：{int(elapsed)//60:02d}:{elapsed%60:04.1f} · 已停止 / 完成 · {latest_timing}')
                btn_start.configure(state='normal');btn_stop.configure(state='disabled')
        if clock_running:
            elapsed=time.perf_counter()-clock_started
            clock_text.set(f'本次运行：{int(elapsed)//60:02d}:{elapsed%60:04.1f} · 运行中 · {latest_timing}')
        if follow and tree.get_children():tree.see(tree.get_children()[-1])
        root.after(80,poll)
    btn_start=ttk.Button(controls,text='▶ 模拟整局',command=start);btn_start.pack(side='left',padx=5)
    btn_stop=ttk.Button(controls,text='■ 停止并保存',command=stop_event.set,state='disabled');btn_stop.pack(side='left',padx=5)
    for label,callback in [('导入算法…',add_policy),('导入角色…',add_character),('刷新算法',refresh_algos),('刷新角色',refresh_chars)]:ttk.Button(controls,text=label,command=callback).pack(side='left',padx=4)
    btn_replay=ttk.Button(controls,text='打开完整回放',command=open_replay,state='disabled');btn_replay.pack(side='left',padx=4)
    root.after(80,poll);root.mainloop()

def run_headless(args):
    lineup = [args.p1, args.p2, args.p3, args.p4]
    validate_active_lineup(lineup,allow_any_package=getattr(args,'allow_any_package',False))
    stop = threading.Event()
    r = MatchRunner(print, stop)
    r.plugin_builders = load_plugins()
    disp = {**ALGO_NAMES, **{v: v for v in r.plugin_builders}}
    with tempfile.TemporaryDirectory(prefix='sgs_sim_models_') as tmp:
        r.model_root=prepare_model_root(tmp)
        r.play(lineup, [args.a, args.b], args.seed, args.games, algo_display=disp)
    out = Path(args.output) if args.output else ROOT / '对局记录' / ('算法模拟_'+time.strftime('%Y%m%d_%H%M%S')+'.md')
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text('\n'.join(r.lines) + '\n', encoding='utf8')
    r.trace.export(out)
    print(f'[saved] {out}')


if __name__ == '__main__':
    ap = argparse.ArgumentParser()
    ap.add_argument('--headless', action='store_true')
    ap.add_argument('--p1', default=JI_DEFAULT_LINEUP[0])
    ap.add_argument('--p2', default=JI_DEFAULT_LINEUP[1])
    ap.add_argument('--p3', default=JI_DEFAULT_LINEUP[2])
    ap.add_argument('--p4', default=JI_DEFAULT_LINEUP[3])
    ap.add_argument('--a', default='fast_focus')
    ap.add_argument('--b', default='play_policy')
    ap.add_argument('--seed', type=int, default=17)
    ap.add_argument('--games', type=int, default=1)
    ap.add_argument('--output', help='战报路径，同时保存完整状态 .json 和可点击 .html')
    ap.add_argument('--allow-any-package', action='store_true',
                    help='允许非极系列已安装角色入场，仅用于规则结算验证，不作为策略对比证据')
    args = ap.parse_args()
    if args.headless:
        run_headless(args)
    else:
        run_gui()
