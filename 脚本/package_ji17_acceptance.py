"""Package saved batch evidence without rerunning matches or changing runtime."""
import json
from datetime import datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
folder = ROOT / '对局记录/联合搜索调试'
batches = [
    ('先前补齐', '何太后、诸葛亮、鲁肃', [36, 37]),
    ('新接入四名', '曹植、孙策、王异、许褚', [38, 39]),
    ('后三名', '曹操、董卓、袁绍', [40, 41]),
    ('才系列', '大乔、貂蝉', [42, 43]),
    ('武系列', '典韦、祝融', [44, 45]),
    ('记忆与协同', '甄姬、太史慈', [46, 47]),
    ('最后一名', '赵云', [48, 49]),
]
records = []
lines = ['# 剩余17名极将接入与分批验收', '',
         '本次17名全部接入，各至少完成两局正常终局；累计27名极将、57个技能可执行。',
         '11名存在原文或必要规则缺口的角色继续跳过，不计入这17名。', '',
         '|批次|新增武将|种子|动作数|完整终局|联合决策最大耗时|',
         '|---|---|---|---:|---|---:|']
for batch, names, seeds in batches:
    for seed in seeds:
        candidates = list(folder.glob(f'seed_{seed}_*_fixed.audit.json')) + list(folder.glob(f'seed_{seed}_*_final.audit.json'))
        accepted = []
        for path in candidates:
            data = json.loads(path.read_text(encoding='utf8'))
            if data['terminal']['ended'] and not data['errors']:
                accepted.append((path, data))
        assert accepted, f'No completed match: {seed}'
        path, data = accepted[0]
        replay = path.name.replace('.audit.json', '.html')
        assert (folder / replay).exists()
        records.append({'batch': batch, 'characters': names, 'seed': seed,
                        'actions': data['actions'], 'ended': True, 'errors': [],
                        'max_joint_decision_ms': data['max_ms'], 'replay': replay})
        lines.append(f"|{batch}|{names}|[{seed}]({replay})|{data['actions']}|是|{data['max_ms']} ms|")
log = (folder / '全极27将回归.log').read_text(encoding='utf8')
assert '410 passed, 179 subtests passed' in log
assert "'successful_network_connections': 0" in log
lines += ['', '## 查到并修复的问题', '',
    '- 第38号种子先暴露策略投影把列表当字典键的问题；修复后又发现判定期间当前角色死亡导致回合卡住。两个失败版本保留，只有 fixed 正常终局计入通过。',
    '- 补齐新技能选择的算法评估，避免出现选择窗口却没有可评估动作；可选发动保留放弃，并结合队友、敌人和当前资源估值。',
    '- 修复响应期间嵌套摸牌、濒死和救援后的恢复次序，确保原响应完成后才结算结束时机和清理牌。',
    '- 太史慈双选、祝融反伤等机会按当前局面评估，避免无条件送对手发动机会；不是把正常操作一律禁掉。',
    '- 进度同步改为独立进程读取最新安装索引，避免模拟进程缓存旧角色表造成对局已完成但进度发布失败。', '',
    '## 验证与限制', '',
    '- 全量离线回归：410项测试、179个子检查通过；成功网络连接0次。完整日志：全极27将回归.log。',
    '- 本轮新增12局（38—49），另保留此前36、37号已完成对局；每批更换阵容。',
    '- 时间来自本机这些对局，存在并行负载，不能视为真实客户端十秒全流程保证。',
    '- 两局正常终局和分支测试不代表全部组合成熟，也不是胜率统计；未验证真实游戏客户端操作。',
    '- 桌面模拟器点击“刷新角色”可读取新角色索引；本轮未操作原生桌面界面。', '',
    '进度页：../极将进度.html（每5秒读取最新落盘数据）。',
]
report = folder / '剩余17名全极接入与分批验收.md'
report.write_text('\n'.join(lines) + '\n', encoding='utf8')
evidence = {'time': datetime.now().astimezone().isoformat(), 'stage': 'JI_27_BATCH_ACCEPTED',
            'new_characters': 17, 'new_characters_two_games_complete': 17,
            'runtime_characters': 27, 'runtime_skills': 57,
            'tests_passed': 410, 'subtests_passed': 179, 'successful_network_connections': 0,
            'games': records, 'report': str(report.relative_to(ROOT))}
(folder / 'all27_ji_batches.audit.json').write_text(json.dumps(evidence, ensure_ascii=False, indent=2) + '\n', encoding='utf8')
with (ROOT / '武将建模/极系列建模/执行日志.jsonl').open('a', encoding='utf8') as stream:
    stream.write(json.dumps(evidence, ensure_ascii=False) + '\n')
dispatch = ROOT / '文档资料/协作/dispatch/20261019_剩余极将运行时.md'
with dispatch.open('a', encoding='utf8') as stream:
    stream.write('\n## 本轮交付完成\n\n剩余17名全部安装，各至少两局正常终局。分工已结束写入；共享接口由总控集成。运行时包含 draw_support、turn_growth、damage_guard、contest、talent_control、martial_choices、memory_support、zhaoyun 模块及对应专项测试。全量离线回归410项、179子检查通过。证据见 `对局记录/联合搜索调试/剩余17名全极接入与分批验收.md`。旧分工与Grok未启动。\n')
print(json.dumps({'report': str(report), 'games': len(records), 'tests': 410}, ensure_ascii=False))
