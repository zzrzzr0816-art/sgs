# Decision Dataset 报告（训练数据阶段 §30）

- schema_version: `sgs-decision/0.1`
- parser_version: `dataset/0.1.0`
- split_seed: `20261007`（按 match_id 切分，§20）

## 1. 规模

| 指标 | 值 |
| --- | --- |
| 读取真实对局 | 11 |
| Decision Samples 总数 | 150 |
| valid / unsupported / invalid | 121 / 22 / 7 |
| 未解析日志行累计 | 0 |

### 决策窗口类型分布

| 窗口类型 | 数量 |
| --- | --- |
| PLAY_PHASE_ACTION | 126 |
| SKILL_ACTIVATION | 19 |
| CARD_SELECTION | 4 |
| RESPONSE_WINDOW | 1 |

### Level 3 阻塞标记直方图（§4）

| 标记 | 数量 | 含义 |
| --- | --- | --- |
| OK | 121 |  |
| UNSUPPORTED_RULE | 22 | 技能不可执行（Skill IR 未覆盖）→ 排除 |
| MISSING_CONTEXT | 19 | 原生日志缺关键上下文（阵容/手牌/阶段…）→ 不可用于训练 |

## 2. Legal Actions 与对齐（§15 / §29-E）

- 平均候选数 avg=1.4，P50=1.0，P95=2.0，max=5
- 候选集完备度：COMPLETE=0，PARTIAL_OBSERVABLE_ONLY=131，UNAVAILABLE=19
- 实际动作合法匹配：STRICT=3，LENIENT=1，UNSUPPORTED=19，NONE=127，匹配率=0.0267
- 严格匹配率（仅 STRICT）：0.02
- 说明：legal_actions 为 observable-only 枚举（仅已知手牌/可观察技能），在缺少手牌声明的日志上必然不全 → NONE 属**日志信息不足**而非静默修正（§4/§15）。
- 说明：`LEGAL_ACTION_MISMATCH` 仅在候选集**完全可枚举**（COMPLETE）却仍未命中 actual_action 时判定；`PARTIAL_OBSERVABLE_ONLY`（日志未展示手牌牌面）与 `UNAVAILABLE`（技能未通过 Executable IR，候选集不可得）均记为「无法判定」，不判 MISMATCH（§15/§16/§17/§33）。

## 3. Skill IR 命中（§16 / §17 / §30-14）

- 技能决策窗口：19
- 命中可执行 IR：0（hit_rate=0.0）
- 未命中的技能窗口一律带 `UNSUPPORTED_RULE` 并进入 `unsupported.jsonl`，不静默执行。

## 4. Belief 完备度（§12）

- PARTIAL_OBSERVABLE_ONLY: 150

## 5. 分片（§20）

- train=8，eval=1，test=2（单位：match）

## 6. Dataset Validator 独立校验（§19）

- 通过 150/150，失败 0
- 失败项计数：{}
- **隐藏信息泄漏检测 = 0（应为 0）**

## 7. 逐场元信息

| match_id | 窗口数 | 未解析 | 阵容完整 | roster |
| --- | --- | --- | --- | --- |
| real_001_jisunshangxiang | 19 | 0 | False | 极孙尚香、赵云、魏延 |
| tag_10matches__m01 | 11 | 0 | True | 孙权、张飞、黄盖、黄忠 |
| tag_10matches__m02 | 13 | 0 | True | 刘备、吕布、马超、赵云 |
| tag_10matches__m03 | 12 | 0 | True | 甘宁、大乔、甄姬、黄月英 |
| tag_10matches__m04 | 17 | 0 | True | 郭嘉、夏侯惇、许褚、华佗 |
| tag_10matches__m05 | 12 | 0 | True | 司马懿、周瑜、华雄、孙尚香 |
| tag_10matches__m06 | 18 | 0 | True | 陆逊、吕蒙、袁术、小乔 |
| tag_10matches__m07 | 12 | 0 | True | 关羽、曹仁、庞德、魏延 |
| tag_10matches__m08 | 8 | 0 | True | 刘禅、太史慈、夏侯渊、荀彧 |
| tag_10matches__m09 | 11 | 0 | True | 鲁肃、孟获、袁绍、卧龙诸葛 |
| tag_10matches__m10 | 17 | 0 | True | 庞统、贾诩、颜良文丑、曹操 |

> 注：标签格式（`[MATCH NN]`）各场均由 `[SETUP]` 显式声明 4 人阵容，均为阵容完整；散文中的省略简称（如「卧龙」→「卧龙诸葛」）已按唯一映射归一到声明原名（§25）。`real_001` 为早期自由文本日志，全文仅出现 3 名武将、且无阵容/阵营声明，属**日志信息本身不足**，其窗口按 §4/§33 记 `MISSING_CONTEXT` 并排除（正确性优先于样本数量）。
