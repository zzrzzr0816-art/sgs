"""Tests of the diagnostic harness; these are not algorithm-acceptance tests."""
from pathlib import Path
from tempfile import TemporaryDirectory

from 决策引擎.v2.vanilla_test.vanilla_roster import build_model_root
from 脚本.v3_phase1_scenarios import CASES, fixture, run_all


def test_isolated_fixed_setups_have_no_character_skills():
    with TemporaryDirectory() as directory:
        root = build_model_root(Path(directory))
        for name in CASES:
            world, actor = fixture(name, root)
            obs = world.observe(actor)
            assert all(not p['skills'] for p in obs['players'].values())
            assert obs['phase']['phase'] == 'PLAY'
            assert obs['turn']['actor'] == actor
            assert obs['players']['P2'].get('hand') is None


def test_report_preserves_six_real_results_and_failures():
    report = run_all(samples=1, beam=4, depth=2)
    assert [row['case'] for row in report['cases']] == list(CASES)
    assert report['passed'] == sum(row['check']['passed'] for row in report['cases'])
    assert report['total'] == 6
    for row in report['cases']:
        assert 'error' not in row, row
        assert row['before']['players']['P2']['hand'] is None
        assert row['selected']['action_id']
        assert row['rankings']
        assert row['settlement_complete']
        assert not row['isolation_problems']
        assert isinstance(row['check']['passed'], bool)
    # At two steps no route can show slash -> wine -> slash. A shallower
    # implementation must report that limitation rather than count it as pass.
    wine = next(row for row in report['cases'] if row['case'] == 'wine_multislash')
    assert wine['check']['passed'] is False



def test_team_check_cannot_accept_an_unselected_candidate():
    from 脚本.v3_phase1_scenarios import evaluate
    with TemporaryDirectory() as directory:
        world, actor = fixture('teammate_first', build_model_root(Path(directory)))
        actions = world.legal_actions(actor)
        selected = next(a for a in actions if a['type'] == 'END_PLAY_PHASE')
        slash = next(a for a in actions if a['type'] == 'USE_CARD' and a['parameters'].get('targets') == ['P3'])
        fake_followup = dict(slash, actor='P1', action_id='sample-p1')
        report = {'rankings': [
            {'action': selected, 'sample_routes': [[selected]], 'team_rollout': {'completed': False}},
            {'action': slash, 'sample_routes': [[slash]], 'team_rollout': {'completed': True,
                'sample_routes': [[slash, fake_followup]]}},
        ]}
        settle = [{'actor': 'P3', 'type': 'RESPOND', 'card': '闪'}]
        check = evaluate('teammate_first', selected, report, actions, world, {}, settle)
        assert not check['passed']
