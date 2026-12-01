# 规则资产（Phase 1）

本目录是从 **FreeKill / 新月杀（GPLv3）** 中提取并“重新表达”的**规则事实**，用于我方自研引擎与 Skill IR 的迁移基线。

> 合规说明：这里只保存规则事实的结构化数据（卡牌类型、武将属性、技能触发时机等），**不包含 FreeKill 的 Lua 实现代码、美术/音频/文本资产**。运行 FreeKill 仍作为独立进程的“对照/裁判”使用。

## 文件

| 文件 | 内容 |
|---|---|
| `cards.json` | 卡牌：id、类型（basic/trick/equip）、关联技能、是否伤害牌/被动、衍生牌标记、中文名 |
| `generals.json` | 武将：id、势力、体力上限、技能列表、中文名 |
| `skills.json` | 技能：id、触发事件列表（`fk.Event*` 名称）、频率、中文名 |
| `translations.json` | 中文翻译表（键 → 文本），来自 `Fk:loadTranslationTable` |
| `report.json` | 提取统计与告警（缺失引用的技能等） |

所有文件带版本标记：`"freekill-assets/1": true`，items 为 id → 记录。

## 字段约定

### cards.json
```json
{
  "id": "slash",
  "name": "slash",
  "derived": false,
  "type": "basic",            // basic | trick | equip
  "skill": "slash_skill",     // 关联技能 id（可空）
  "sub_type": null,
  "is_damage_card": true,
  "is_passive": null,
  "damage_type": "fk.NormalDamage",
  "name_zh": "杀",
  "source_file": "研究资料/.../standard_cards/pkg/init.lua"
}
```

### generals.json
```json
{
  "id": "guanyu",
  "kingdom": "shu",
  "max_hp": 4,
  "skills": ["wusheng"],
  "name_zh": "关羽",
  "source_file": "研究资料/.../generals.lua"
}
```

### skills.json
```json
{
  "id": "wusheng",
  "events": ["EventPhaseStart", "EventCardUseEffect"],
  "frequency": null,           // Compulsory / Limited / Wake 等（可空）
  "name_zh": "武圣",
  "source_file": "研究资料/.../skills/wusheng.lua"
}
```

## 重新生成与校验

```powershell
python -X utf8 脚本\资产\extract_freekill_assets.py
python -X utf8 脚本\资产\validate_assets.py
```

校验内容：版本标记、数量阈值（cards≥150 / generals≥500 / skills≥3500 / translations≥20000）、id 一致、类型合法、武将体力合法、技能字段结构。

## 当前提取结果

```
cards: 224 | generals: 640 | skills: 4343 | translations: 34830
武将中文名覆盖: 640/640 | 技能中文名覆盖: 4295/4343
技能引用缺失: 24（0.5%，上游存在动态生成技能，Phase 2 再补）
```

## 后续（Phase 2/3）

1. 把 `skills.json` 升级为完整 **Skill IR**（时机 Event/Window/Query、条件、费用、目标、效果、持续、计次）；
2. 实现自研 Python 核心引擎，与 FreeKill 做差分测试（同 seed/同动作 → 状态对比）；
3. Skill IR Runtime Compiler：新武将/新机制由我们自己的 IR 驱动。


## 差分场景驱动说明（Phase 2）

- 场景驱动入口：`脚本/规则/生成差分场景.py`（FreeKill 真实执行 → golden 前后状态）；
- 起手牌必须用**中文牌名 + 数字花色（1♠ 2♥ 3♣ 4♦）**，并凑满 2V2 发牌数量（5/4/4/5），再用 `set_state hand_faces` 精确同步；
- 响应窗口用 `submit_input(reply=cancel/card)` 驱动；触发窗口用 `submit_input(reply=choice, value=true)` 接受；
- 已知限制：**装备/距离/多动作场景**用 `force_play` 驱动时会出现牌落位与装备区串位，暂不纳入差分门禁；需要在影子 subrequest 流程中逐步驱动（后续轮次处理）。

- 已知限制 2：`过河拆桥/顺手牵羊` 需要驱动「选择目标牌」窗口；未驱动时 FreeKill 不会真正拿牌，因此这类场景（含依赖它的连营场景）暂不纳入门禁。


## 可玩武将池覆盖（Phase 3 验收）

- `可玩武将池.json`：ltk 服务实际可用的 152 个武将（实机对局池）；
- 其中 148 个来自我方资产，**技能 IR 覆盖率 100%（148/148）**；
- 4 个为引擎动态生成（anjiang / blank_nvshibing / blank_shibing / mouxusheng），不在 Lua 资产中，暂不迁移；
- 自动生成的 IR 标记 `source=auto-generated`，运行时未实现的记 IR_ONLY，后续人工校核升级。
