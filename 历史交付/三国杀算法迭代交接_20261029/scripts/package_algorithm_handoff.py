"""Create a portable local algorithm-development handoff, excluding credentials."""
import hashlib
import json
import re
import shutil
import sys
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / '交付/三国杀算法迭代交接_20261029'
SKIP = {'__pycache__', '.pytest_cache', '.git', 'node_modules', '协作', 'characters'}
EXT = {'.py', '.json', '.md', '.toml', '.png', '.jpg', '.jpeg', '.xlsx'}

def put(rel, text):
    p = OUT / rel
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(text, encoding='utf-8')

def main():
    if OUT.exists():
        raise RuntimeError('Output already exists; choose a new version rather than overwrite')
    OUT.mkdir(parents=True)
    directories = ['world_model', 'decision_engine', 'simulator', '模型', '武将文本',
                   'cards', 'generals', 'knowledge', 'fixtures', 'tests', 'scripts',
                   'experiments/winrate', 'screen_bridge', 'docs', '文档']
    files = set()
    for name in directories:
        for p in (ROOT / name).rglob('*'):
            rel = p.relative_to(ROOT)
            if not p.is_file() or any(v in SKIP for v in rel.parts):
                continue
            if p.suffix.lower() not in EXT or any(v in p.name.lower() for v in ['secret', 'credential', '.env', 'provider-state']):
                continue
            # Keep executable experiment harnesses, not multi-gigabyte experiment outputs.
            if name == 'experiments/winrate' and p.suffix != '.py' and p.name != 'README.md':
                continue
            files.add(p)
    for name in ['AGENTS.md', 'pyproject.toml', 'README.md', '三国杀2v2黄金牌库.xlsx',
                 '三国杀武将技能大全.md', '三国杀351武将_2v2配合与AI决策手册.md',
                 '三国杀2v2_AI_规则与策略决策模块_开发文档.md']:
        files.add(ROOT / name)
    evidence = ROOT / '模拟日志/联合搜索调试'
    for pattern in ['seed_50_user_trial.*', 'all27_ji_batches.audit.json', '全极27将回归.log', '剩余17名全极接入与分批验收.md']:
        files.update(evidence.glob(pattern))
    for name in ['极将进度.html', '极将进度.json']:
        files.add(ROOT / '模拟日志' / name)
    for p in sorted(files):
        if p.suffix.lower() in {'.py', '.json', '.md', '.toml', '.log'}:
            text = p.read_text(encoding='utf-8-sig', errors='replace')
            if re.search(r'\bsk-[A-Za-z0-9_-]{20,}', text):
                raise RuntimeError('Potential credential found in ' + str(p.relative_to(ROOT)))
        target = OUT / p.relative_to(ROOT)
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(p, target)
    sources = json.loads((OUT/'模型/角色索引.json').read_text(encoding='utf-8-sig'))['characters']
    runtime = json.loads((OUT/'模型/运行角色索引.json').read_text(encoding='utf-8-sig'))['characters']
    installed = {r['template_id'] for r in runtime}
    cards = json.loads((OUT/'模型/卡牌/运行时卡牌模型.json').read_text(encoding='utf-8-sig'))
    counts = {'source_characters': len(sources), 'runtime_characters': len(runtime),
              'runtime_skills': 0, 'ji_runtime_characters': sum(x.startswith('极/') for x in installed),
              'physical_cards': len(cards['physical_instances']), 'card_definitions': len(cards['rules']),
              'virtual_templates': len(cards['virtual_templates'])}
    rows = ['# 全部角色技能原文与接入状态', '', '来源自动读取本包角色索引；已接入不代表所有分支成熟。', '']
    for row in sources:
        c = json.loads((OUT/'模型'/row['path']).read_text(encoding='utf-8-sig'))
        rows += [f"## {row['template_id']}", '整将运行：' + ('已接入' if row['template_id'] in installed else '未完整接入'), '']
        for s in c['skills']:
            rows += [f"### {s.get('name', s['skill_id'])}（{s['skill_id']}）", f"来源状态：{s.get('status', '未标记')}；具体可执行规则见来源JSON及运行索引。", s.get('source_text', '原文缺失，禁止补猜'), '']
    for row in runtime:
        c = json.loads((OUT/'模型'/row['path']).read_text(encoding='utf-8-sig'))
        counts['runtime_skills'] += len(c['skills'])
    put('交接说明/角色技能原文与接入状态.md', '\n'.join(rows))
    put('交接说明/快照数量.json', json.dumps(counts, ensure_ascii=False, indent=2))
    put('requirements-dev.txt', 'pytest>=8\npytest-subtests\n')
    put('启动模拟器.cmd', '@echo off\ncd /d "%~dp0"\npython -X utf8 simulator\\sim_gui.py\npause\n')
    put('跑一局示例.cmd', '@echo off\ncd /d "%~dp0"\npython -X utf8 scripts\\run_joint_search_trial.py --seed 51 --tag _handoff --p1 极/武/极赵云 --p2 极/权/极曹操 --p3 极/武/极祝融 --p4 极/才/极甄姬\npause\n')
    put('通用说明_先读我.md', '''# 三国杀算法迭代交接包

本包为2026-10-29落盘代码快照，目标是让其他长期智能体在同一规则引擎下独立迭代出牌算法。不是完整三国杀产品，也不宣称所有技能组合成熟。

## 1. 快速运行

安装Python 3.10以上（原环境为Python 3.14）；桌面界面需要Tkinter。解压到可写目录，用终端进入本文件夹根目录。核心模拟不需第三方运行依赖、不需API密钥。测试依赖可用 `python -m pip install -r requirements-dev.txt` 安装。

- Windows双击“启动模拟器.cmd”：选角色、算法，点击模拟整局。原桌面快捷方式指向的就是 simulator/sim_gui.py，本包是它及其运行依赖的独立副本。
- 双击“跑一局示例.cmd”：四名极将完整模拟，生成Markdown、JSON、可点击HTML回放。重复实验请改变seed和tag，避免覆盖旧结果。
- 终端命令：`python -X utf8 scripts/run_joint_search_trial.py --seed 51 --tag _handoff --p1 极/武/极赵云 --p2 极/权/极曹操 --p3 极/武/极祝融 --p4 极/才/极甄姬`。
- 浏览回放：`python -m http.server 8772 --bind 127.0.0.1 --directory 模拟日志`，打开 http://127.0.0.1:8772/ 。回放也可直接打开HTML。
- 快速测试：`python -X utf8 scripts/offline_test.py tests/test_simulator_replay.py tests/test_joint_search_policy.py tests/test_card_rules.py tests/test_ji_zhaoyun_runtime.py -q`。

## 2. 文件导航

- simulator/：真正驱动GameWorld的桌面与无界面模拟器、算法导入、回放，不是演示动画。
- world_model/：世界状态、事件/窗口/查询、阶段、合法性、响应、伤害、濒死救援、牌移动、技能结算、挂起恢复、Runtime Compiler。
- 模型/世界、world_model/timing.py、lifecycle_contracts.py、zone_policy.py：世界合同及生命周期。
- 模型/卡牌/运行时卡牌模型.json：当前实体牌堆、牌名规则、虚拟牌模板；world_model/card_models.py、card_rules.py、card_scope.py、virtual_policy.py为执行与转化边界。
- 模型/角色索引.json：全部来源角色；模型/运行角色索引.json：整将可执行角色。二者不能混为一谈。
- 模型/规则IR/、模型/极/、world_model/ji_*.py、standard_runtime.py、advanced_skill_programs.py：结构化角色规则及具体执行实现。
- 武将文本/、三国杀武将技能大全.md、交接说明/角色技能原文与接入状态.md：技能原文。模型文件同时保留source_text；缺原文或关键规则先跳过，不能套普通版同名技能。
- decision_engine/：现有算法、候选评估、牌值、风险、搜索、资源与协同启发式，保留作基线。
- simulator/policies/my_algorithm_template.py：自定义算法入口；experiments/winrate/selfplay.py提供策略适配与实验框架。
- tests/、fixtures/：测试和局面样本。screen_bridge/保留算法接口依赖，不要求做视觉识别或实机输入。
- 模拟日志/联合搜索调试/：历史第50局完整回放、17名分批验收与410项回归记录。
- docs/、文档/：历史设计资料，仅供背景；旧日期结论、默认值与数量以当前源码/索引为准。
- 交接说明/快照数量.json、文件清单.json：当前快照数量和完整文件清单。

## 3. 算法接入与信息边界

调用链：来源角色→Runtime Compiler→运行Skill IR/card_needs→GameWorld→observe/legal_actions→算法选择→step结算。
算法插件提供NAME、build()和choose(world, player, actions)，返回(action, report)。直接参考模板及JointSearchPolicy，不凭文字自行推测动作结构。
P1/P4为队伍A，P2/P3为队伍B；示例A用joint_search_v1、B用play_policy。现有模拟入口主动对抗只开放极系列；其他系列模型保留作历史与世界测试，不能误说已删除。
信息限自己和队友、公开信息及可解释的不确定性。choose虽然接收world，禁止直接读取敌方真实手牌、未公开牌堆顺序来做决策；搜索必须依观察采样，不使用观战快照作弊。全知回放显示全部手牌只是人工诊断，不允许回灌算法。
理想部署为一台电脑两个己方客户端联合决策。每次操作共10秒，识别、状态更新、决策、点击、反馈均在此窗口；算法应预留其他环节时间，优先可靠的短时决策。不得把搜索内部耗时当作全链路保证。

## 4. 给接手智能体的工作方法

先运行现有一局，理解legal_actions、观察和日志。以现有算法为基线，每次只处理有局面证据的问题。每批改动换阵容跑两局，定位具体记录、动作前信息、替代合法动作、预期和实际后果，找共同原因后针对性修改。保留修复前后同seed对照，再换seed防止过拟合。
不要把“装备都上”“从不打队友”“技能永远发动/永不发动”定死；考虑不同极将的反伤、奋武补充、装备清场、响应与触发收益。可选发动必须保留放弃。
保留队伍胜负、终局是否正常、异常/降级、每次决策耗时、候选截断、可疑操作及具体反例；两局胜负不是胜率统计，测试通过不是算法最优证明。
角色和卡牌规则仍统一结构化建模，标准Event/Window/Query不可省略。明确条件、费用、目标、效果、次数、期限、挂起恢复。card_needs由编译器推导，只是决策辅助，不改合法性、不强制递牌、不把装备联动标成必备。
区分规则bug与策略bug：先核实原文和世界结算，再改算法；不得为让某个策略获胜改规则。新机制补合法性、次数、过期、响应、濒死与恢复反例测试。保留旧基线，所有结论写可追溯报告。

## 5. 验证边界与缺口

截至包内历史验收，27名极将/57技能可执行，最近新增17名各至少两局正常终局；11名存在资料/语义缺口继续跳过，详见模型/极系列建模/跳过与待补资料.md。其他系列仍有大量仅来源/结构化而未执行技能，详见自动导出清单。
历史全量记录为410测试、179子检查通过，成功网络连接0次；第50局13回合397动作，赵云/甄姬队胜，联合决策最大619.17ms。均是已有本地规则切片证据，不是2026-10-29重新完成全量验收，更不代表真实客户端已跑通。
本次打包后的独立副本验证另见“交接说明/本次打包验证.json”。技能来源中的未决细节和世界模型局限必须继续保留。
进度页每5秒读取落盘数据，只有运行/同步脚本产生新数据才会改变，不能把页面轮询当后台开发进展。sync_ji_progress.py里的专项测试名单是历史验收映射，改代码后不能继续沿用为新验证证据。

## 6. 打包范围

未带入API密钥、Grok守护/聊天/重试配置、原始录像、视觉模型权重、浏览器数据、虚拟环境、Python安装包及庞大历史实验输出。核心模拟和算法实验不依赖这些。测试全集中涉及视觉或外部工具的条目可能还需可选依赖/原始素材，先用上述核心测试组。所有路径应从包根目录推导，旧文档中D:\\sgs是原位置而不是新包安装要求。
''')
    manifest = []
    for p in sorted(OUT.rglob('*')):
        if p.is_file():
            manifest.append({'path': p.relative_to(OUT).as_posix(), 'bytes': p.stat().st_size,
                             'sha256': hashlib.sha256(p.read_bytes()).hexdigest()})
    put('文件清单.json', json.dumps(manifest, ensure_ascii=False, indent=2))
    print(json.dumps({'folder': str(OUT), 'files': len(manifest), 'counts': counts}, ensure_ascii=False))

if __name__ == '__main__':
    main()
