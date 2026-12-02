"""技能选择无解（SKILL_ABORT）回归：这些场景曾因询问了不可执行的选项而被迫跳过。

修复后要求：对局正常结束，且不再产生任何 SKILL_ABORT / ENGINE_DEFECT。
"""
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from 脚本.引擎模糊测试 import run_one

CASES = [
    # 刘协·密诏：拼点后的视为出杀因距离/次数不合法，改为失败不结算。
    (524, ['万象/震/刘协', '限定/始/张昌蒲', '神话/阴/王基', '界限/将2界/界刘表']),
    # 界孙尚香/极孙尚香·枭捷：虚拟【酒】次数用尽、虚拟【杀】超出距离仍被询问。
    (527, ['界限/标界/界孙尚香', '极/武/极孙尚香', '一将/将1/吴国太', '限定/谋/谋诸葛亮']),
    # 神周瑜·业炎：单目标分配>1 需要四花色，不满足时方案不可执行。
    (542, ['极/权/极袁绍', '神话/神/神周瑜', '极/智/极王异', '万象/巽/李傕']),
    # 极曹丕·朝威：恩赦点数加成越界（13 封顶）。
    (545, ['限定/谋/谋甄姬', '标/猛/黄盖', '极/权/极曹丕', '万象/艮/星徐晃']),
    # 星魏延·孤厉：杀次数用尽仍询问目标。
    (576, ['界限/将4界/界孙鲁班', '志/悖/志曹操', '一将/将3/简雍', '万象/兑/星魏延']),
    (601, ['万象/离/关银屏', '限定/始/张昌蒲', '万象/兑/星魏延', '限定/始/卞夫人']),
    # 吕凯·图南：牌堆顶牌不在手牌时直接使用被拒绝 / 无距离限制未放开。
    (612, ['万象/艮/吕凯', '极/智/极鲁肃', '限定/杰/黄皓', '界限/将4界/界蔡夫人']),
    # 诸葛恪·傲才：响应窗口触发器内直接 respond 不被引擎支持。
    (703, ['界限/将2界/界廖化', '限定/SP/SP徐庶', '万象/坤/何太后', '万象/乾/诸葛恪']),
    (738, ['极/才/极小乔', '万象/巽/孙寒华', '万象/乾/诸葛恪', '一将/将5/郭图逢纪']),
    # 郭皇后·矫诏：声明/主动使用只能响应使用的【闪】【无懈可击】。
    (709, ['限定/始/卞夫人', '万象/坤/赵统赵广', '神话/阴/王基', '限定/杰/郭皇后']),
    # 志伏皇后·祛僭：目标距离/杀次数不合法仍询问。
    (780, ['标/谋/司马懿', '志/憾/志伏皇后', '界限/将3界/界李儒', '万象/坎/刘繇']),
    # 张翼·执义：桃/酒未指定自己为目标 / 非法目标仍询问。
    (815, ['界限/标界/界许褚', '万象/震/张翼', '限定/谋/谋徐晃', '一将/将2/荀攸']),
    # 极荀攸·览策：不可行的【借刀杀人】仍被列为可选锦囊。
    (983, ['限定/谋/谋吕布', '神话/风/张角', '极/智/极荀攸', '万象/兑/司马师']),
    (1010, ['极/智/极荀攸', '万象/乾/鲍三娘', '标/猛/甘宁', '一将/将5/夏侯氏']),
]


class EngineAbortRegressionTests(unittest.TestCase):
    def test_no_more_skill_aborts(self):
        failures = []
        for seed, lineup in CASES:
            result = run_one((seed, lineup, 1500, seed * 31 + 7))
            if result["status"] != "OK" or not result["ended"]:
                failures.append(f"seed={seed} status={result['status']} "
                                f"ended={result.get('ended')} "
                                f"error={result.get('error')}")
                continue
            if result["defects"]:
                failures.append(f"seed={seed} 出现 {result['defects']} 个引擎缺陷")
            if result["skips"]:
                skills = {(s.get("skill"), s.get("choice_kind"))
                          for s in result["skips"]}
                failures.append(f"seed={seed} 仍有技能跳过: {sorted(skills)}")
        self.assertEqual(failures, [], "\n".join(failures))


if __name__ == "__main__":
    unittest.main()
