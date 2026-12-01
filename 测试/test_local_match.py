"""本地完整对局回归：只跑本地世界模型，不启动影子引擎、不调用远端模型。"""
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from 脚本.本地完整对局 import run_match


class LocalMatchTests(unittest.TestCase):
    def test_local_match_completes_without_engine(self):
        result = run_match(
            generals=["标/主/刘备", "标/虎/张飞", "标/虎/赵云", "标/主/孙权"],
            seed=17, decision_ms=1, max_nodes=8, max_steps=4000,
            policy_kind="first")
        self.assertIsNone(result["error"], result["error"])
        self.assertTrue(result["ended"], "本地对局未结束")
        self.assertIn(result["winner"], (0, 1))
        self.assertGreater(result["steps"], 20)
        self.assertEqual(result["digest"], result["replay_digest"])

    def test_local_match_with_newly_modeled_generals(self):
        result = run_match(
            generals=["一将/将5/钟繇", "极/智/极荀彧", "一将/将4/沮授",
                      "志/立/志孙权"],
            seed=3, decision_ms=1, max_nodes=8, max_steps=4000,
            policy_kind="first")
        self.assertIsNone(result["error"], result["error"])
        self.assertTrue(result["ended"], "新武将本地对局未结束")
        self.assertIn(result["winner"], (0, 1))


if __name__ == "__main__":
    unittest.main()
