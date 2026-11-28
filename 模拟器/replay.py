"""Immutable spectator frames, separate from each algorithm's observation."""
import copy
from dataclasses import asdict
import json
from pathlib import Path


def card_detail(world, uid):
    c = world.cards[uid]
    return dict(uid=uid, name=c.printed_name, suit=c.printed_suit,
                rank=c.printed_rank, category=c.category)


def capture_state(world, names):
    players = {}
    for pid in world.seat_order:
        player = asdict(world.players[pid])
        player['name'] = names[pid]
        player['zones'] = {zone: [card_detail(world, uid) for uid in cards]
            for (zone, owner, special), cards in world.zones.items()
            if owner == pid and special is None}
        for (zone, owner, special), cards in world.zones.items():
            if owner == pid and special is not None:
                player['zones'][zone+'/'+str(special)] = [card_detail(world,u) for u in cards]
        player['skills'] = copy.deepcopy(world.templates[player['character']['template_id']]['skills'])
        players[pid] = player
    # Do not copy the growing event history for every frame (quadratic replay size).
    state = dict(players=players, seats=list(world.seat_order),
        zones=[dict(zone=key, cards=list(cards)) for key, cards in world.zones.items()],
        modifiers=[asdict(m) for m in world.modifiers],
        responses=[asdict(w) for w in world.response_windows],
        usage=[(list(k), v) for k, v in world.usage_counter.items()],
        turn_marks=[(list(k), v) for k, v in world.turn_marks.items()],
        event_count=len(world.events), seed=world.seed, rng_state=world.rng.getstate(), card_rules=world.card_rules)
    for name in ('match_state', 'turn_state', 'phase_state', 'pending_uses',
                 'pending_skills', 'pending_draws','extra_turn_queue','_normal_turn_anchor', 'pending_chains', 'delayed_cards',
                 'resolution_stack', 'template_versions', '_agent_pending',
                 '_agent_rescue_passes', '_last_phase'):
        state[name] = copy.deepcopy(getattr(world, name, None))
    return state


def action_category(world, pid, action):
    params = action.get('parameters') or {}
    kind = action.get('type')
    if kind in ('RESPOND', 'RESCUE') or params.get('window_id'):
        return '响应出牌' if kind != 'PASS' else '放弃响应'
    if kind in ('CHOOSE', 'PASS') and world._agent_pending:
        return '响应选择' if pid != world.turn_state['actor'] else '技能/效果选择'
    if pid != world.turn_state['actor'] and kind not in ('START_MATCH', 'START_TURN'):
        return '响应出牌' if kind == 'USE_CARD' else '响应处理'
    return '主动出牌' if kind in ('USE_CARD', 'USE_SKILL', 'USE_SKILL_CARD', 'ACTIVATE_SKILL') else '回合流程'


class ReplayTrace:
    def __init__(self, emit=None):
        self.frames, self.records = [], []
        self.emit = emit or (lambda *args: None)
        self.game_no = None

    def frame(self, world, names, game_no):
        first = not self.frames
        if first:
            self.cards = {uid:card_detail(world,uid) for uid in world.cards}
        self.game_no = game_no
        frame_id = len(self.frames)
        frame = dict(id=frame_id, game_no=game_no, state=capture_state(world, names))
        self.frames.append(frame)
        self.emit(('__FRAME__', frame))
        if first:
            for record in self.records:
                record.update(state_id=frame_id,game_no=game_no)
                self.emit(('__UPDATE__',record.copy()))
        return frame_id

    def log(self, text, **extra):
        record = dict(id=len(self.records), text=text, game_no=self.game_no,
                      state_id=len(self.frames)-1 if self.frames else None, **extra)
        self.records.append(record)
        self.emit(('__RECORD__', record.copy()))
        return record['id']

    def bind_action(self, record_id, before, after, action, category, events, driver,decision=None,timing=None):
        record = self.records[record_id]
        record.update(state_id=after, before_id=before, after_id=after,
                      action=copy.deepcopy(action), category=category,
                      events=[asdict(e) for e in events], driver=driver)
        if isinstance(decision,dict) and decision.get('policy')=='joint_search_v1':record['decision']=copy.deepcopy(decision)
        if timing is not None:record['timing']=copy.deepcopy(timing)
        self.emit(('__UPDATE__', record.copy()))

    def export(self, md_path):
        md_path = Path(md_path)
        data = dict(schema_version='sgs-simulator-replay/1.0',
            perspective='OMNISCIENT_SPECTATOR_NOT_POLICY_INPUT',
            snapshot_semantics='ACTION_BOUNDARIES: event lines share the committed action-end frame; before/after available on actions',
            cards=getattr(self,'cards',{}), frames=self.frames, records=self.records)
        encoded = json.dumps(data, ensure_ascii=False, separators=(',', ':'))
        md_path.with_suffix('.json').write_text(encoded, encoding='utf-8')
        template = Path(__file__).with_name('replay_view.html').read_text(encoding='utf-8')
        html = template.replace('__SIM_REPLAY_DATA__', encoded.replace('<', '\\u003c'))
        md_path.with_suffix('.html').write_text(html, encoding='utf-8')
        return md_path.with_suffix('.html')
