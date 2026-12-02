"""引擎模糊测试回归：这些随机对局曾暴露跨技能/引擎缺陷，修复后必须能跑完。

每个用例对应一类真实缺陷（见注释），用固定种子与随机合法动作复现。
"""
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from 脚本.引擎模糊测试 import run_one

CASES = [
    # 谋黄月英·奇才：目标不是自己时，手牌装备未先交给目标，装备结算全失败。
    (17, ['界限/将2界/界曹彰', '万象/兑/步骘', '限定/谋/谋黄月英', '限定/SP/SP赵云']),
    # 夏侯霸·挑衅：目标手里有【杀】但已不符合次数/距离时仍询问出杀。
    (33, ['界限/标界/界黄月英', '限定/谋/谋周瑜', '极/才/极大乔', '万象/震/夏侯霸']),
    # 钟繇·活墨：选择回放时材料已不在手，旧实现直接抛错导致决策层停摆。
    (122, ['界限/标界/界刘备', '限定/杰/张让', '一将/将5/钟繇', '限定/杰/黄皓']),
    # 界夏侯渊·神速 + 乐不思蜀：技能续接就绪时窗口响应者被误判为唯一行动者。
    (148, ['界限/火界/界颜良文丑', '界限/风界/界夏侯渊', '限定/谋/谋祝融',
           '志/立/志徐氏']),
]


class EngineFuzzRegressionTests(unittest.TestCase):
    def _run(self, seed, lineup):
        result = run_one((seed, lineup, 1500, seed * 31 + 7))
        self.assertIsNone(result["error"], result["error"])
        self.assertNotIn(result["status"], ("CRASH", "STUCK_NO_ACTOR",
                                           "STUCK_NO_ACTIONS"),
                         f"seed={seed} status={result['status']}")
        self.assertTrue(result["ended"], f"seed={seed} 对局未结束")

    def test_regressions_all_complete(self):
        failures = []
        for seed, lineup in CASES:
            try:
                self._run(seed, lineup)
            except AssertionError as error:
                failures.append(str(error))
        self.assertEqual(failures, [], "\n".join(failures))


if __name__ == "__main__":
    unittest.main()
