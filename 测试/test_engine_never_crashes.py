"""引擎“永不崩溃”契约回归：集成缺陷只能降级为跳过并记录诊断，绝不能中断对局。

覆盖：
- 已知技能选择无解场景（张星彩、张翼等）必须变成 SKILL_ABORT 诊断并继续跑完；
- 随机对局样本不得出现 CRASH / ENGINE_DEFECT（引擎级安全兜底生效）。
"""
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from 脚本.引擎模糊测试 import run_one


class EngineNeverCrashTests(unittest.TestCase):
    def _run(self, seed, lineup, max_steps=1500):
        return run_one((seed, lineup, max_steps, seed * 31 + 7))

    def test_known_no_solution_choices_degrade_to_skip(self):
        cases = [
            (331, ['万象/乾/张星彩', '极/武/极孙策', '界限/标界/界关羽',
                   '限定/竹/嵇康']),
            (360, ['一将/将2/荀攸', '界限/标界/界夏侯惇', '万象/艮/吕凯',
                   '万象/震/张翼']),
        ]
        for seed, lineup in cases:
            with self.subTest(seed=seed):
                result = self._run(seed, lineup)
                self.assertEqual(result["status"], "OK", result.get("error"))
                self.assertTrue(result["ended"], f"seed={seed} 对局未结束")
                self.assertEqual(result["defects"], 0)
                self.assertGreater(len(result["skips"]), 0,
                                   "已知无解选择应记录为 SKILL_ABORT 诊断")

    def test_random_matches_have_no_crash_or_defect(self):
        cases = [
            (5, ['万象/艮/朱灵', '限定/竹/刘伶', '神话/风/魏延',
                 '一将/将2/刘表']),
            (7, ['限定/始/刘巴', '志/悖/志曹节', '标/虎/马超',
                 '界限/将1界/界于禁']),
            (28, ['标/虎/张飞', '万象/坤/甘夫人', '极/才/极黄月英',
                  '极/才/极孔融']),
            (35, ['标/谋/吕蒙', '万象/乾/诸葛恪', '志/憾/志伏皇后',
                  '万象/兑/杨阜']),
        ]
        failures = []
        for seed, lineup in cases:
            result = self._run(seed, lineup)
            if result["status"] != "OK" or not result["ended"] or result["defects"]:
                failures.append(
                    f"seed={seed} status={result['status']} "
                    f"ended={result.get('ended')} "
                    f"defects={result.get('defects')} error={result.get('error')}")
        self.assertEqual(failures, [], "\n".join(failures))


if __name__ == "__main__":
    unittest.main()
