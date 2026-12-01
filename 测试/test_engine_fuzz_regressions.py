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
    # 朱灵·战意：转化【杀】时把“无合法目标/次数已用尽”的候选也拿去询问，
    # 导致选择回放全部失败、决策层无法继续。
    (5, ['万象/艮/朱灵', '限定/竹/刘伶', '神话/风/魏延', '一将/将2/刘表']),
    # 志曹节·向义：角色死亡后仍触发“摸两张”，触发 Invalid draw。
    (7, ['限定/始/刘巴', '志/悖/志曹节', '标/虎/马超', '界限/将1界/界于禁']),
    # 谋黄月英·奇才：目标不是自己时，手牌装备未先交给目标，装备结算全失败。
    (17, ['界限/将2界/界曹彰', '万象/兑/步骘', '限定/谋/谋黄月英', '限定/SP/SP赵云']),
    # 极黄月英·妙笔：选定模式后用牌使事件栈不平衡；需回滚未关闭事件。
    (28, ['标/虎/张飞', '万象/坤/甘夫人', '极/才/极黄月英', '极/才/极孔融']),
    # 夏侯霸·挑衅：目标手里有【杀】但已不符合次数/距离时仍询问出杀。
    (33, ['界限/标界/界黄月英', '限定/谋/谋周瑜', '极/才/极大乔', '万象/震/夏侯霸']),
    # 诸葛恪·黩武 + 多人同时濒死：嵌套濒死挂起后无人可操作（死锁）。
    (35, ['标/谋/吕蒙', '万象/乾/诸葛恪', '志/憾/志伏皇后', '万象/兑/杨阜']),
    # 钟繇·活墨：选择回放时材料已不在手，旧实现直接抛错导致决策层停摆。
    (122, ['界限/标界/界刘备', '限定/杰/张让', '一将/将5/钟繇', '限定/杰/黄皓']),
    # 界夏侯渊·神速 + 乐不思蜀：技能续接就绪时窗口响应者被误判为唯一行动者，
    # 实际应让技能持有者续接，否则对局停摆。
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
