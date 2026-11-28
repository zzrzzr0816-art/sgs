from 屏幕桥接.skill_view import SkillView


def test_skill_view_reads_on_field_templates():
    view = SkillView({'LEFT': '限定/谋/谋孟获', 'RIGHT': '界限/林界/界祝融'})
    assert view.role_with('HUOSHOU') == 'LEFT'
    assert view.role_with('JUXIANG') == 'RIGHT'
    assert view.has('LEFT', 'HUOSHOU')
    assert view.skill_name('LEFT', 'HUOSHOU') == '祸首'
    assert view.skill_name('RIGHT', 'JUXIANG') == '巨象'
    assert view.role_with('QICAI') is None


def test_skill_view_only_uses_reviewed_programs():
    # 极祝融有名字“祝融”，但没有巨象技能，不应被当成巨象。
    view = SkillView({'RIGHT': '极/武/极祝融'})
    assert view.role_with('JUXIANG') is None
    assert view.role_with('HUOSHOU') is None


def test_skill_view_lists_loaded_skill_names():
    view = SkillView({'SELF': '限定/谋/谋黄月英'})
    assert '奇才' in view.describe()['SELF']


def test_skill_view_remaps_world_players_to_screen_roles():
    view = SkillView({'P1': '限定/谋/谋孟获', 'P4': '限定/谋/谋祝融'})
    roles = view.remap({'TOP': 'P1', 'RIGHT': 'P4'})
    assert roles.role_with('HUOSHOU') == 'TOP'
    assert roles.role_with('JUXIANG') == 'RIGHT'
    assert roles.role_with('QICAI') is None
