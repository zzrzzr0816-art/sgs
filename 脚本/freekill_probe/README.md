# FreeKill（新月杀）ltk headless 探针

用途：在本机无 lua 可执行、无 cmake、无 Qt/C++ 编译的条件下，用 **node + wasmoon（Lua 5.4 wasm VM）+ 纯 Lua shim** 加载 FreeKill 的 ltk 世界模型，验证其可复用性，导出权威 JSON 清单，并实测 **2v2（含 BP / 一控二）** 能否作为离线裁判跑通。

上游只读：本目录脚本不写 `研究资料/FreeKill*`。工具（wasmoon、缺失依赖 utility）装在 `研究资料/工具/`。

## 依赖

- node ≥ 20（实测 v24.14.1）
- wasmoon 1.16.0（本地 npm 安装）：
  ```
  cd 研究资料\工具\wasmoon
  npm init -y
  npm install wasmoon --no-audit --no-fund
  ```
- 2v2 需要 gamemode 扩展的依赖 utility（gitee 取，仅开发期）：
  ```
  git clone https://gitee.com/qsgs-fans/utility.git 研究资料\工具\deps\utility
  ```

## 运行

### 1) 身份局基线 / 导出 JSON 清单（FreeKillCore 树）

```
cd D:\sgs
node -e "import('file:///D:/sgs/脚本/freekill_probe/run_ltk.mjs')"
```

**必须用 `node -e` 启动**：若直接 `node 脚本\freekill_probe\run_ltk.mjs`，emscripten 会把含中文的脚本路径写入进程 `_` 环境变量，触发 `environ_get` 断言（WASM Aborted）。driver 内部还会（在读取配置后）删除 `process.env` 中所有非 ASCII 值（本机 `PATH`/`kkai` 含中文）。

### 2) 2v2（gamemode 扩展，需 FreeKill 主仓树 + utility）

```
$env:FK_ROOT='D:/sgs/研究资料/FreeKill'
$env:FK_PACKAGES='gamemode,utility'
$env:FK_SKIP_IDENTITY='1'; $env:FK_SKIP_DUMP='1'; $env:FK_TAG='2v2_nobp'
$env:FK_2V2_BP='0'; $env:FK_2V2_DUEL='0'
node -e "import('file:///D:/sgs/脚本/freekill_probe/run_ltk.mjs')"
```

- `FK_2V2_BP=1`：走十周年禁将 BP（`2v2_bp`/`2v2_reserve`/`2v2_sel` 小游戏）；
- `FK_2V2_DUEL=1`：2 人统率一控二（需 fake `Room::addNpc`，已实现）；
- 日志：`out/<FK_TAG>.console.log`（stdout+日志），`out/<FK_TAG>.log`（driver 收集的 Lua print）。
- 注意事项：**必须用 FreeKill 主仓 v0.5.25 树**（`research/.../FreeKill`），FreeKillCore `c194416` 的 `fk.CreateGameMode` 不支持 `playerNums`，gamemode 加载会在 `lua/fk_ex.lua:322` 断言失败。

可用环境变量覆盖：`FK_ROOT`（默认 `研究资料/FreeKillCore`）、`FK_EXT_ROOT`（默认 `研究资料/FreeKill扩展`）、`FK_DEPS_ROOT`（默认 `研究资料/工具/deps`）、`FK_PACKAGES`、`FK_SKIP_IDENTITY`、`FK_SKIP_DUMP`、`FK_TAG`、`FK_WASMOON`。

### 3) 将池映射 / 牌库复核

```
node 脚本\freekill_probe\map_general_pool.mjs     # -> out/general_pool_mapping.json
node 脚本\freekill_probe\verify_card_pool.mjs      # -> out/card_pool_verify.json（需先跑一次 core-only 导出）
node 脚本\freekill_probe\scan_general_decls.mjs    # 上游武将声明统计
node 脚本\freekill_probe\scan_ext_deps.mjs         # 扩展包外部依赖扫描
```

## 文件

| 文件 | 作用 |
| --- | --- |
| `run_ltk.mjs` | 驱动：净化 env、wasmoon VM、宿主文件回调、多包映射（core/扩展/依赖）、分阶段执行、日志落盘 |
| `preamble.lua` | Lua 侧 shim：`fk.*` 的 C++ 绑定面（qInfo/FileIO/QmlBackend_*/GetMicroSecond/GetDisabledPacks…）、自定义 `require`/`dofile`、UTF-8 BOM 处理 |
| `spike_room_run.lua` | 身份局：纯 Lua fake C++ `Room`/`ServerPlayer` + 4 托管假玩家驱动 `Room:resume` |
| `spike_2v2_run.lua` | 2v2：`m_2v2_mode` settings、BP/统率开关、fake `addNpc`、qCritical 计数、最终状态输出 |
| `dump_ltk_model.lua` | 从 Engine 内省导出 `out/ltk_model_manifest.json`（包/将/技能/事件/牌种/实体牌/枚举/描述） |
| `map_general_pool.mjs` | 全量将池映射（2032 FK 将 → 我方 351 将；极/志逐条；v22 池） |
| `verify_card_pool.mjs` | 牌库 160 副本逐条比对（0 差异机器可读证据） |
| `scan_general_decls.mjs` / `scan_ext_deps.mjs` / `smoke_wasmoon.mjs` / `scan_requires.mjs` | 辅助扫描与冒烟 |

## 结果（2026-11-27 实测）

- 身份局：`lua/freekill.lua` 全链路加载成功（4 包 / 29 将 / 132 技能 / 43 牌种 / 160 实体牌 / 1 模式）；`Room:resume` 驱动 AI 自动打完并 GameOver（复跑 221/230/276 resumes；另有 1 次 400 resumes 未结束）。
- 2v2（FreeKill 主仓树 + gamemode + utility）：加载 6 扩展 / 19 包 / 87 将 / 484 技能 / 114 牌种 / 639 实体牌 / 14 模式 / 4 小游戏；**4 人常规 5/5、BP 3/3、2 人一控二 1/1 全部 GameOver**，每局恰 1 条非致命 qCritical（`ui_emu.roomscene:72` 或 `smart_ai:351`）。
- 将池：我方 351 将 **349 修订版匹配 + 2 基将-only，缺失 0**；极 38/38、志 7/7；v22__ 池 2 将（雷铜/吴兰）。
- 牌库：160/160 副本、143 组合、0 差异；四色各 40；43 牌种。
- 详细结论与许可证影响见 `文档资料/新月杀复用评估_20261127.md`。

## 许可证

FreeKill / FreeKillCore / 10 个扩展包 / utility 均为 **GPLv3**；由其代码/翻译生成的数据（含本目录 `out/*.json` 中的中文描述）属衍生作品，对外分发需 GPLv3 兼容。仅内部研究/开发期使用不受限；`out/` 与本目录脚本不随产品分发。
