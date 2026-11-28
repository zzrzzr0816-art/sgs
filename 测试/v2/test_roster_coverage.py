"""W19 全武将覆盖验收。

规范要求（W19）：72 名武将逐个检查 IR 是否完整、动作是否能执行、算法是否能
产生合法决策；极系列 27 名作为深度优化重点。

验收口径：

1. `运行角色索引.json` 的全部角色 IR 完整（技能契约、分支/结算 IR 路径、
   card_needs 结构）；
2. 每名角色都能在真实对局中产生合法决策，动作必须属于规则引擎给出的集合，
   搜索不得记录规则错误；
3. 每名角色都要覆盖到出牌阶段，而不是只走完强制阶段推进；
4. 极系列在更长的决策窗口里不出现 FALLBACK，且确实进入搜索。
"""
import unittest

from 决策引擎.v2.adapter.simulator_adapter import SimulatorAdapter
from 决策引擎.v2.verification.roster import (
    DEEP_SERIES,
    check_character,
    coverage_config,
    load_roster,
    series_of,
    verify_roster,
)

DECISIONS = 12
DEEP_DECISIONS = 14


class RosterCoverageTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.roster = load_roster()
        cls.report = verify_roster(SimulatorAdapter(), config=coverage_config(),
                                   decisions=DECISIONS,
                                   deep_decisions=DEEP_DECISIONS)

    def test_roster_matches_reviewed_index(self):
        series = self.report['series']
        deep = len([row for row in self.roster
                    if row['template_id'].startswith(DEEP_SERIES)])
        self.assertEqual(self.report['characters'], len(self.roster))
        self.assertEqual(len(self.roster), len(load_roster()))
        self.assertEqual(series.get(DEEP_SERIES), deep)
        self.assertEqual(sum(series.values()), len(self.roster))

    def test_every_character_ir_is_complete(self):
        issues = self.report['irIssues']
        self.assertEqual(issues, {}, msg=f'IR 不完整：{issues}')
        for runtime in self.roster:
            self.assertEqual(check_character(runtime), [],
                             msg=runtime['template_id'])

    def test_every_character_produces_legal_decisions(self):
        self.assertEqual(self.report['executionFailures'], {})
        self.assertEqual(self.report['missingPlay'], [],
                         msg='以下角色未覆盖出牌阶段：'
                             f"{self.report['missingPlay']}")
        self.assertTrue(all(steps >= DECISIONS
                            for steps in self.report['steps'].values()),
                        msg=self.report['steps'])

    def test_deep_series_never_falls_back(self):
        self.assertEqual(self.report['deepFailures'], {})
        self.assertEqual(self.report['deepFallbacks'], {})
        deep_steps = self.report['deepSteps']
        self.assertEqual(len(deep_steps), len([row for row in self.roster
                                               if row['template_id'].startswith(DEEP_SERIES)]))
        self.assertTrue(all(steps >= DEEP_DECISIONS
                            for steps in deep_steps.values()),
                        msg=deep_steps)
        deep_sources = {source for values in self.report['deepSources'].values()
                        for source in values}
        self.assertIn('SEARCH', deep_sources,
                      msg='极系列深度段没有进入搜索')

    def test_skill_candidates_are_reachable(self):
        counts = self.report['skillSemantics']
        self.assertGreater(sum(counts.values()), 0)
        self.assertGreaterEqual(sum(1 for value in counts.values() if value), 10)
        kinds = {kind for values in self.report['kinds'].values()
                 for kind in values}
        self.assertIn('ACTIVATE_SKILL', kinds)
        self.assertIn('USE_CARD', kinds)


if __name__ == '__main__':
    unittest.main()
