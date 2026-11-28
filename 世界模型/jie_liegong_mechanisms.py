"""界限突破·烈弓等杀相关机制。"""


def _use_event(w, ev):
    """从目标事件沿父链找到本次卡牌使用事件。"""
    seen = set()
    cur = ev
    while cur is not None and cur.event_id not in seen:
        seen.add(cur.event_id)
        if cur.event_type.startswith('CARD_USE') and (cur.payload.get('name') == '杀'):
            return cur
        cur = next((e for e in w.events if e.event_id == cur.parent_event), None)
    return None


def liegong_mark(rt, w, ctx, sid, node):
    """烈弓：指定目标后按手牌数与体力值分别施加禁闪、伤害+1、非锁定技失效。"""
    owner = ctx['owner']
    event = ctx['event']
    target = event.target
    if not target or target == owner or target not in w.players:
        return
    use = _use_event(w, event)
    cond_no_dodge = len(w.cards_in(owner, '手牌')) >= len(w.cards_in(target, '手牌'))
    cond_bonus = w.players[owner].hp <= w.players[target].hp
    if cond_no_dodge:
        event.payload['no_dodge'] = True
    if cond_bonus and use is not None:
        use.payload['liegong_bonus'] = use.payload.get('liegong_bonus', 0) + 1
    if cond_no_dodge and cond_bonus:
        character = w.players[target].character
        newly = []
        for skill in w.templates[character.template_id]['skills']:
            skill_id = skill['skill_id']
            if skill.get('skill_class') == 'LOCKED' or skill_id in character.disabled_skills:
                continue
            character.disabled_skills.append(skill_id)
            newly.append(skill_id)
        if newly:
            w.turn_marks[(target, '#liegong_disabled')] = newly


def liegong_restore(rt, w, ctx, sid, node):
    """回合结束时恢复被烈弓失效的非锁定技。"""
    for pid, player in w.players.items():
        marker = (pid, '#liegong_disabled')
        for skill_id in list(w.turn_marks.get(marker, [])):
            if skill_id in player.character.disabled_skills:
                player.character.disabled_skills.remove(skill_id)
        w.turn_marks.pop(marker, None)


EFFECTS = {'LIEGONG_MARK': liegong_mark, 'LIEGONG_RESTORE': liegong_restore}
