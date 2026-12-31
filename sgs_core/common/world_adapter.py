"""World readiness and live decisions backed by the formal rule engine."""
import json
from pathlib import Path

from .pipeline_contracts import to_dict


def assess_world_readiness(state):
    required = ('hp', 'max_hp', 'alive', 'general_id', 'team', 'seat_id',
                'hand_count', 'equipment', 'judge_zone')
    missing = []
    for pid, fields in state.players.items():
        for key in required:
            field = fields.get(key, {})
            if field.get('status') != 'CONFIRMED' or field.get('value') is None:
                missing.append(f'{pid}.{key}')
    for key in ('turn', 'phase', 'window'):
        field = getattr(state, key)
        if field.get('status') != 'CONFIRMED' or field.get('value') is None:
            missing.append(key)
    contradictions = [to_dict(c) for c in state.card_constraints if c.get('status') == 'CONTRADICTION']
    return {'status': 'REJECTED' if missing or contradictions else 'PREPARED',
        'session_id': state.session_id, 'state_revision': state.revision,
        'ruleset_version': state.ruleset_version, 'missing': missing,
        'contradictions': contradictions, 'world_constructed': False,
        'reason': 'MISSING_OR_CONTRADICTORY_FACTS' if missing or contradictions else 'REQUIRES_RULES_AND_HIDDEN_STATE_ADAPTER'}

class LiveRuleWorld:
    """Decision bridge to an existing strict, replayable GameWorld.

    Screen observations may confirm or contradict the authoritative world.
    They never manufacture events, hidden cards, or skill state.
    """

    def __init__(self,replay_path=None):
        self.replay_path=Path(replay_path) if replay_path else None
        self._replay_version=None
        self._replay_issue=None
        self.unbind()

    def unbind(self):
        self.world=None
        self.seat_map={}
        self._cached=None

    def bind(self,world,seat_map):
        from 世界模型 import GameWorld

        if not isinstance(world,GameWorld) or not world.strict or not world.card_rules or world.authoring:
            raise ValueError('必须绑定正式运行的 GameWorld')
        if set(seat_map)!=set(world.players) or set(seat_map.values())!=set(world.players):
            raise ValueError('实机座位与世界玩家必须一一对应')
        self.world=world
        self.seat_map=dict(seat_map)
        self._cached=None

    def sync_replay(self):
        if self.replay_path is None:
            return
        from 世界模型 import GameWorld

        try:
            stat=self.replay_path.stat()
            version=(stat.st_mtime_ns,stat.st_size)
        except OSError:
            self.unbind()
            self._replay_version=None
            self._replay_issue='等待完整世界回放文件'
            return
        if version==self._replay_version:
            return
        self._replay_version=version
        try:
            packet=json.loads(self.replay_path.read_text(encoding='utf-8-sig'))
            if not isinstance(packet,dict) or packet.get('schema')!='sgs-world-replay/1.0':
                raise ValueError('完整世界格式不匹配')
            world=GameWorld(packet['templates'],seed=packet['seed'])
            for command in packet['commands']:
                world.command(command['operation'],**command['arguments'])
            if world.digest()!=packet['digest']:
                raise ValueError('规则版本或回放结果不一致')
            self.bind(world,packet['seat_map'])
        except (OSError,KeyError,TypeError,ValueError) as error:
            self.unbind()
            self._replay_issue=f'完整世界回放校验失败：{error}'
        else:
            self._replay_issue=None

    def _check_visible(self,frame,observation):
        from collections import Counter

        view=(frame.get('state_sync') or {}).get('observable_state') or {}
        if not view or not frame.get('hand_complete'):
            return '当前手牌或屏幕状态尚未确认'
        actor=self.seat_map['P3']
        actual=view.get('current_turn_player')
        phase=view.get('current_phase')
        responder=view.get('response_actor')
        windows=[w for w in observation['response_windows'] if w['responder']==actor]
        choice=observation.get('decision_window') or {}
        if responder:
            requested = {str(name) for name in (view.get('requested_cards') or ()) if name}
            world_requests = set()
            for w in windows:
                value = w.get('requested_response')
                # 世界层的 requested_response 是**单个字符串**；不能用
                # set.intersection(字符串)（会被按字符拆开）。
                if isinstance(value, str):
                    world_requests.add(value)
                else:
                    world_requests.update(str(item) for item in (value or ()))
            if self.seat_map.get(responder) != actor:
                return '实机响应者与世界响应者不一致'
            if not windows:
                # 镜像世界不建模响应窗口（状态快照，不是事件重放），这里必须如实说明，
                # 不能伪装成“画面与世界不一致”。
                return '世界镜像没有响应窗口（未建模），无法用世界校验响应'
            if not (requested & world_requests):
                return '实机响应请求与世界响应窗口不一致'
        elif windows or choice.get('owner')==actor or observation.get('dying'):
            return '世界有待处理窗口，当前画面尚未确认'
        elif (actual!='P3' or phase not in ('PLAY','DISCARD')
              or observation['turn'].get('actor')!=actor or observation['phase'].get('phase')!=phase):
            return '实机回合或阶段与完整世界未对齐'
        if actual and self.seat_map.get(actual)!=observation['turn'].get('actor'):
            return '实机行动者与世界行动者不一致'
        if phase and phase!=observation['phase'].get('phase'):
            return '实机与世界的阶段不一致'
        seat=frame.get('own_seat')
        if seat is not None and seat!=observation['identity']['seat']:
            return '实机座次与世界座次不一致'
        seen_players=view.get('players') or {}
        for screen_id,world_id in self.seat_map.items():
            seen=seen_players.get(screen_id) or {}
            model=observation['players'][world_id]
            if seen.get('general_id') and seen['general_id']!=model['template_id']:
                return '实机武将身份与世界不一致'
            if seen.get('hp') is not None and seen['hp']!=model['hp']:
                return '实机体力与世界不一致'
        def faces(cards):
            return Counter((c.get('name'),c.get('suit'),c.get('rank')) for c in cards)
        if faces(frame.get('hand') or ())!=faces(observation['players'][actor].get('hand') or ()):
            return '可见手牌与完整世界不一致'
        return None

    def decide(self,frame):
        from 决策引擎.realtime_search import RealtimeSearch

        self.sync_replay()
        world=self.world
        if world is None:
            return {'status':'UNBOUND','reason':self._replay_issue or '等待可回放的完整 GameWorld 状态'}
        actor=self.seat_map['P3']
        observation=world.observe(actor)
        mismatch=self._check_visible(frame,observation)
        if mismatch:
            return {'status':'SCREEN_MISMATCH','reason':mismatch}
        revision=observation['revision']
        if self._cached is not None and self._cached['revision']==revision:
            return self._cached
        try:
            action,report=RealtimeSearch().choose(world,actor)
        except ValueError as error:
            return {'status':'NO_ACTION','reason':f'完整世界未给出可用决策：{error}'}
        if len(world.commands)!=revision or action.get('revision')!=revision:
            return {'status':'WORLD_CHANGED','reason':'世界在决策期间已变化，等待新状态'}
        card=world.cards.get(action.get('parameters',{}).get('uid'))
        labels={'END_PHASE':'结束阶段','PASS':'放弃','USE_CARD':'出牌'}
        label=card.printed_name if card else labels.get(action['type'],action['type'])
        result={'status':'WORLD_ACTION','reason':'完整世界已给出合法动作，等待界面动作映射',
                'revision':revision,'actor':actor,'canonical_action':action,'action_label':label,
                'candidate_count':report['candidate_count'],'source':'GAME_WORLD_LEGAL_ACTIONS'}
        self._cached=result
        return result
