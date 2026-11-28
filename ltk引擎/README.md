# ltk 2v2 离线规则裁判（B-lite）

用开源「新月杀 FreeKill」的 ltk 规则引擎（Lua 5.4）在本机跑 headless 2v2 对局，
作为本项目「世界模型」的**对拍参考**（不是线上判官、不接真实客户端）。

- Node 侧：`server/ltk_service.mjs` 用 [wasmoon](https://github.com/ceifa/wasmoon)（Lua 5.4 WASM）加载 FreeKill 核心树 + gamemode + 扩展包，提供 stdio JSON 行协议。
- Lua 侧：`server/service.lua` 注入假房间/假玩家（Trust 托管 + 决策边界切 Online），负责 `new_match / legal_actions / apply / observe / export_log / digest` 等。
- Python 侧：`client.py`（协议客户端）、`tests/run_checks.py`（验收）、`tests/smoke.py`（冒烟）、`oracle.py`（10 局面与 `世界模型.GameWorld` 对拍出差异报告）。

## 依赖与固定版本（上游目录一律只读）

| 依赖 | 版本 / 固定 commit | 本地路径 |
| --- | --- | --- |
| FreeKill（ltk 规则引擎 + 卡牌/武将包） | **v0.5.25**，commit `671b0ad`（2026-09-08） | `研究资料/FreeKill/` |
| gamemode 扩展（含 `m_2v2_mode`） | commit `2c850de`（2026-11-23） | `研究资料/FreeKill扩展/gamemode/` |
| utility 扩展 | commit `b14e45d`（2026-11-07） | `研究资料/工具/deps/utility/` |
| shzl 扩展（含小乔等武将） | 随 `研究资料/FreeKill扩展/shzl/` | `研究资料/FreeKill扩展/shzl/` |
| wasmoon | **1.16.0**（npm，`LuaFactory`） | `研究资料/工具/wasmoon/` |
| 运行环境（实测） | Node v24.14.1、Python 3.14.3 | — |

`ltk_service.mjs` 的路径默认值可用环境变量覆盖（不必改代码）：
`FK_ROOT`、`FK_EXT_ROOT`、`FK_DEPS_ROOT`、`FK_PACKAGES`（默认 `gamemode,utility,shzl`）、
`FK_WASMOON`、`FK_PREAMBLE`、`FK_SERVICE_LUA`。

启动时会把非 ASCII 环境变量从 `process.env` 中删除：wasmoon/emscripten 的 `environ_get`
只接受 <256 字节的字符，中文路径环境变量（含 `_`）会让 WASM 直接 Abort。
因此**不要**用 `node ltk引擎/server/ltk_service.mjs` 的方式在中文路径下直接启动；
`client.py` 已用 `node -e "import(<file URI>)"` 规避（URI 会百分号编码，argv 保持 ASCII）。

## 运行方式

```powershell
# 仓库根目录 D:\sgs 下
python -X utf8 ltk引擎/tests/run_checks.py   # 验收：启动/建局/合法动作/apply/observe/export_log/确定性
python -X utf8 ltk引擎/tests/smoke.py        # 冒烟：notify 流 + 连续 AI 推进
python -X utf8 ltk引擎/oracle.py             # 10 个固定局面与我方世界模型对拍 → reports/
python -X utf8 ltk引擎/oracle.py --keep-scenarios  # 同时刷新 baseline/W00_scenarios/
```

`client.py` 也可单独用：`python ltk引擎/client.py` 会打印 `ready` 与 `ping`。
服务进程由 `LtkOracleClient` 拉起并在 `close()` 时退出。

## 协议（stdlib JSON 行协议）

传输：服务启动后向 stdout 写一行 `{"event":"ready","startup_ms":...,"root":...,"packages":[...]}`；
之后 stdin 每行一个请求 JSON，stdout 每行一个响应 JSON。

请求：

```json
{"id": 3, "method": "legal_actions", "params": {"seat": 1}}
```

响应：

```json
{"id": 3, "ok": true, "result": {...}, "meta": {"elapsed_ms": 1.2}}
```

`method` 与 `params`（`client.py` 有对应封装）：

| method | params | 说明 |
| --- | --- | --- |
| `ping` | — | 返回 Lua 版本、是否加载 `m_2v2_mode` |
| `new_match` | `seed`, `generals`(4 个 ltk 武将 id), `opening_hands`({seat: [{name,suit,number}]}), `extra_deck`([...]) | 建 2v2 局并推进到第一个出牌决策边界；返回 `phase/boundary/generals/hand_counts/deal_debug` 等 |
| `import_full_state` | `state`({generals_by_seat, hands_by_seat, hp_by_seat}) | 对当前局打补丁并校验（武将/体力/手牌），返回 `patches/diffs/state` |
| `legal_actions` | `seat` | 当前 pending 请求的合法动作推导 |
| `apply` | `seat`, `action` | 回复 pending 请求并推进到下一个决策边界 |
| `observe` | `seat`, `full` | 导出局面；`seat` 为观察者时按隐藏信息规则裁剪 |
| `export_log` | — | 事件日志（request/reply/notify，data 已浅层化+截断） |
| `export_replay` | — | seed + log + 全知 state |
| `digest` | — | 对 `{state, log}` 的确定性 JSON 做 sha256 前的 payload（Python 侧 hash） |

### seat / team / 卡牌语义

- **`seat` 一律指 ltk 座次 `p.seat`（1..4）**，不是 `player_id`。2v2 的 `assignRoles`
  会把连接号 `p.id` 与座次打乱（`room.players[seat] = player`），因此对外协议统一用 seat；
  `legal_actions/apply/observe` 都按 seat 解析（`observe` 对 `player_id` 查询保留兼容换算）。
- 队伍固定为 **seat 1/4（team 0）vs seat 2/3（team 1）**（gamemode `m_2v2_bpTeamOfSeat`）。
- 状态里的卡牌是**真实牌面**：`export_state` 用 `Fk:getCardById(id, true)`，不返回
  【红颜】等「锁定视为」滤镜视图（旧版返回过滤视图，曾把小乔♠→♥误判成手牌不一致）。
- 隐藏信息：`observe(seat)` 只给本人 + 队友手牌，敌方只给 `hand_count`；牌堆只给 `draw_pile_count`；
  `observe(full=true)` 全知（仅供 oracle/复盘，不用于决策输入）。
- `legal_actions.result`：`{seat, player_id, pending, command, data, actions[], ui_candidates, ui_error?, handler_error?}`；
  `actions[]` 元素为 `{type:"PLAY_CARD", card_id, card_name, target_min, target_max, legal_targets:[player_id...]}`，
  `legal_targets` 是 **player_id**（`oracle.py` 用 `seat_order` 换算成 seat 再比较）。
- `apply.action` 支持：
  - `{"kind":"ai"}`：用 ltk 自己的 AI（`player.ai:makeReply()`）作答；
  - `{"kind":"cancel"}`：回 `__cancel`；
  - `{"kind":"reply","value":...}`：原样回 cbor 编码值（`MiniGame` 除外，直接回原值）；
  - `{"kind":"play_card","card_id":..,"targets":[player_id..]}`；
  - `{"kind":"use_skill","skill":..,"cards":[id..],"targets":[player_id..]}`。

## 已修的关键问题（背景，避免回退）

1. **wasmoon 1.16.0 `doString` 主栈泄漏 → `memory access out of bounds`**：
   `LuaEngine.callByteCode` 把返回值 `lua_xmove` 到主栈后只读取不弹栈，每次 `doString`
   泄漏 1 个值；累计约 46~47 次调用后 wasm 层直接 trap（与请求内容无关；裸 wasmoon
   循环 `doString("return 1")` 可复现）。修复在 `server/ltk_service.mjs` 的 `luaDo()`：
   每次调用 `finally lua.global.setTop(0)`。**不要**改回直接 `lua.doString`。
2. **确定性**（同 seed 跨进程可复现）：
   - `ServerRoomBase:__init__` 用 `fk.rand(math.random(os.time()))` 作房间 RNG 种子 → `new_match` 里
     `SVC.room:randomseed(seed)`；
   - 上游 `Engine:getGeneralsRandomly` 用 `pairs(Fk.generals)`，而 Lua 5.4 每个 state 的字符串哈希种子
     不同 → 跨进程选将不一致；`service.lua` 顶部用**按 name 排序的候选池 + 房间 RNG** 覆盖该函数；
   - JSON 对象键顺序受 `pairs` 影响 → `service.lua` 自实现确定性 JSON 编码（对象键排序，数组保序）；
   - 日志里的 function/userdata 占位串替换掉 wasm 地址；日志 data 浅层化+截断（旧版一局 38MB）。
3. **`observe(seat)` 隐藏信息错位**：旧实现用 `p.id == seat or p.seat == seat` 的 last-wins 匹配，
   2v2 打乱 id/seat 后会解析到别的玩家；现按 seat 严格匹配。
4. **导入校验被滤镜污染**：见上「真实牌面」。
5. 日志/`digest` 体积：`log_event` 的 data 现在是经过 depth=1 sanitize + 600 字节上限的摘要；
   这是**有意的有损**（只用于事件序列复现和人工排查），不要拿它当完整状态。

## 当前限制（v0，均为已知缺口而非静默假设）

- **只支持「开局 + P1 出牌阶段」注入**：起手牌通过 `room:tableRandomPick` 钩子按 seat 发牌，
  P1 首回合摸 1 张用强制摸牌队列（`extra_deck`）；武将与体力在第一个决策边界打补丁。
  **中局注入未实现**：装备区、判定区、牌堆剩余与顺序、当前回合/阶段、已用牌/次数、标记等
  都不能从 `世界模型` 导入；`import_full_state` 只处理 `generals_by_seat/hp_by_seat/hands_by_seat`。
- **决策边界**：只有出牌阶段中 `SETUP_COMMANDS` 之外的请求（主要是 `PlayCard`）会停下来交给 Python；
  `AskForSkillInvoke/AskForChoice`、选将/MiniGame 等 setup 请求由 Trust AI 自动应答。
  响应/判定/濒死等阶段的请求目前也只会在 AI 侧被消费，不进入 `legal_actions`。
- **AI 动作来自 ltk 自带 TrustAI/SmartAI**，不是本项目的决策引擎；`{"kind":"ai"}` 只用于
  推进/确定性回归，不能作为 AI 决策质量依据。
- 技能名/技能集合未做跨模型映射：`oracle.py` 只比可用牌集合、目标集合、End 按钮等结构量。
- `legal_targets` 用 ltk `targetFilter` + `handler.extra_data` 近似推导（UI 场景被复用），
  与真实 UI 多选/额外目标流程可能有细微差异。
- 2v2 队伍固定 1-4 vs 2-3；`enable2v2BP` 等设置关闭；不做换将/复活/观战/多人重连。
- 一个房间同一时刻只保留一个待决策请求（`fake._reqs[1]`）；不支持并行请求。
- 服务进程异常退出后 `LtkOracleClient` 不会自动重启（v0 未做恢复），需重新建 client；
  服务内部 Lua 错误以 `{ok:false,error}` 返回，wasm trap 会作为一次调用失败抛出。

## 10 局面对拍结论（最近一次 `oracle.py`）

- 10 局面：**8 个零差异**，2 个有差异（共 3 条 `legal_targets`）。
- W04：我方世界模型给关羽建模了虚拟青龙偃月刀（`attack_range=3, if_no_weapon`），把距离 2 的 seat 3
  算作【杀】合法目标；ltk 侧关羽无武器、范围 1 → 差异属世界模型侧建模差异，待 rule_conflict 裁定。
- W04/W08：【酒】我方把目标列为自己，ltk UI 场景把【酒】视为自动以自己为目标、不列进可选目标列表 →
  表征差异，不是非法动作。
- 详细归因见 `reports/W00_diff_report.md`「已知差异归因」；原始数据见 `reports/W00_diff_report.json`。

## 影子对局（`shadow_match.py`：模拟世界为准 + 识别校正）

用来验证「技能/效果由 ltk 模拟器执行并产出日志，图像识别只做可观察事实的确认与校正」：

- 回放模式：`python -X utf8 ltk引擎/shadow_match.py --session 230219|234122|all`
  读录制会话的 `observations.jsonl`（状态帧）+ `逐条日志.txt`（识别事件），建 2v2 模拟局、
  喂公开事件、逐帧对比并生成 `reports/shadow_match_<会话>.{md,json}`。
- live 模式（实机测试入口）：
  `python -X utf8 ltk引擎/shadow_match.py --live <会话目录> [--from-start] [--max-seconds 60] [--verbose] [--out-dir <输出目录>]`
  尾随 worker 正在写的 `逐条日志.txt`（152ms 轮询）→ 每来一行立即解析成识别事件并喂模拟器；
  从 `latest-runner.json`（或 observations 最后一行）取当前识别状态做任意帧 `set_state` 校正。
- smoke 演示：`python -X utf8 ltk引擎/shadow_match.py --demo 230219 --max-seconds 30 --line-delay 0.2`
  在 `ltk引擎/_live_demo/` 下模拟 tail（逐行喂录制日志），产出证据报告 `reports/shadow_live_smoke_230219.md`。

live 模式输出（默认写到会话目录，可用 `--out-dir` 改）：

| 文件 | 内容 |
| --- | --- |
| `模拟引擎日志_叙事版.txt` | **用户看的叙事日志**：`时:分:秒 [来源 SIM/CONFIRMED/PENDING] 座位·武将 动作/技能（费用/目标/结果；证据帧）`；默认**不含** `set_state` 校正行 |
| `模拟引擎日志.txt` | 同叙事版；加 `--verbose` 时额外包含 set_state 校正行 |
| `模拟引擎校正明细.txt` | 全部 `SIM_CORRECTION`（类型/座位/旧值→新值/证据帧/原因），默认不打扰叙事 |
| `模拟引擎事件.jsonl` | 结构化事件（含 `frame`/`evidence_frame`、技能分类、费用窗口、效果窗口、去重标记） |
| `模拟引擎运行摘要.json` | 行数/事件数/校正数/摸牌对齐率/PENDING 原因/单行延迟/e2e 延迟 |
| `模拟引擎错误.log` | 异常与慢行（>500ms）记录，不崩 |

叙事规则（实机联调确认过的口径）：

- **证据帧绑定**：每条识别事件先 `mark_frame(ev.seq)` 给模拟器打帧号，之后引擎广播的事件
  都带该帧号；jsonl 同时写 `frame`。无帧号（0）的行会被兜底绑定到当前识别帧。
- **技能分类**：按武将技能表分为 `general`（武将技能，写“发动【…】”并核对归属）、
  `card_skill`（装备/牌技能）、`ui_skill`（弃牌/选牌等内部 UI，**不写叙事**，仅 jsonl）、
  `unknown_skill`（不猜）。
- **装备**：牌的 `type==3`（Card.TypeEquip）输出“装备【…】”，不写目标。
- **响应**：识别到“打出【X】响应…”时走 `confirmed_respond`（按 `ReqResponseCard` 回复格式 `{card,targets}` 喂入，
  不交给 AI）；引擎接着广播 `#ResponsePlayCard`，叙事输出“打出【X】响应 S号位 的【Y】”。
- **桃/酒/无中生有/铁索连环/闪电**等可自标的牌缺目标时默认目标=自己；
  南蛮/万箭/五谷/桃园等全体牌允许无显式目标。其余缺目标先挂**延迟队列**（约 8–10 秒/40 行窗口）等
  `更正：X 对 Y 使用【card】` 到达后回填再喂；`--from-start` 时先整份日志预扫描更正行做两遍回填；
  窗口到期仍未补到才写 PENDING（原因码 `missing_target`）。
- **禁止 AI 补位（live 验收红线）**：`_advance_to` 不再用 `{"kind":"ai"}` 推进；识别事件对不上请求窗口时
  直接 `[PENDING] 未喂入`，不推进、不代替玩家行动。`engine_draw` 也不再自动应答既有 pending。
  `stats.ai_steps=0`、`respond_via_ai=0`；调试需要时可用 `--allow-ai` 显式打开（默认关闭，验收不使用）。
- **黄金 2v2 牌堆**：live/影子新局 `new_match(deck=卡牌数据/golden_2v2.json 的 160 张)`，服务端按牌面白名单建牌堆，
  扩展包里的其它模式卡（vanished_dragon/certamen/espionage 等）不会进手牌/牌堆；`deck_audit` 记录
  requested/matched/missing；事件带 `card_allowed`，池外牌直接 PHANTOM 不写叙事。
- **来源追溯 / PHANTOM**：每个引擎事件带 `trace_source`（CONFIRMED/CORRECTED/SETUP）与 `trace_frame`；
  `confirmed_play` 中模拟器手牌没有、按识别补插的牌标 `injected=true`（supplement/unknown_slot），不算 PHANTOM；
  只有“没有识别来源、也没被识别确认”的玩家动作才计 `phantom_events`（目标 0）且不写叙事。
- **叙事结构**：首行唯一 `游戏开始：1号位·…、2号位·…、3号位·…、4号位·…`（四将来自识别，未知写待确认），
  之后 `第N轮` → `N号位·武将 回合开始`；bootstrap/选将/发牌/首帧事件静默；回合栈校验（禁止“回合结束”先于“回合开始”）；
  头部只允许 1 行；`set_state` 校正行默认只进 `模拟引擎校正明细.txt`，主叙事不含调试内容。
- **同帧去重**：同帧同发动者同技能只写一条；同帧同语义（使用/响应/连环/伤害）只写一条。
- **摸牌引擎化**：识别“摸了 N 张”走 `engine_draw`（`fk.DrawNCards` 触发 → 直接发牌），
  触发可选技能时临时把该假玩家切 Trust 让 ltk AI 立即作答（避免同步轮询 14s 阻塞）；
  引擎摸牌数与识别数不一致时回退 set_state 手牌数校正。
- **隐藏信息**：对手手牌/牌堆顺序不伪造；手牌模型 = 已知牌（`hand_known`）+ 未知槽（只记数量）。

性能实测（005549 会话 162 行）：单行处理均值 ~4–9ms、p95 ~6–42ms；端到端（含 150ms 轮询）~154ms；
0 异常。验收闸门：`python -X utf8 脚本/verify_engine_log.py <out_dir>`（检查 ai_steps=0、respond_via_ai=0、
池外牌=0、证据帧>0、首条=游戏开始、回合不倒挂、无调试行；PASS 结果见 `reports/shadow_live_005549_fix.md`）。

### 影子对局服务端接口（`service.lua` / `client.py`）

- `set_state(patch)`：任意帧校正。`patch` 支持 `players`（hp/max_hp/alive）、`hand_count`、`draw_count`、
  `reveal`（识别确认牌面落位）、`equip`、`judge`、`turn`、`phase`、`draw_pile_count`、`discard_pile_count`、
  `evidence_frame`；每次校正产生 `SIM_CORRECTION`（不崩，无法唯一定位时进 PENDING 不猜）。
- `confirmed_play(seat, card, targets, evidence_frame)`：识别到公开出牌 → 先落手牌（精确牌面 / 识别补充 /
  未知槽待确认）→ 再交 ltk 结算，产出技能/效果事件。
- `engine_draw(seat, n, evidence_frame)`：走引擎摸牌流程（DrawNCards 触发 + 发牌），返回引擎摸牌数/耗时分解。
- `export_events(since)`：结构化事件（技能分类/费用窗口/效果窗口）+ 校正 + PENDING 列表。
- `mark_frame(frame)`：把后续引擎事件的证据帧绑定到当前识别事件。
- `list_generals`：当前已加载武将（id/中文名/技能表），用于把识别到的四将映射到 ltk 武将。
- 手牌模型扩展：`observe(full=True)` 的每人新增 `hand_known`（已知牌面）与 `hand_unknown_count`（未知槽数量）。

## 许可证与使用边界（重要）

- 上游 FreeKill（含 ltk / LunarLtk / 卡牌与武将包）、gamemode 扩展、utility 扩展、shzl 扩展均为
  **GPLv3**（各目录 `LICENSE` 为 GNU GPL v3）；wasmoon 为 MIT。
- `ltk引擎/` 是**开发期内部工具**：加载 GPLv3 代码只在本机进程内做规则对拍，**不分发、不随产品外发**。
  任何对外发布（含打包进小游戏/客户端）前必须先做许可证合规审查；不要把这些上游 Lua 代码、
  其派生物或本服务二进制分发给第三方。
- `研究资料/FreeKill*`、`研究资料/工具/*` 为只读研究资料，本项目不改动它们；
  需要改规则行为时在本目录用钩子/覆盖实现（见 `service.lua` 顶部注释）。

## 文件结构

```
ltk引擎/
  client.py                     # Python stdio JSON 客户端
  oracle.py                     # 10 固定局面 vs 世界模型 对拍 + 报告生成
  shadow_match.py               # 影子对局：回放/live/demo（模拟世界为准 + 识别校正）
  server/
    ltk_service.mjs             # Node+wasmoon 宿主：包映射/VM/协议/栈泄漏修复
    service.lua                 # Lua 侧：假房间/假玩家/状态注入/合法动作/影子对局接口/dispatch
    parse_probe.mjs             # 解析 probe_requests.lua 输出的调试小工具
    probe_requests.lua          # 请求形态探测（研究用，不在服务启动路径上）
  tests/
    run_checks.py               # 验收检查（13 项，全绿）
    smoke.py                    # 冒烟
  baseline/W00_scenarios/       # 10 个固定局面快照
  reports/                      # 对拍差异报告 + 影子对局报告（json + md）
```
