import json
import unittest
from pathlib import Path

from 世界模型 import GameWorld,RuleError,UnsupportedRule
from 世界模型.standard_runtime import SkillChoiceRequired

ROOT=Path(__file__).resolve().parents[1]


def setup(tid,skills=None,phase='PLAY'):
    w=GameWorld([tid,'标/猛/黄盖','标/猛/黄盖','标/猛/黄盖'],strict=False,card_rules=False)
    w.command('enable_standard_rules',player='P1',skills=skills)
    w.command('start_match'); w.command('start_turn',player='P1')
    if phase: w.command('start_phase',phase=phase)
    return w


def pick(w,name): return next(uid for uid,c in w.cards.items() if c.printed_name==name)
def give(w,pid,uid): w.command('move_cards',uids=[uid],zone='HAND',owner=pid)
def answers(w,pid,name,values,skill_owner=None):
    owner=skill_owner or pid
    sid=next(s['skill_id'] for s in w.templates[w.players[owner].character.template_id]['skills'] if s['name']==name)
    return {pid+':'+sid:values}

def tid(name):
    index=json.loads((ROOT/'武将建模/角色索引.json').read_text(encoding='utf8'))
    return next(row['template_id'] for row in index['characters'] if row['template_id'].startswith('标/') and row['name']==name)

def top(w,suit,count=1):
    cards=[uid for uid,c in w.cards.items() if c.printed_suit==suit][:count]
    w.command('move_cards',uids=cards,zone='DRAW_PILE',top=True)
    return cards


class StandardModelsTests(unittest.TestCase):
    def test_all_standard_skills_have_actual_structured_rule_models(self):
        rows=json.loads((ROOT/'武将建模/标/建模进度.json').read_text(encoding='utf8'))
        self.assertEqual(len(rows['skills']),41)
        templates=list((ROOT/'武将建模/标').glob('*/*.source.json'))
        self.assertEqual(len(templates),26)
        for p in templates:
            model=json.loads(p.read_text(encoding='utf8'))
            for s in model['skills']:
                self.assertIn('rule_model',s)
                for field in ('conditions','costs','targets','effects','usage_limits','triggers'):
                    self.assertIn(field,s['rule_model'])
                if s['status']=='EXECUTABLE': self.assertIsNotNone(s['executable_ir'])
                else: self.assertTrue(s['open_questions'])

    def test_full_install_rejects_incomplete_character(self):
        report=json.loads((ROOT/'规则资产/小程序建模覆盖.json').read_text(encoding='utf8'))
        missing=report['generals']['missing_sample']
        if not missing:
            self.skipTest('全部武将均已建模')
        tid=missing[0]
        w=GameWorld([tid]*4,strict=False,card_rules=False)
        with self.assertRaises(UnsupportedRule): w.command('enable_standard_rules',player='P1')
        self.assertFalse(w.standard_runtime.installed)
        with self.assertRaises(UnsupportedRule): GameWorld([tid]*4)

    def test_kurou_repeat_and_dying_continuation(self):
        w=setup('标/猛/黄盖')
        for _ in range(3): w.command('activate_skill',player='P1',skill='苦肉')
        self.assertEqual(w.players['P1'].hp,1)
        before=len(w.cards_in('P1','手牌'))
        eid=w.command('activate_skill',player='P1',skill='苦肉')
        self.assertEqual(w.players['P1'].hp,0)
        self.assertEqual(len(w.cards_in('P1','手牌')),before)
        with self.assertRaises(RuleError): w.command('end_phase')
        wine=pick(w,'酒'); give(w,'P1',wine)
        w.command('rescue',actor='P1',target='P1',uid=wine)
        before=len(w.cards_in('P1','手牌'))
        w.command('resume_skill',event_id=eid)
        self.assertEqual(len(w.cards_in('P1','手牌')),before+2)
        self.assertFalse(w.pending_skills)
        self.assertEqual(w.digest(),w.replay().digest())

    def test_qingnang_legal_cost_recovery_and_phase_quota(self):
        w=setup('标/名/华佗',['青囊'])
        with self.assertRaises(RuleError): w.command('activate_skill',player='P1',skill='青囊',cards=w.cards_in('P1','手牌')[:1],target='P2')
        w.command('lose_hp',target='P2',amount=1)
        uid=w.cards_in('P1','手牌')[0]
        w.command('activate_skill',player='P1',skill='青囊',cards=[uid],target='P2')
        self.assertEqual(w.players['P2'].hp,4)
        self.assertEqual(w.locate(uid)[0],'DISCARD_PILE')
        with self.assertRaises(RuleError): w.command('activate_skill',player='P1',skill='青囊',cards=w.cards_in('P1','手牌')[:1],target='P1')
        self.assertEqual(w.digest(),w.replay().digest())

    def test_mashu_directed_distance(self):
        w=setup('标/虎/马超',['马术'])
        self.assertEqual(w.distance('P1','P3'),1)
        self.assertEqual(w.distance('P3','P1'),2)

    def test_paoxiao_repeated_slash_and_disable(self):
        w=setup('标/虎/张飞',['咆哮'])
        slashes=[uid for uid,c in w.cards.items() if c.printed_name=='杀'][:2]
        for uid in slashes:
            give(w,'P1',uid); w.command('use_card',player='P1',uid=uid,targets=['P2'])
            w.command('respond',window_id=w.response_windows[-1].window_id)
        self.assertEqual(w.players['P2'].hp,2)
        self.assertEqual(w.digest(),w.replay().digest())
        sid=next(s['skill_id'] for s in w.templates['标/虎/张飞']['skills'] if s['name']=='咆哮')
        w.players['P1'].character.disabled_skills.append(sid)
        uid=pick(w,'杀'); give(w,'P1',uid)
        with self.assertRaises(RuleError): w.command('use_card',player='P1',uid=uid,targets=['P2'])

    def test_liegong_distance_and_no_dodge_at_confirmed_target(self):
        w=setup('标/虎/黄忠')
        uid=pick(w,'杀'); give(w,'P1',uid)
        w.command('draw',player='P1',count=4)
        w.command('use_card',player='P1',uid=uid,targets=['P3'])
        self.assertEqual(w.players['P3'].hp,3)
        self.assertFalse(w.response_windows)
        self.assertEqual(w.digest(),w.replay().digest())

    def test_yaowu_red_blocks_response_black_draws(self):
        for red in (True,False):
            w=GameWorld(['标/猛/黄盖','标/名/华雄','标/猛/黄盖','标/猛/黄盖'],strict=False,card_rules=False)
            w.command('enable_standard_rules',player='P2')
            w.command('start_match'); w.command('start_turn',player='P1'); w.command('start_phase',phase='PLAY')
            uid=next(uid for uid,c in w.cards.items() if c.printed_name=='杀' and (c.printed_suit in ('heart','diamond'))==red)
            give(w,'P1',uid); before=len(w.cards_in('P2','手牌'))
            w.command('use_card',player='P1',uid=uid,targets=['P2'])
            if red:
                self.assertFalse(w.response_windows)
                self.assertEqual(w.players['P2'].hp,w.players['P2'].max_hp-1)
            else:
                self.assertEqual(len(w.cards_in('P2','手牌')),before+1)
                self.assertTrue(w.response_windows)
            self.assertEqual(w.digest(),w.replay().digest())

    def test_jizhi_requires_choice_and_can_decline(self):
        for activate in (True,False):
            w=setup('标/华/黄月英')
            uid=pick(w,'决斗'); give(w,'P1',uid)
            before=w.digest()
            with self.assertRaises(SkillChoiceRequired): w.command('use_card',player='P1',uid=uid,targets=['P2'])
            self.assertEqual(before,w.digest())
            n=len(w.cards_in('P1','手牌'))
            w.command('use_card',player='P1',uid=uid,targets=['P2'],skill_choices=answers(w,'P1','集智',[activate]))
            self.assertEqual(len(w.cards_in('P1','手牌')),n-1+int(activate))
            self.assertEqual(w.digest(),w.replay().digest())

    def test_qicai_trick_distance_query(self):
        w=setup('标/华/黄月英')
        self.assertTrue(w.standard_runtime.query(w,'trick_distance_unlimited','P1',False))
        self.assertFalse(w.standard_runtime.query(w,'slash_distance_unlimited','P1',False))

    def test_xiaoji_choices_are_per_lost_equipment(self):
        w=setup('标/华/孙尚香',['枭姬'])
        ids=[pick(w,'仁王盾'),pick(w,'青釭剑')]
        w.command('move_cards',uids=ids,zone='EQUIPMENT',owner='P1')
        n=len(w.cards_in('P1','手牌'))
        w.command('move_cards',uids=ids,zone='DISCARD_PILE',reason='discard',
            skill_choices=answers(w,'P1','枭姬',[True,False]))
        self.assertEqual(len(w.cards_in('P1','手牌')),n+2)
        self.assertEqual(w.digest(),w.replay().digest())

    def test_tiandu_obtains_judgment_before_cleanup(self):
        w=setup('标/谋/郭嘉',['天妒'])
        uid=w.zones[('DRAW_PILE',None,None)][0]
        w.command('judge',player='P1',skill_choices=answers(w,'P1','天妒',[True]))
        self.assertEqual(w.locate(uid),('HAND','P1',None))
        self.assertEqual(w.digest(),w.replay().digest())

    def test_lianying_only_on_loss_of_last_hand(self):
        w=setup('标/谋/陆逊')
        ids=list(w.cards_in('P1','手牌'))
        w.command('move_cards',uids=ids[:-1],zone='DISCARD_PILE',reason='discard')
        before=w.digest()
        with self.assertRaises(SkillChoiceRequired): w.command('move_cards',uids=ids[-1:],zone='DISCARD_PILE',reason='discard')
        self.assertEqual(before,w.digest())
        w.command('move_cards',uids=ids[-1:],zone='DISCARD_PILE',reason='discard',skill_choices=answers(w,'P1','连营',[True]))
        self.assertEqual(len(w.cards_in('P1','手牌')),1)
        self.assertEqual(w.digest(),w.replay().digest())

    def test_qianxun_target_prohibition(self):
        w=setup('标/谋/陆逊')
        for name in ('顺手牵羊','乐不思蜀'):
            self.assertFalse(w.command('validate_target',source='P2',target='P1',card=pick(w,name)))
        self.assertTrue(w.command('validate_target',source='P2',target='P1',card=pick(w,'杀')))

    def test_keji_basic_use_draw_and_expiring_hand_limit(self):
        w=setup('标/谋/吕蒙')
        uid=pick(w,'杀'); give(w,'P1',uid); before=len(w.cards_in('P1','手牌'))
        w.command('use_card',player='P1',uid=uid,targets=['P2'])
        self.assertEqual(len(w.cards_in('P1','手牌')),before)
        self.assertEqual(w.hand_limit('P1'),w.players['P1'].hp+1)
        w.command('respond',window_id=w.response_windows[-1].window_id)
        w.command('end_phase'); w.command('end_turn')
        self.assertEqual(w.hand_limit('P1'),w.players['P1'].hp)
        self.assertEqual(w.digest(),w.replay().digest())

    def test_yingzi_only_normal_phase_draw(self):
        w=setup('标/谋/周瑜',['英姿'],phase=None)
        n=len(w.cards_in('P1','手牌'))
        w.command('start_phase',phase='DRAW',skill_choices=answers(w,'P1','英姿',[True]))
        self.assertEqual(len(w.cards_in('P1','手牌')),n+2) # seat 1 draw 1 + Yingzi 1
        w.command('draw',player='P1',count=1)
        self.assertEqual(len(w.cards_in('P1','手牌')),n+3)
        self.assertEqual(w.digest(),w.replay().digest())

    def test_zhiheng_equipment_cost_and_exact_draw_count(self):
        w=setup('标/主/孙权')
        armor=pick(w,'仁王盾'); give(w,'P1',armor); w.command('equip',player='P1',uid=armor)
        hand=w.cards_in('P1','手牌')[0]; n=len(w.cards_in('P1','手牌'))
        with self.assertRaises(RuleError): w.command('activate_skill',player='P1',skill='制衡',cards=[])
        w.command('activate_skill',player='P1',skill='制衡',cards=[hand,armor])
        self.assertEqual(len(w.cards_in('P1','手牌')),n+1)
        self.assertNotIn('armor',w.players['P1'].equipment_slots)
        self.assertEqual(w.locate(armor)[0],'DISCARD_PILE')
        with self.assertRaises(RuleError): w.command('activate_skill',player='P1',skill='制衡',cards=w.cards_in('P1','手牌')[:1])
        self.assertEqual(w.digest(),w.replay().digest())

    def test_jieyin_gender_cost_both_draw_and_quota(self):
        w=setup('标/华/孙尚香')
        cards=w.cards_in('P1','手牌')[:2]
        with self.assertRaises(RuleError): w.command('activate_skill',player='P1',skill='结姻',cards=cards[:1],target='P1')
        n1=len(w.cards_in('P1','手牌')); n2=len(w.cards_in('P2','手牌'))
        w.command('activate_skill',player='P1',skill='结姻',cards=cards[:1],target='P2')
        self.assertEqual(len(w.cards_in('P1','手牌')),n1)
        self.assertEqual(len(w.cards_in('P2','手牌')),n2+1)
        with self.assertRaises(RuleError): w.command('activate_skill',player='P1',skill='结姻',cards=cards[1:],target='P3')
        self.assertEqual(w.digest(),w.replay().digest())

    def test_rende_second_card_reward_only_once_not_heal(self):
        w=setup('标/主/刘备')
        ids=w.cards_in('P1','手牌')[:3]
        w.command('activate_skill',player='P1',skill='仁德',cards=ids[:1],target='P2')
        w.command('activate_skill',player='P1',skill='仁德',cards=ids[1:2],target='P3',reward={'name':'酒','targets':['P1']})
        self.assertEqual(w.players['P1'].wine_bonus,1)
        self.assertEqual(w.players['P1'].hp,w.players['P1'].max_hp)
        before=w.digest()
        with self.assertRaises(RuleError):
            w.command('activate_skill',player='P1',skill='仁德',cards=ids[2:],target='P2',reward={'name':'酒','targets':['P1']})
        self.assertEqual(before,w.digest())
        w.command('activate_skill',player='P1',skill='仁德',cards=ids[2:],target='P2')
        self.assertEqual(w.digest(),w.replay().digest())

    def test_rende_illegal_dodge_full_hp_peach_and_used_slash_blocked(self):
        for reward in ('闪','桃','杀'):
            w=setup('标/主/刘备')
            if reward=='杀':
                uid=pick(w,'杀'); give(w,'P1',uid)
                w.command('use_card',player='P1',uid=uid,targets=['P2'])
                w.command('respond',window_id=w.response_windows[-1].window_id)
            cards=w.cards_in('P1','手牌')[:2]; before=w.digest()
            targets=['P2'] if reward=='杀' else ['P1']
            with self.assertRaises(RuleError):
                w.command('activate_skill',player='P1',skill='仁德',cards=cards,target='P3',reward={'name':reward,'targets':targets})
            self.assertEqual(before,w.digest())

    def test_rende_slash_suspends_until_response_and_skill_resume(self):
        w=setup('标/主/刘备')
        cards=w.cards_in('P1','手牌')[:2]
        eid=w.command('activate_skill',player='P1',skill='仁德',cards=cards,target='P2',reward={'name':'杀','targets':['P2']})
        self.assertIn(eid,w.pending_skills)
        w.command('respond',window_id=w.response_windows[-1].window_id)
        self.assertEqual(w.players['P2'].hp,3)
        w.command('resume_skill',event_id=eid)
        self.assertFalse(w.pending_skills)
        self.assertEqual(w.digest(),w.replay().digest())

    def test_wine_once_and_bonus_applies_to_next_slash(self):
        w=setup('标/猛/黄盖')
        wine=pick(w,'酒'); slash=pick(w,'杀'); give(w,'P1',wine); give(w,'P1',slash)
        w.command('use_card',player='P1',uid=wine,targets=['P1'])
        give(w,'P1',wine)
        with self.assertRaises(RuleError): w.command('use_card',player='P1',uid=wine,targets=['P1'])
        w.command('use_card',player='P1',uid=slash,targets=['P2'])
        w.command('respond',window_id=w.response_windows[-1].window_id)
        self.assertEqual(w.players['P2'].hp,2)
        self.assertEqual(w.players['P1'].wine_bonus,0)
        self.assertEqual(w.digest(),w.replay().digest())

    def test_luoyi_real_cost_and_damage_modification(self):
        w=setup('标/猛/许褚')
        uid=pick(w,'杀'); give(w,'P1',uid)
        cost=next(c for c in w.cards_in('P1','手牌') if c!=uid)
        w.command('use_card',player='P1',uid=uid,targets=['P2'])
        w.command('respond',window_id=w.response_windows[-1].window_id,
            skill_choices=answers(w,'P1','裸衣',[{'activate':True,'cards':[cost]}]))
        self.assertEqual(w.players['P2'].hp,2)
        self.assertEqual(w.locate(cost)[0],'DISCARD_PILE')
        self.assertEqual(w.digest(),w.replay().digest())

    def test_fankui_obtains_source_card_only_after_damage(self):
        w=setup('标/谋/司马懿',['反馈'])
        uid=w.cards_in('P2','手牌')[0]
        w.command('damage',source='P2',target='P1',amount=1,
            skill_choices=answers(w,'P1','反馈',[{'activate':True,'cards':[uid]}]))
        self.assertEqual(w.locate(uid),('HAND','P1',None))
        self.assertEqual(w.players['P1'].hp,w.players['P1'].max_hp-1)
        self.assertEqual(w.digest(),w.replay().digest())

    def test_wushuang_two_dodges_sequentially(self):
        for second_dodge in (True,False):
            w=setup(tid('吕布'))
            slash=pick(w,'杀'); give(w,'P1',slash)
            dodges=[uid for uid,c in w.cards.items() if c.printed_name=='闪'][:2]
            for c in dodges: give(w,'P2',c)
            w.command('use_card',player='P1',uid=slash,targets=['P2'])
            self.assertEqual(w.response_windows[-1].remaining_required,2)
            w.command('respond',window_id=w.response_windows[-1].window_id,uid=dodges[0])
            self.assertEqual(w.players['P2'].hp,4)
            self.assertEqual(w.response_windows[-1].remaining_required,1)
            w.command('respond',window_id=w.response_windows[-1].window_id,uid=dodges[1] if second_dodge else None)
            self.assertEqual(w.players['P2'].hp,4 if second_dodge else 3)
            self.assertEqual(w.digest(),w.replay().digest())

    def test_wushuang_duel_opponent_two_slashes_owner_one(self):
        w=setup(tid('吕布'))
        duel=pick(w,'决斗'); slashes=[uid for uid,c in w.cards.items() if c.printed_name=='杀'][:3]
        give(w,'P1',duel); give(w,'P1',slashes[2])
        for c in slashes[:2]: give(w,'P2',c)
        w.command('use_card',player='P1',uid=duel,targets=['P2'])
        self.assertEqual(w.response_windows[-1].remaining_required,2)
        w.command('respond',window_id=w.response_windows[-1].window_id,uid=slashes[0])
        self.assertEqual(w.response_windows[-1].responder,'P2')
        w.command('respond',window_id=w.response_windows[-1].window_id,uid=slashes[1])
        self.assertEqual(w.response_windows[-1].responder,'P1')
        self.assertEqual(w.response_windows[-1].remaining_required,1)
        w.command('respond',window_id=w.response_windows[-1].window_id,uid=slashes[2])
        self.assertEqual(w.response_windows[-1].responder,'P2')
        self.assertEqual(w.response_windows[-1].remaining_required,2)
        w.command('respond',window_id=w.response_windows[-1].window_id)
        self.assertEqual(w.players['P2'].hp,3)
        self.assertEqual(w.digest(),w.replay().digest())

    def test_wusheng_red_equipment_conversion_and_wrong_color_rejected(self):
        w=setup(tid('关羽'))
        red=next(uid for uid,c in w.cards.items() if c.category=='武器' and c.printed_suit in ('heart','diamond'))
        give(w,'P1',red); w.command('equip',player='P1',uid=red)
        black=next(uid for uid,c in w.cards.items() if c.printed_suit=='spade'); give(w,'P1',black)
        with self.assertRaises(RuleError): w.command('use_skill_card',player='P1',skill='武圣',cards=[black],targets=['P2'])
        w.command('use_skill_card',player='P1',skill='武圣',cards=[red],targets=['P2'])
        self.assertNotIn('weapon',w.players['P1'].equipment_slots)
        w.command('respond',window_id=w.response_windows[-1].window_id)
        self.assertEqual(w.players['P2'].hp,3)
        self.assertEqual(w.digest(),w.replay().digest())

    def test_qingguo_response_consumes_black_hand_without_attack_effect(self):
        w=GameWorld([tid('黄盖'),tid('甄姬'),tid('黄盖'),tid('黄盖')],strict=False,card_rules=False)
        w.command('enable_standard_rules',player='P2')
        w.command('start_match'); w.command('start_turn',player='P1'); w.command('start_phase',phase='PLAY')
        slash=pick(w,'杀'); black=next(uid for uid,c in w.cards.items() if c.printed_suit=='spade' and uid!=slash)
        give(w,'P1',slash); give(w,'P2',black)
        w.command('use_card',player='P1',uid=slash,targets=['P2'])
        w.command('use_skill_card',player='P2',skill='倾国',cards=[black],window_id=w.response_windows[-1].window_id)
        self.assertEqual(w.players['P2'].hp,w.players['P2'].max_hp)
        self.assertEqual(w.locate(black)[0],'DISCARD_PILE')
        self.assertEqual(w.digest(),w.replay().digest())

    def test_jijiu_outside_turn_rescue_and_own_turn_rejected(self):
        w=setup(tid('华佗'))
        red=next(uid for uid,c in w.cards.items() if c.printed_suit=='heart'); give(w,'P1',red)
        w.command('damage',source='P3',target='P2',amount=4)
        with self.assertRaises(RuleError): w.command('use_skill_card',player='P1',skill='急救',cards=[red],rescue_target='P2')
        w.command('recover',target='P2',amount=1); w.command('resolve_dying',player='P2')
        w.command('end_phase'); w.command('end_turn'); w.command('start_turn',player='P3')
        w.command('damage',source='P3',target='P2',amount=1)
        w.command('use_skill_card',player='P1',skill='急救',cards=[red],rescue_target='P2')
        self.assertEqual(w.players['P2'].hp,1)
        self.assertEqual(w.digest(),w.replay().digest())

    def test_longdan_dodge_to_slash_and_slash_to_dodge(self):
        w=setup(tid('赵云'))
        dodge=pick(w,'闪'); give(w,'P1',dodge)
        w.command('use_skill_card',player='P1',skill='龙胆',cards=[dodge],targets=['P2'])
        w.command('respond',window_id=w.response_windows[-1].window_id)
        self.assertEqual(w.players['P2'].hp,3)
        w.command('end_phase'); w.command('end_turn'); w.command('start_turn',player='P2'); w.command('start_phase',phase='PLAY')
        slash=pick(w,'杀'); fire=pick(w,'火杀'); give(w,'P2',slash); give(w,'P1',fire)
        w.command('use_card',player='P2',uid=slash,targets=['P1'])
        w.command('use_skill_card',player='P1',skill='龙胆',cards=[fire],window_id=w.response_windows[-1].window_id)
        self.assertEqual(w.players['P1'].hp,w.players['P1'].max_hp)
        self.assertEqual(w.digest(),w.replay().digest())

    def test_shemao_local_unlimited_distance_and_phase_quota(self):
        w=setup(tid('张飞'))
        cards=w.cards_in('P1','手牌')[:2]
        w.command('use_skill_card',player='P1',skill='蛇矛',cards=cards,targets=['P3'])
        w.command('respond',window_id=w.response_windows[-1].window_id)
        self.assertEqual(w.players['P3'].hp,3)
        with self.assertRaises(RuleError): w.command('use_skill_card',player='P1',skill='蛇矛',cards=w.cards_in('P1','手牌')[:2],targets=['P3'])
        uid=pick(w,'杀'); give(w,'P1',uid)
        with self.assertRaises(RuleError): w.command('use_card',player='P1',uid=uid,targets=['P3'])
        self.assertEqual(w.digest(),w.replay().digest())

    def test_hongyan_printed_properties_unchanged_and_judgment_transformed(self):
        w=setup(tid('小乔'))
        uid=top(w,'spade')[0]; give(w,'P1',uid)
        self.assertEqual(w.effective(uid,'suit','P1'),'heart')
        self.assertEqual(w.effective(uid,'color','P1'),'red')
        self.assertEqual(w.cards[uid].printed_suit,'spade')
        top(w,'spade')
        result=w.command('judge',player='P1')
        self.assertEqual(result['suit'],'heart')
        self.assertEqual(result['color'],'red')
        self.assertEqual(w.digest(),w.replay().digest())

    def test_tianxiang_waits_for_rescue_then_draws_final_lost_hp(self):
        w=setup(tid('小乔'))
        heart=next(uid for uid,c in w.cards.items() if c.printed_suit=='heart'); give(w,'P1',heart)
        n=len(w.cards_in('P2','手牌'))
        w.command('damage',source='P3',target='P1',amount=5,
            skill_choices=answers(w,'P1','天香',[{'activate':True,'cards':[heart],'target':'P2'}]))
        self.assertEqual(w.players['P1'].hp,w.players['P1'].max_hp)
        self.assertEqual(w.players['P2'].hp,-1)
        self.assertEqual(len(w.cards_in('P2','手牌')),n)
        w.command('recover',target='P2',amount=2); w.command('resolve_dying',player='P2')
        self.assertEqual(len(w.cards_in('P2','手牌')),n+3)
        self.assertEqual(w.digest(),w.replay().digest())

    def test_tianxiang_dead_recipient_does_not_draw(self):
        w=setup(tid('小乔'))
        heart=next(uid for uid,c in w.cards.items() if c.printed_suit=='heart'); give(w,'P1',heart)
        w.command('damage',source='P3',target='P1',amount=5,
            skill_choices=answers(w,'P1','天香',[{'activate':True,'cards':[heart],'target':'P2'}]))
        before=len(w.events)
        w.command('resolve_dying',player='P2',rescue_exhausted=True)
        self.assertFalse(any(e.event_type=='DRAW' and e.target=='P2' for e in w.events[before:]))
        self.assertEqual(w.digest(),w.replay().digest())

    def test_qinglong_followup_original_target_unlimited_no_counter_reset(self):
        w=setup(tid('关羽'))
        self.assertEqual(w.attack_range('P1'),3)
        slashes=[uid for uid,c in w.cards.items() if c.printed_name=='杀'][:2]
        dodge=pick(w,'闪'); give(w,'P2',dodge)
        for c in slashes: give(w,'P1',c)
        first=w.command('use_card',player='P1',uid=slashes[0],targets=['P2'])
        w.command('respond',window_id=w.response_windows[-1].window_id,uid=dodge)
        second=w.command('use_followup_slash',player='P1',previous_use=first,uid=slashes[1])
        self.assertEqual(w.pending_uses[second]['target'],'P2')
        w.command('respond',window_id=w.response_windows[-1].window_id)
        self.assertEqual(w.players['P2'].hp,3)
        self.assertEqual(w.usage_counter[('P1','slash','phase',w.phase_state['number'])],1)
        with self.assertRaises(RuleError): w.command('use_followup_slash',player='P1',previous_use=first,uid=slashes[1])
        self.assertEqual(w.digest(),w.replay().digest())

    def test_qinggang_virtual_weapon_and_real_weapon_replacement(self):
        w=setup(tid('赵云'))
        self.assertEqual(w.attack_range('P1'),2)
        shield=pick(w,'仁王盾'); give(w,'P2',shield); w.command('equip',player='P2',uid=shield)
        black=next(uid for uid,c in w.cards.items() if c.printed_name=='杀' and c.printed_suit=='spade'); give(w,'P1',black)
        w.command('use_card',player='P1',uid=black,targets=['P2'])
        self.assertTrue(w.response_windows)
        w.command('respond',window_id=w.response_windows[-1].window_id)
        self.assertEqual(w.players['P2'].hp,3)
        bow=pick(w,'麒麟弓'); give(w,'P1',bow); w.command('equip',player='P1',uid=bow)
        self.assertEqual(w.attack_range('P1'),5)
        self.assertFalse(w.standard_runtime.query(w,'ignore_armor','P1',False))
        self.assertEqual(w.digest(),w.replay().digest())

    def test_wangzun_prepare_only_and_turn_end_expiry(self):
        w=GameWorld([tid('黄盖'),tid('袁术'),tid('黄盖'),tid('黄盖')],strict=False,card_rules=False)
        w.command('enable_standard_rules',player='P2')
        w.command('start_match'); w.command('start_turn',player='P1')
        w.command('lose_hp',target='P2',amount=1)
        n=len(w.cards_in('P2','手牌'))
        w.command('start_phase',phase='PREPARE')
        self.assertEqual(len(w.cards_in('P2','手牌')),n+1)
        self.assertEqual(w.hand_limit('P1'),4) # tied max HP, no penalty
        w.command('end_phase'); w.command('end_turn')
        w.command('lose_hp',target='P3',amount=1); w.command('lose_hp',target='P4',amount=1)
        w.command('start_turn',player='P1'); w.command('start_phase',phase='PREPARE')
        self.assertEqual(w.hand_limit('P1'),3)
        w.command('end_phase'); w.command('end_turn')
        self.assertEqual(w.hand_limit('P1'),4)
        self.assertEqual(w.digest(),w.replay().digest())

    def test_fanjian_target_suit_then_seeded_random_gain(self):
        w=setup(tid('周瑜'))
        before=w.digest()
        with self.assertRaises(SkillChoiceRequired): w.command('activate_skill',player='P1',skill='反间',target='P2')
        self.assertEqual(before,w.digest())
        eid=w.command('activate_skill',player='P1',skill='反间',target='P2',skill_choices=answers(w,'P2','反间',['heart'],skill_owner='P1'))
        event=next(e for e in w.events if e.event_id==eid)
        self.assertEqual(w.locate(event.payload['random_card']),('HAND','P2',None))
        self.assertEqual(w.players['P2'].hp,4 if event.payload['actual_suit']=='heart' else 3)
        with self.assertRaises(RuleError): w.command('activate_skill',player='P1',skill='反间',target='P3')
        self.assertEqual(w.digest(),w.replay().digest())

    def test_guose_real_carrier_delayed_name_and_skip_play(self):
        w=setup(tid('大乔'))
        diamond=next(uid for uid,c in w.cards.items() if c.printed_suit=='diamond'); give(w,'P1',diamond)
        printed=w.cards[diamond].printed_name
        w.command('use_skill_card',player='P1',skill='国色',cards=[diamond],targets=['P2'])
        self.assertEqual(w.locate(diamond),('JUDGE','P2',None))
        self.assertEqual(w.effective(diamond,'name','P2'),'乐不思蜀')
        self.assertEqual(w.cards[diamond].printed_name,printed)
        w.command('end_phase'); w.command('end_turn'); w.command('start_turn',player='P2')
        top(w,'spade'); w.command('start_phase',phase='JUDGE'); w.command('end_phase')
        w.command('start_phase',phase='PLAY')
        self.assertIsNone(w.phase_state['phase'])
        self.assertEqual(w.locate(diamond)[0],'DISCARD_PILE')
        self.assertEqual(w.digest(),w.replay().digest())

    def test_qixi_discard_target_equipment_and_cleanup_conversion_material(self):
        w=setup(tid('甘宁'))
        black=next(uid for uid,c in w.cards.items() if c.printed_suit=='spade'); give(w,'P1',black)
        armor=pick(w,'仁王盾'); give(w,'P2',armor); w.command('equip',player='P2',uid=armor)
        eid=w.command('use_skill_card',player='P1',skill='奇袭',cards=[black],targets=['P2'])
        w.command('select_effect_card',player='P1',use_id=eid,uid=armor)
        self.assertEqual(w.locate(black)[0],'DISCARD_PILE')
        self.assertEqual(w.locate(armor)[0],'DISCARD_PILE')
        self.assertNotIn('armor',w.players['P2'].equipment_slots)
        self.assertEqual(w.digest(),w.replay().digest())

    def test_liuli_discard_and_redirect_before_new_target_confirmation(self):
        w=GameWorld([tid('黄盖'),tid('大乔'),tid('黄盖'),tid('黄盖')],strict=False,card_rules=False)
        w.command('enable_standard_rules',player='P2')
        w.command('start_match'); w.command('start_turn',player='P1'); w.command('start_phase',phase='PLAY')
        slash=pick(w,'杀'); give(w,'P1',slash); cost=w.cards_in('P2','手牌')[0]
        w.command('use_card',player='P1',uid=slash,targets=['P2'],skill_choices=answers(w,'P2','流离',[{'activate':True,'cards':[cost],'target':'P3'}]))
        self.assertEqual(w.response_windows[-1].responder,'P3')
        w.command('respond',window_id=w.response_windows[-1].window_id)
        self.assertEqual(w.players['P2'].hp,w.players['P2'].max_hp)
        self.assertEqual(w.players['P3'].hp,3)
        self.assertEqual(w.locate(cost)[0],'DISCARD_PILE')
        self.assertEqual(w.digest(),w.replay().digest())

    def test_tongji_choice_belongs_original_target_and_gifts_to_owner(self):
        w=GameWorld([tid('黄盖'),tid('黄盖'),tid('袁术'),tid('黄盖')],strict=False,card_rules=False)
        w.command('enable_standard_rules',player='P3')
        w.command('start_match'); w.command('start_turn',player='P1'); w.command('start_phase',phase='PLAY')
        slash=pick(w,'杀'); give(w,'P1',slash); gift=w.cards_in('P2','手牌')[0]
        w.command('use_card',player='P1',uid=slash,targets=['P2'],skill_choices=answers(w,'P2','同疾',[{'activate':True,'cards':[gift]}],skill_owner='P3'))
        self.assertEqual(w.locate(gift),('HAND','P3',None))
        self.assertEqual(w.response_windows[-1].responder,'P3')
        w.command('respond',window_id=w.response_windows[-1].window_id)
        self.assertEqual(w.players['P2'].hp,4)
        self.assertEqual(w.players['P3'].hp,w.players['P3'].max_hp-1)
        self.assertEqual(w.digest(),w.replay().digest())

    def test_luoshen_black_gain_repeat_then_red_stop(self):
        w=setup(tid('甄姬'),phase=None)
        black=top(w,'spade',2); red=next(uid for uid,c in w.cards.items() if c.printed_suit=='heart')
        w.command('move_cards',uids=black+[red],zone='DRAW_PILE',top=True)
        n=len(w.cards_in('P1','手牌'))
        w.command('start_phase',phase='PREPARE',skill_choices=answers(w,'P1','洛神',[True,True,True]))
        self.assertEqual(len(w.cards_in('P1','手牌')),n+2)
        self.assertTrue(all(w.locate(c)==('HAND','P1',None) for c in black))
        self.assertEqual(w.locate(red)[0],'DISCARD_PILE')
        self.assertEqual(w.digest(),w.replay().digest())

    def test_tieqi_red_no_dodge_black_gain(self):
        for suit in ('heart','spade'):
            w=setup(tid('马超'))
            uid=top(w,suit)[0]; slash=pick(w,'杀')
            if slash==uid:
                slash=next(c for c,v in w.cards.items() if v.printed_name=='杀' and c!=uid)
            give(w,'P1',slash)
            w.command('use_card',player='P1',uid=slash,targets=['P2'],skill_choices=answers(w,'P1','铁骑',[True]))
            if suit=='heart':
                self.assertFalse(w.response_windows); self.assertEqual(w.players['P2'].hp,3)
            else:
                self.assertEqual(w.locate(uid),('HAND','P1',None)); self.assertTrue(w.response_windows)
            self.assertEqual(w.digest(),w.replay().digest())

    def test_guicai_played_replacement_discard_old_and_recompute(self):
        w=setup(tid('司马懿'))
        old=top(w,'spade')[0]
        replacement=next(uid for uid,c in w.cards.items() if c.printed_suit=='heart'); give(w,'P1',replacement)
        result=w.command('judge',player='P2',skill_choices=answers(w,'P1','鬼才',[{'activate':True,'cards':[replacement]}]))
        self.assertEqual(result['suit'],'heart')
        self.assertEqual(result['card'],replacement)
        self.assertEqual(w.locate(old)[0],'DISCARD_PILE')
        self.assertTrue(any(e.event_type=='CARD_PLAY' and e.card==replacement for e in w.events))
        self.assertEqual(w.digest(),w.replay().digest())

    def test_ganglie_source_discard_and_source_absent(self):
        w=setup(tid('夏侯惇'))
        top(w,'spade'); costs=w.cards_in('P2','手牌')[:2]
        choices=answers(w,'P1','刚烈',[True]); choices.update(answers(w,'P2','刚烈',[{'operation':'discard','cards':costs}],skill_owner='P1'))
        w.command('damage',source='P2',target='P1',amount=1,skill_choices=choices)
        self.assertTrue(all(w.locate(c)[0]=='DISCARD_PILE' for c in costs))
        top(w,'spade')
        w.command('damage',source=None,target='P1',amount=1,skill_choices=answers(w,'P1','刚烈',[True]))
        self.assertEqual(w.digest(),w.replay().digest())

    def test_ganglie_insufficient_hand_can_take_damage(self):
        w=setup(tid('夏侯惇'))
        w.command('move_cards',uids=w.cards_in('P2','手牌'),zone='DISCARD_PILE',reason='discard')
        top(w,'spade'); choices=answers(w,'P1','刚烈',[True]); choices.update(answers(w,'P2','刚烈',['damage'],skill_owner='P1'))
        w.command('damage',source='P2',target='P1',amount=1,skill_choices=choices)
        self.assertEqual(w.players['P2'].hp,3)
        self.assertEqual(w.digest(),w.replay().digest())

    def test_jianxiong_used_card_acquired_same_name_once_and_phase_reset(self):
        w=setup(tid('曹操'))
        slash=pick(w,'杀'); give(w,'P1',slash)
        w.command('use_card',player='P1',uid=slash,targets=['P2'])
        w.command('respond',window_id=w.response_windows[-1].window_id,skill_choices=answers(w,'P1','奸雄',[True]))
        self.assertEqual(w.locate(slash),('HAND','P1',None))
        w.command('add_modifier',property='slash_limit',value=3,player='P1',expires='TURN_END')
        w.command('use_card',player='P1',uid=slash,targets=['P2'])
        w.command('respond',window_id=w.response_windows[-1].window_id)
        self.assertEqual(w.locate(slash)[0],'DISCARD_PILE')
        w.command('end_phase'); w.command('end_turn'); w.command('start_turn',player='P1'); w.command('start_phase',phase='PLAY')
        give(w,'P1',slash); w.command('use_card',player='P1',uid=slash,targets=['P2'])
        w.command('respond',window_id=w.response_windows[-1].window_id,skill_choices=answers(w,'P1','奸雄',[True]))
        self.assertEqual(w.locate(slash),('HAND','P1',None))
        self.assertEqual(w.digest(),w.replay().digest())

    def test_jianxiong_does_not_trigger_for_non_use_damage(self):
        w=setup(tid('曹操'))
        slash=pick(w,'杀')
        w.command('damage',source='P1',target='P2',amount=1,card=slash)
        self.assertNotEqual(w.locate(slash),('HAND','P1',None))

    def test_yiji_per_damage_point_distribute_top_cards(self):
        w=setup(tid('郭嘉'))
        before=[len(w.cards_in(p,'手牌')) for p in ('P1','P2','P3')]
        w.command('damage',source='P2',target='P1',amount=2,skill_choices=answers(w,'P1','遗计',[
            {'activate':True,'allocation':['P1','P2']},{'activate':True,'allocation':['P3','P3']}]))
        self.assertEqual([len(w.cards_in(p,'手牌')) for p in ('P1','P2','P3')],[before[0]+1,before[1]+1,before[2]+2])
        views=[e for e in w.events if e.event_type=='PRIVATE_VIEW']
        self.assertEqual(len(views),2)
        self.assertTrue(all(e.payload['visible_to']==['P1'] for e in views))
        self.assertEqual(w.digest(),w.replay().digest())

    def test_yiji_private_view_choice_is_exposed_without_silent_allocation(self):
        w=setup(tid('郭嘉')); before=w.digest()
        with self.assertRaises(SkillChoiceRequired) as raised:
            w.command('damage',source='P2',target='P1',amount=1,skill_choices=answers(w,'P1','遗计',[True]))
        self.assertEqual(raised.exception.request['type'],'allocate_viewed_cards')
        self.assertEqual(len(raised.exception.request['cards']),2)
        self.assertEqual(before,w.digest())
        w.command('damage',source='P2',target='P1',amount=1,skill_choices=answers(w,'P1','遗计',[True,['P1','P2']]))
        self.assertEqual(w.digest(),w.replay().digest())

    def test_all_26_can_load_with_full_skill_registration_in_rule_slice(self):
        index=json.loads((ROOT/'武将建模/角色索引.json').read_text(encoding='utf8'))
        for row in index['characters']:
            if not row['template_id'].startswith('标/'): continue
            w=GameWorld([row['template_id'],tid('黄盖'),tid('黄盖'),tid('黄盖')])
            own=[key for key in w.standard_runtime.installed if key[0]=='P1']
            self.assertEqual(len(own),row['skill_count'])
            self.assertEqual(w.match_state['coverage'],'RULE_SLICE')

    def test_changed_source_and_program_are_rejected_at_install(self):
        for field,value in [('source_text','changed'),('executable_ir',{})]:
            w=GameWorld([tid('刘备'),tid('黄盖'),tid('黄盖'),tid('黄盖')],strict=False,card_rules=False)
            w.templates[tid('刘备')]['skills'][0][field]=value
            with self.assertRaises(UnsupportedRule):
                w.command('enable_standard_rules',player='P1')
            self.assertFalse(w.standard_runtime.installed)


if __name__=='__main__': unittest.main()
