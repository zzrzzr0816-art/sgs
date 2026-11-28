# -*- coding: utf-8 -*-
"""dataset 信息隔离自检：§4 / §13 / §19 / §20 / §28-P3 / §29-C,D,J。

覆盖：
    - 隐藏信息「注入 → 必须被拒」：ground_truth / 真实手牌 / 牌堆顺序 / 未来事件 等键
      一旦混入样本即报 hidden_info_leak（防止未来真实手牌泄漏进模型输入）；
    - 合法字段不得误报：belief_state.opponent_hand_estimate（§13 估计）、
      provenance.split_seed（数据集元信息）必须放行（回归防误报）；
    - 时间因果：recent_events 不得含 line_no >= 决策点的未来事件；
    - decision_id 唯一性（§19-2）；
    - 按 match_id 切分：同一场比赛不得跨分片，且 seed 可复现（§20 / §29-J）；
    - ground_truth 物理隔离：仅写入独立 jsonl，train/eval/test.jsonl 不含隐藏信息键（§13）。

直接运行：python 测试/test_dataset_isolation.py
"""
from __future__ import annotations

import copy
import json
import pathlib
import sys
import tempfile

ROOT = pathlib.Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from sgs2v2.dataset import build_dataset, assign_splits  # noqa: E402
from sgs2v2.dataset.dataset_validator import DatasetValidator  # noqa: E402

CHECKS = 0


def check(cond: bool, msg: str) -> None:
    global CHECKS
    CHECKS += 1
    if not cond:
        raise AssertionError(msg)


def issues_of(sample: dict, kind: str) -> list:
    return [i for i in DatasetValidator().validate_one(sample) if i.check == kind]


def pick_real_sample(res) -> dict:
    for s in res.samples:
        if s.get("recent_events") and (s.get("decision_window") or {}).get("line_no"):
            return copy.deepcopy(s)
    raise AssertionError("真实日志应至少产出一条带 recent_events 的样本")


def main() -> int:
    raw = sorted((ROOT / "data" / "raw_logs").glob("*.txt"))
    check(len(raw) >= 1, "data/raw_logs 应至少存在 1 份真实日志")
    res = build_dataset(raw, write=False)
    base = pick_real_sample(res)

    # 1. 注入 ground_truth（嵌套）→ 必须被拒
    s = copy.deepcopy(base)
    s["observable_state"]["ground_truth"] = {"opponent_true_hand": ["杀", "闪"]}
    check(issues_of(s, "hidden_info_leak") != [], "注入 ground_truth 必须报 hidden_info_leak")

    # 2. 注入中文隐藏键「真实手牌」→ 必须被拒
    s = copy.deepcopy(base)
    first_pid = next(iter(s["observable_state"]["players"]))
    s["observable_state"]["players"][first_pid]["真实手牌"] = ["桃"]
    check(issues_of(s, "hidden_info_leak") != [], "注入「真实手牌」必须报 hidden_info_leak")

    # 3. 注入「牌堆顺序」→ 必须被拒
    s = copy.deepcopy(base)
    s["observable_state"]["deck_order"] = ["杀", "闪", "桃"]
    check(issues_of(s, "hidden_info_leak") != [], "注入 deck_order 必须报 hidden_info_leak")

    # 4. 注入「未来事件」→ 必须被拒
    s = copy.deepcopy(base)
    s["belief_state"]["future_events"] = [{"type": "DEATH"}]
    check(issues_of(s, "hidden_info_leak") != [], "注入 future_events 必须报 hidden_info_leak")

    # 5. 合法字段不得误报：真实样本本体（含 opponent_hand_estimate / split_seed）应无泄漏
    check(issues_of(base, "hidden_info_leak") == [],
          f"合法样本不得误报泄漏：{issues_of(base, 'hidden_info_leak')}")
    ids = sorted({i.check for s in res.samples for i in DatasetValidator().validate_one(s)
                  if i.check == "hidden_info_leak"})
    check(ids == [], f"全部真实样本泄漏检测应为空，实测：{ids}")

    # 6. 时间因果：注入与决策点同行的「未来事件」
    s = copy.deepcopy(base)
    dl = s["decision_window"]["line_no"]
    s["recent_events"].append({"event_id": "eFUTURE", "type": "DEATH", "line_no": dl,
                               "source_line": "未来", "payload": {}})
    check(issues_of(s, "time_causality") != [], "含未来事件必须报 time_causality")

    # 7. decision_id 唯一性
    dup1, dup2 = copy.deepcopy(base), copy.deepcopy(base)
    dup2["decision_id"] = dup1["decision_id"]
    rep = DatasetValidator().validate([dup1, dup2])
    check(any(i.check == "unique_decision_id" for i in rep.issues), "重复 decision_id 必须被检出")

    # 8. 切分：按 match_id、不跨片、可复现
    mids = [f"m{i:03d}" for i in range(30)]
    a = assign_splits(mids, seed=20261007)
    check(set(a.assignments) == set(mids), "每个 match_id 必须且仅有一次切分归属")
    check(all(v in ("train", "eval", "test") for v in a.assignments.values()), "分片名必须合法")
    b = assign_splits(mids, seed=20261007)
    check(a.assignments == b.assignments, "同 seed 切分必须可复现（§29-J）")
    c = assign_splits(mids, seed=1)
    check(a.assignments != c.assignments, "不同 seed 应改变切分（哈希敏感）")
    # 样本层面：同一 match_id 的样本不得落在不同分片
    by_mid: dict = {}
    for s in res.samples:
        by_mid.setdefault(s["match_id"], set()).add(s.get("split"))
    check(all(len(v) == 1 for v in by_mid.values()), "同一场比赛的样本不得跨分片（§20）")

    # 9. ground_truth 物理隔离 + 落盘产物结构
    with tempfile.TemporaryDirectory() as td:
        out = pathlib.Path(td)
        res2 = build_dataset(raw, out_dir=out, reports_dir=out, write=True)
        gt = out / "ground_truth.jsonl"
        check(gt.exists(), "应写出独立 ground_truth.jsonl（§13 物理隔离）")
        for name in ("train.jsonl", "eval.jsonl", "test.jsonl"):
            p = out / name
            check(p.exists(), f"应写出 {name}")
            for line in p.read_text(encoding="utf-8").splitlines():
                if not line.strip():
                    continue
                obj = json.loads(line)
                leaked = [i.message for i in DatasetValidator().validate_one(obj)
                          if i.check == "hidden_info_leak"]
                check(leaked == [], f"{name} 不得含隐藏信息：{leaked[:1]}")
        check(res2.validation.get("hidden_info_leak_detected") == 0,
              "整体泄漏检测计数应为 0")

    print(f"[test_dataset_isolation] OK  检查点={CHECKS}  真实样本={len(res.samples)}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
