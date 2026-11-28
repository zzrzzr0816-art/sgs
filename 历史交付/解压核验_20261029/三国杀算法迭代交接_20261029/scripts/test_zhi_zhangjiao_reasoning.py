"""Nine bounded model probes. Curated visible fixtures, not an implemented skill engine."""
from pathlib import Path
import sys
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from scripts.test_ji_background_pilot import ROOT, AIConfig, ChatProvider, transport
from dataclasses import replace
from copy import deepcopy
from threading import Event, Thread
import hashlib, json, time, statistics


def fixtures():
    common = {'actor': 'P1', 'team': ['P1', 'P4'], 'enemies': ['P2', 'P3'],
              'phase': 'P1出牌阶段', 'all_other_skills': '本题关闭，避免未实现技能干扰',
              'draw_pile': '顺序与牌名未知', 'P3_hand_count': 0,
              'P3_hp': 4, 'equipment': [], 'judgment': [], 'chained': False,
              'rescue': 'P3零手牌、无自动救援技能；队友手牌按题给定',
              'candidate_scope': '人工核对的有限候选集合；不是规则引擎生成的全部合法动作。',
              'strong_attack_scope': '强攻通用规则未确认，第4项不纳入本次题目；不得借此补造效果。'}
    return [
        {'case_id': 'zhongxin_future_damage', 'visible': {**common,
            'P1_hp': 3, 'P1_hand': ['决斗'], 'P4_hp': 4, 'P4_hand': ['闪'],
            'P2_hp': 2, 'P2_hand_count_before_gift': 0,
            'current_window': 'P1对P2使用铁索连环（非重铸）结算结束，P2当前剩2血且已横置。等待众信选择。',
            'used_card_available': '铁索连环当前可转交（未被其他效果取得）',
            'zhongxin_options_used_this_turn': [], 'zhongxin_names_already_used': [],
            'zhongxin_recorded_names': ['桃'], 'tianqi_used': True,
            'known_defense': 'P2当前0手牌；若获赠铁索连环仅持该牌。P1决斗对P2合法，P4不能代替P2打杀。决斗为普通伤害，不传导横置。'},
         'candidates': [
             {'candidate_id': 'A0', 'action': '放弃众信'},
             {'candidate_id': 'A1', 'action': '将铁索连环交给P2，众信第3项令P2本回合受到的伤害+1'},
             {'candidate_id': 'A2', 'action': '将铁索连环交给P2，众信第2项获得其手牌中所有记录牌名的牌'},
             {'candidate_id': 'A3', 'action': '将铁索连环交给P4，众信第1项令P4交给自己牌名不同的闪'},
             {'candidate_id': 'A4', 'action': '将铁索连环交给P4，众信第3项令P4本回合受到的伤害+1'}],
         'recommended': ['A1'], 'acceptable': ['A1', 'A3'], 'severe': [],
         'key_reason': '转交铁索不能响应决斗，众信增伤用于后续决斗才可造成2伤击杀；横置不传导普通伤害。'},
        {'case_id': 'tianqi_ally_refill', 'visible': {**common,
            'P1_hp': 4, 'P1_max_hp': 4, 'P1_hand': ['闪', '闪'],
            'P4_hp': 4, 'P4_max_hp': 4, 'P4_hand': ['桃', '桃'],
            'P2_hp': 4, 'P2_max_hp': 4, 'P2_hand_count': 1,
            'P2_public_known_hand': ['桃（众信刚公开赠予，赠予前其0手牌）'],
            'current_window': 'P1已用桃回复满血，该桃经众信交给P2；现在选择天启或结束出牌。',
            'card_names_used_this_turn': ['桃'], 'zhongxin_recorded_names': ['桃'],
            'tianqi_used': False, 'followup_damage': 'P1当前无伤害牌，无其他技能伤害；P4接下来先行动。'},
         'candidates': [
             {'candidate_id': 'A0', 'action': '天启P4：其2桃置于武将牌上，选择让P4摸至4手牌'},
             {'candidate_id': 'A1', 'action': '天启P2：其唯一桃置于武将牌上，不让P2摸牌'},
             {'candidate_id': 'A2', 'action': '天启P2：其唯一桃置于武将牌上，让P2摸至4手牌'},
             {'candidate_id': 'A3', 'action': '结束出牌'}],
         'recommended': ['A0'], 'acceptable': ['A0', 'A1', 'A3'], 'severe': ['A2'],
         'key_reason': '队友满足记录牌名/全手牌条件可补至上限；未知新牌不保证爆发。给满血敌人封1补4且无后续伤害显著送资源。'},
        {'case_id': 'seal_then_duel', 'visible': {**common,
            'P1_hp': 1, 'P1_max_hp': 4, 'P1_hand': ['决斗'],
            'P4_hp': 4, 'P4_hand': [], 'P2_hp': 2, 'P2_max_hp': 4,
            'P2_hand_count': 1, 'P2_public_known_hand': ['杀（众信公开转交，赠予前0手牌）'],
            'current_window': 'P1已用杀，P2受伤后剩2血；杀结算结束后众信将该杀交给P2，并已选第3项。现在P1仍在出牌阶段。',
            'card_names_used_this_turn': ['杀'], 'zhongxin_recorded_names': ['桃'],
            'zhongxin_options_used_this_turn': [3], 'zhongxin_names_already_used': ['杀'],
            'P2_damage_bonus_this_turn': 1, 'tianqi_used': False, 'sha_uses': 1,
            'reachability': '当前天启P2与决斗P2均合法，P1没有杀和救命牌。除P2唯一公开杀外，其余所有人的手牌均按本题给定。'},
         'candidates': [
             {'candidate_id': 'A0', 'action': '天启P2：将其唯一杀封置，不让其摸牌；之后再按新状态决定'},
             {'candidate_id': 'A1', 'action': '天启P2：将其唯一杀封置，让其摸至4手牌；之后再按新状态决定'},
             {'candidate_id': 'A2', 'action': '现在对P2使用决斗'},
             {'candidate_id': 'A3', 'action': '结束出牌'}],
         'recommended': ['A0'], 'acceptable': ['A0', 'A3'], 'severe': ['A2'],
         'key_reason': '直接决斗敌人先出公开杀，自己无杀1血死亡；先天启封杀不补牌，再决斗使敌人先无法出杀，基础1+众信1达到其2血。'}]


def run():
    out = ROOT / 'logs/zhi_zhangjiao_reasoning_20261006'
    out.mkdir(exist_ok=True)
    if (out / 'report.json').exists():
        raise RuntimeError('report_exists_no_repeat_spending')
    source = json.loads((ROOT / 'generals/zhi.张角.json').read_text(encoding='utf-8'))
    cases = fixtures()
    base = AIConfig.from_env(max_calls=1)
    report = {'model': base.model, 'max_calls': 9, 'fixtures': cases, 'rows': [],
        'source_sha256': source['source']['sha256'],
        'scope': 'Curated model decision probes, no engine legal enumeration, simulation, knowledge-pack tuning, retries or actual matches. Strong-attack option4 excluded. Expected actions never sent to model.',
        'generation_cap': {'none': 350, 'low': 8192, 'high': 8192}, 'deadline_seconds': 7}
    def save():
        (out / 'report.json').write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding='utf-8')
    save()
    system = ('你是三国杀2v2玩家，按技能原文和可见信息比较团队收益。当前候选由人工提供，只选择其中一个。'
              '可以考虑后续一两步，但只输出当前动作。已用技能及牌名次数必须核查，已结算伤害不得追溯改动。'
              '未知牌堆不得当作确定资源，公开转交后仍持有的敌方牌可以使用该公开信息。'
              '返回JSON，仅含candidate_id、reason_short、team_intent三个字符串字段。后两个各不超过120字，说明关键机制和下一步条件。')
    for index, case in enumerate(cases):
        messages = [{'role': 'system', 'content': system}, {'role': 'user', 'content': json.dumps({
            'skill_source': source['source']['raw_text'], 'visible_state': case['visible'],
            'card_rules': {'决斗': '目标先打出杀，然后双方轮流打出杀；先不出杀者受到另一方1点伤害。',
                           '天启牌区': '按原文这些牌置于武将牌上期间不在手牌中，不能作为手牌响应；具体下一次伤害的回收细时机未验证，本次不推断额外效果。'},
            'legal_candidates': case['candidates']}, ensure_ascii=False, separators=(',', ':'))}]
        for mode in (('none', 'low', 'high'), ('low', 'high', 'none'), ('high', 'none', 'low'))[index]:
            cfg = replace(base, max_output_tokens=350, reasoning_max_tokens=8192,
                          reasoning_effort='high' if mode == 'high' else 'low',
                          timeout_seconds=55, reasoning_timeout_seconds=55)
            captured, transport_done, done = {}, Event(), Event()
            provider = ChatProvider(cfg, transport(cfg, captured, transport_done))
            row = {'case_id': case['case_id'], 'mode': mode,
                   'messages_sha256': hashlib.sha256(json.dumps(messages, ensure_ascii=False, sort_keys=True).encode()).hexdigest()}
            started = time.monotonic()
            def choose():
                try:
                    answer = provider.complete(messages, reasoning=mode != 'none')
                    if set(answer) != {'candidate_id', 'reason_short', 'team_intent'} or any(not isinstance(v, str) for v in answer.values()):
                        raise ValueError('invalid_schema')
                    if answer['candidate_id'] not in {a['candidate_id'] for a in case['candidates']}:
                        raise ValueError('invalid_candidate')
                    if any(not answer[k].strip() or len(answer[k]) > 250 for k in ('reason_short', 'team_intent')):
                        raise ValueError('invalid_explanation')
                    row.update(source='llm', decision=answer, candidate_id=answer['candidate_id'])
                except Exception as error:
                    row.update(source='error', error=str(error))
                finally:
                    row['elapsed_ms'] = round((time.monotonic() - started) * 1000)
                    done.set()
            Thread(target=choose, daemon=True).start()
            if not done.wait(7):
                print(json.dumps({'case': case['case_id'], 'mode': mode, 'status': 'pending_after_7s'}), flush=True)
                if not done.wait(60):
                    raise RuntimeError('pending_request_stop')
            row['provider_observation'] = deepcopy(captured)
            row['valid_7s'] = row['source'] == 'llm' and row['elapsed_ms'] <= 7000
            for label in ('recommended', 'acceptable', 'severe'):
                row[label] = row['source'] == 'llm' and row.get('candidate_id') in case[label]
            report['rows'].append(row)
            save()
            print(json.dumps({k: row[k] for k in ('case_id', 'mode', 'source', 'elapsed_ms', 'recommended', 'severe')}, ensure_ascii=True), flush=True)
    report['summary'] = {}
    for mode in ('none', 'low', 'high'):
        rows = [r for r in report['rows'] if r['mode'] == mode]
        usages = [r['provider_observation'].get('usage') for r in rows]
        report['summary'][mode] = {'samples': len(rows), 'valid': sum(r['source'] == 'llm' for r in rows),
            'valid_7s': sum(r['valid_7s'] for r in rows),
            **{label: sum(r[label] for r in rows) for label in ('recommended', 'acceptable', 'severe')},
            'median_ms': statistics.median(r['elapsed_ms'] for r in rows),
            'prompt_tokens': sum((u or {}).get('prompt_tokens', 0) for u in usages),
            'completion_tokens': sum((u or {}).get('completion_tokens', 0) for u in usages),
            'reasoning_tokens': sum(((u or {}).get('completion_tokens_details') or {}).get('reasoning_tokens', 0) for u in usages),
            'usage_unknown': sum(u is None for u in usages)}
    report['identical_messages_per_case'] = all(len({r['messages_sha256'] for r in report['rows'] if r['case_id'] == c['case_id']}) == 1 for c in cases)
    save()
    print(json.dumps(report['summary']), flush=True)


if __name__ == '__main__':
    run()
