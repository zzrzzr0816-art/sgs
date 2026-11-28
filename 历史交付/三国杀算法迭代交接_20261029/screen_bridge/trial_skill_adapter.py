"""Project reviewed IR against explicit observations, without fabricating a world.

Only observed own-card materials and public facts are accessible. This does not
instantiate GameWorld, invent a deck, or claim the complete game action set.
"""
from types import SimpleNamespace

from world_model.runtime_compiler import load_character, digest
from world_model.standard_runtime import StandardRuntime
from world_model.program_registry import resolve_program
from .trial_roster import MODEL_ROOT, SEATS


class ObservedSlice:
    def __init__(self, players, hand, bonus, skill_id):
        self.players = {p['id']: SimpleNamespace(hp=p['hp'], alive=p['hp'] > 0,
                       equipment_slots={str(i): name for i, name in enumerate(p.get('equipment', []))})
                        for p in players}
        self.hand = hand
        self.bonus = bonus
        self.yingzi = skill_id
        self.turn_state = {'actor': 'P1'}
        self.phase_state = {'phase': 'PLAY'}

    def read_mark(self, player, skill, mark):
        if (player, skill, mark) != ('P1', self.yingzi, '英姿_反间次数'):
            raise ValueError('该技能所需历史未经过人工确认')
        return self.bonus

    def cards_in_zones(self, owner, zones):
        if owner != 'P1' or zones != ['HAND']:
            raise ValueError('不能从部分观察读取对手隐藏牌或未提供区域')
        return [f'manual:{i}' for i in range(len(self.hand))]


def project(snapshot):
    packet = dict(status='BLOCKED', intents=[], missing=[], model_api_calls=0,
                  executable=False, legal_action_set_complete=False,
                  identity_kind='LOCAL_MANUAL_CARD_ID_NOT_SERVER_UID')
    def blocked(*fields):
        packet['missing'] = list(fields)
        return packet
    expected = {s['player_id']: s['template_id'] for s in SEATS}
    players = snapshot['players']
    if any(p['general_id'] != expected[p['id']] for p in players):
        return blocked('请按真实V01四人填写完整武将ID，技能模式不接受普通版替换')
    owner=next(p for p in players if p['id']=='P1')
    if owner.get('skills_enabled') is False:
        return blocked('当前公开状态已确认自己的技能被禁用，不能建议发动反间')
    if snapshot.get('skill_state_confirmed') is not True:
        return blocked('请确认本回合技能历史和技能可用状态')
    bonus, used = snapshot.get('yingzi_bonus'), snapshot.get('fanjian_used')
    if type(bonus) is not int or not 0 <= bonus <= 3:
        return blocked('本回合摸牌时已结算的英姿加成（0～3，不能用当前手牌回推）')
    if type(used) is not int or not 0 <= used <= 4:
        return blocked('本回合已发动反间次数（含当前已摸牌的这次）')
    runtime = load_character(MODEL_ROOT, expected['P1'])
    yingzi, fanjian = runtime['skills']
    ir = resolve_program(fanjian['skill_id'], fanjian['name'], template_id=runtime['template_id'],
                         general_id=runtime['general_id'], executable_ir=fanjian['executable_ir'])
    effect = ir['effects'][0]
    if effect['op'] != 'DRAW_REVEAL_TRANSFER':
        return blocked('当前编译程序尚无可验证的部分观察投影')
    observed = ObservedSlice(players, snapshot['hand'], bonus, yingzi['skill_id'])
    interpreter = StandardRuntime()
    ctx = dict(world=observed, owner='P1', skill_id=fanjian['skill_id'], args={})
    quota = interpreter.eval(ir['limit'], ctx)
    packet.update(runtime_sha256=digest(runtime), skill_id=fanjian['skill_id'],
                  quota=quota, used=used, remaining=max(0, quota-used),
                  yingzi=dict(captured_bonus=bonus, hand_limit_bonus=bonus,
                              extra_fanjian_uses=bonus, expires='TURN_END'),
                  exact_roster=expected, source='COMPILED_SOURCE_BOUND_IR')
    if snapshot.get('fanjian_stage') not in ('DECLARE', 'REVEAL'):
        return blocked('请选择普通出牌或反间摸牌后的展示步骤')
    targets = [p for p in players if p['id'] != 'P1' and p['hp'] > 0]
    selected = snapshot.get('fanjian_target')
    if selected is not None:
        targets = [p for p in targets if p['id'] == selected]
        if not targets: return blocked('反间目标必须是其他存活角色')
    if snapshot['fanjian_stage'] == 'DECLARE':
        if used >= quota: return blocked('本回合反间次数已用完')
        if ir.get('requires_hand') and not snapshot['hand']:
            return blocked('至少需要一张已有手牌，摸一张后才够展示两张')
        # Pure ordering, never an inferred hidden hand or guaranteed HP loss.
        own_team = next(p['team'] for p in players if p['id'] == 'P1')
        targets.sort(key=lambda p: (p['team'] == own_team, p['hp']))
        packet['intents'] = [dict(kind='DECLARE_SKILL', target=p['id'],
            text='可考虑发动反间 → '+p['id']+'；先实际摸一张，再读取下一画面确认新牌',
            draws=effect['draw_count'], reveal_count=effect['reveal_count'],
            skill_id=fanjian['skill_id'], new_card_unknown=True,
            outcome='由目标选择；不能当作必定失去体力', timing=fanjian['timing']) for p in targets]
    else:
        if used < 1 or used > quota: return blocked('展示步骤需确认本次已计入反间发动次数')
        if selected is None: return blocked('请确认本次反间实际目标')
        new, pair = snapshot.get('new_card_index'), snapshot.get('reveal_indices')
        if type(new) is not int or not 0 <= new < len(snapshot['hand']):
            return blocked('请确认本次实际新摸牌在手牌列表中的序号')
        if (not isinstance(pair, list) or any(type(i) is not int or i < 0 or i >= len(snapshot['hand']) for i in pair)
                or new not in pair):
            return blocked('两张展示牌必须包含本次实际新摸牌')
        materials = [f'manual:{i}' for i in pair]
        try:
            interpreter.validate_cards(observed, {'zones':['HAND'], 'min':effect['reveal_count'],
                'max':effect['reveal_count']}, materials, ctx)
        except ValueError:
            return blocked('展示材料必须是两张不同的已核对手牌')
        packet['intents'] = [dict(kind='REVEAL_SKILL_CARDS', target=selected,
            text='展示已核对的两张手牌，等待目标选择获得其中一张',
            cards=materials, new_card=f'manual:{new}', skill_id=fanjian['skill_id'],
            recipient_choices=[dict(card=f'manual:{i}', name=snapshot['hand'][i]['name'],
                lose_hp=0 if i == new else effect['old_card_lose_hp'], is_damage=False) for i in pair],
            continuation=fanjian['resolution_links'])]
    packet['status'] = 'CONDITIONAL_SKILL_ADVICE'
    return packet
