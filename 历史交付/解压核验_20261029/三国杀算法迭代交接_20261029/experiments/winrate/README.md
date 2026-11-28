# winrate 实验目录

三国杀 2v2 出牌助手 — 决策「方式」调研 + 胜率实证。

- `REPORT.md` — 主报告（任务 A 调研 / 任务 B 实证）
- `env.py` — 只读导入仓库根、角色索引、建世界
- `harness.py` — 自对弈世界驱动器（DecisionView 决策视图）
- `policies.py` — 全部被测策略（随机 / 贪心 / play_policy / 各搜索路线）
- `run_selfplay.py` — 批量自对弈，输出 `data/*.json|csv`
- `run_cases.py` — 离线固定局面一致率（标准解 oracle）
- `run_ablation.py` — 预算/权重消融
- `research/` — 调研素材与引用

所有脚本不修改 `world_model/`、`decision_engine/`、`模型/`，不联网，不调用大模型 API。
