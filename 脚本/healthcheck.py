"""项目健康检查（钢板基线）：一条命令验证“不会掉线”的核心不变量。

用法: python -X utf8 脚本\\healthcheck.py [--frames N]

检查项：
1. 关键模块可编译/可导入；
2. 稳定测试套件全绿；
3. 影子引擎自检（ltk引擎/tests/run_checks.py）；
4. 离线 soak：识别→决策→动作规划，0 异常、0 阶段非法动作、延迟 p95 达标；
5. 卫生：对局记录 ≤5 份、磁盘剩余 ≥2GB。
"""
from __future__ import annotations

import argparse
import collections
import json
import subprocess
import sys
import time
from pathlib import Path

ROOT = Path(r"D:\sgs")
sys.path.insert(0, str(ROOT))

RESULT = []


def record(name, ok, detail=""):
    RESULT.append((name, bool(ok), detail))
    print(('PASS ' if ok else 'FAIL ') + name + (f' | {detail}' if detail else ''),
          flush=True)


def check_compile():
    modules = ['sgs_core/app/live_runner.py', 'sgs_core/app/worker.py',
               'sgs_core/app/live_app.py', 'sgs_core/app/supervisor.py',
               'sgs_core/decision/ui_policy.py',
               'sgs_core/decision/action_clicker.py',
               'sgs_core/decision/action_plan.py', 'ltk引擎/shadow_match.py']
    bad = []
    for module in modules:
        try:
            subprocess.run([sys.executable, '-m', 'py_compile', str(ROOT / module)],
                           check=True, capture_output=True, timeout=60)
        except subprocess.CalledProcessError as error:
            bad.append(module)
        except Exception:
            bad.append(module)
    record('compile', not bad, '; '.join(bad))


def check_tests():
    suites = ['测试/test_action_clicker.py', '测试/test_structured_click_wiring.py',
              '测试/test_live_click_verification.py',
              '测试/test_decision_response_discard.py',
              '测试/test_skill_prompt_click.py', '测试/test_worker_isolation.py',
              '测试/test_situation.py', '测试/test_contracts_v2.py',
              '测试/test_rules_engine.py', '测试/test_asset_extract.py',
              '测试/test_log_rules.py', '测试/test_diff_scenes.py',
              '测试/test_skill_ir.py', '测试/test_general_coverage.py',
              '测试/test_card_needs.py', '测试/test_ir_conversion.py',
              '测试/test_mini_pool.py', '测试/test_mini_models.py',
              '测试/test_official_adjustments.py', '测试/test_new_models.py',
              '测试/test_local_match.py',
              '测试/test_engine_fuzz_regressions.py',
              '测试/test_engine_never_crashes.py',
              '测试/test_engine_abort_regressions.py',
              '测试/test_standard_models.py']
    try:
        proc = subprocess.run([sys.executable, '-m', 'pytest', *suites, '-q'],
                              cwd=str(ROOT), capture_output=True, timeout=1200,
                              text=True, encoding='utf-8', errors='ignore')
    except subprocess.TimeoutExpired:
        record('unit-tests', False, 'timeout')
        return
    tail = (proc.stdout or '').strip().splitlines()[-1:] or ['']
    record('unit-tests', proc.returncode == 0, tail[0][:120])


def check_engine():
    try:
        proc = subprocess.run([sys.executable, '-X', 'utf8',
                               r'ltk引擎/tests/run_checks.py'],
                              cwd=str(ROOT), capture_output=True, timeout=600,
                              text=True, encoding='utf-8', errors='ignore')
    except subprocess.TimeoutExpired:
        record('engine-checks', False, 'timeout')
        return
    passed = failed = None
    for line in (proc.stdout or '').splitlines():
        if '"passed"' in line:
            try:
                passed = int(line.split(':')[1].strip().strip(','))
            except ValueError:
                pass
        if '"failed"' in line:
            try:
                failed = int(line.split(':')[1].strip().strip(','))
            except ValueError:
                pass
    ok = proc.returncode == 0 and (failed in (None, 0)) and (passed or 0) > 0
    record('engine-checks', ok, f'passed={passed} failed={failed}')


def check_soak(frames_limit=120):
    from sgs_core.app.worker import ScreenWorker
    from sgs_core.decision.action_clicker import ActionClickRefused, execute_action_click

    base = ROOT / '对局记录'
    dirs = sorted([p for p in base.iterdir() if p.is_dir()],
                  key=lambda p: p.stat().st_mtime, reverse=True)[:4]
    frames = []
    for d in dirs:
        fdir = d / 'frames'
        if fdir.exists():
            listed = sorted(fdir.glob('frame-*.png'))
            frames.extend(listed[::max(1, len(listed) // 40)][:40])
    frames = frames[:frames_limit]
    if not frames:
        record('soak', False, '没有可用帧')
        return
    worker = ScreenWorker(ROOT / '临时文件' / '_healthcheck_out',
                          input_driven=True, ui_fallback=True)
    errors = []
    times = []
    violations = 0
    dry_ok = dry_attempts = 0

    def fake_clicker(x, y, dry_run=True, **kw):
        return {'x': int(x), 'y': int(y), 'ok': True}

    for f in frames:
        t = time.perf_counter()
        try:
            worker.analyze(f, window_id=None)
        except Exception as error:  # noqa: BLE001
            errors.append(f'{type(error).__name__}: {error}')
            continue
        times.append((time.perf_counter() - t) * 1000)
        frame = worker.last_frame or {}
        plan = frame.get('plan') or {}
        action = plan.get('structured_action')
        if plan.get('kind') != 'CLICK' or not isinstance(action, dict):
            continue
        kind = str(action.get('kind') or '').upper()
        if kind in ('CONVERT', 'SKILL_SELECT', 'USE_SKILL', 'SKILL', 'ACTIVE_SKILL'):
            if str(frame.get('stage') or '') in ('DISCARD_SELECTION', 'CARD_PICK',
                                                 'MULLIGAN'):
                violations += 1
        dry_attempts += 1
        try:
            execute_action_click(None, action, frame_provider=lambda f=frame: f,
                                 clicker=fake_clicker, dry_run=True, step_timeout=0.05)
            dry_ok += 1
        except ActionClickRefused:
            pass
        except Exception as error:  # noqa: BLE001
            errors.append(f'dry: {type(error).__name__}: {error}')
    times_sorted = sorted(times)
    p95 = times_sorted[int(len(times_sorted) * 0.95)] if times_sorted else 0
    ok = (not errors and violations == 0 and p95 < 2500 and dry_attempts > 0)
    record('soak', ok,
           f'frames={len(times)} errors={len(errors)} violations={violations} '
           f'p95={p95:.0f}ms dry_ok={dry_ok}/{dry_attempts}')


def check_replay(frames=180):
    """离线回放：识别→决策→dry-run 执行，必须 0 异常、执行 100% 成功。"""
    try:
        proc = subprocess.run([sys.executable, '-X', 'utf8',
                               r'脚本/replay_actions.py', '--frames', str(frames),
                               '--fixture-dir', '测试数据/回放帧'],
                              cwd=str(ROOT), capture_output=True, timeout=900,
                              text=True, encoding='utf-8', errors='ignore')
    except subprocess.TimeoutExpired:
        record('replay', False, 'timeout')
        return
    text = proc.stdout or ''
    ok_line = next((line for line in text.splitlines()
                    if 'dry-run 成功' in line), '')
    error_line = next((line for line in text.splitlines()
                       if line.startswith('异常:')), '')
    ok = (proc.returncode == 0 and '成功率 100%' in ok_line
          and '异常: 0' in error_line)
    record('replay', ok, ok_line.strip()[:110] or text.strip()[-110:])


def check_skill_coverage():
    """累计技能触发覆盖门禁：701/701 技能至少触发一次。"""
    path = ROOT / "输出报告" / "技能覆盖统计.json"
    if not path.exists():
        record("skill_coverage", False, "缺少 输出报告/技能覆盖统计.json")
        return
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except Exception as error:
        record("skill_coverage", False, f"读取失败: {error}")
        return
    skills = data.get("skills") or {}
    generals = data.get("generals") or {}
    known = int(skills.get("known", 0) or 0)
    triggered = int(skills.get("triggered", 0) or 0)
    covered_generals = int(generals.get("covered", 0) or 0)
    ok = known > 0 and triggered >= known and covered_generals >= int(
        generals.get("known", 0) or 0)
    record("skill_coverage", ok,
           f"技能 {triggered}/{known}，武将 {covered_generals}/"
           f"{generals.get('known', 0)}，缺 {skills.get('missing_count', 0)}")


def check_assets():
    """规则资产（Phase 1）必须存在且通过校验。"""
    try:
        proc = subprocess.run([sys.executable, '-X', 'utf8',
                               r'脚本/资产/validate_assets.py'],
                              cwd=str(ROOT), capture_output=True, timeout=180,
                              text=True, encoding='utf-8', errors='ignore')
    except subprocess.TimeoutExpired:
        record('assets', False, 'timeout')
        return
    text = (proc.stdout or '').strip().splitlines()
    counts = next((line.strip() for line in text if '"counts"' in line), '')
    ok = proc.returncode == 0 and 'PASS' in (proc.stdout or '')
    record('assets', ok, counts or (text[-1] if text else ''))


def check_coverage():
    """武将 IR 覆盖率门禁：标准武将必须全部 IR 化。"""
    standard = ['guanyu', 'zhangfei', 'caocao', 'simayi', 'guojia', 'zhaoyun',
                'zhouyu', 'luxun', 'sunquan', 'huatuo', 'lvbu', 'xiahoudun',
                'xuchu', 'zhangliao', 'huanggai', 'ganning', 'lvmeng', 'machao']
    try:
        proc = subprocess.run([sys.executable, '-X', 'utf8',
                               r'脚本/资产/生成覆盖报表.py'],
                              cwd=str(ROOT), capture_output=True, timeout=180,
                              text=True, encoding='utf-8', errors='ignore')
    except subprocess.TimeoutExpired:
        record('coverage', False, 'timeout')
        return
    if proc.returncode != 0:
        record('coverage', False, (proc.stdout or '')[-120:])
        return
    report_path = ROOT / '规则资产' / '武将覆盖报表.json'
    import json as _json
    report = _json.loads(report_path.read_text(encoding='utf-8'))
    by_id = {row['id']: row for row in report.get('generals') or []}
    missing = [gid for gid in standard if by_id.get(gid, {}).get('state') != 'FULL_IR']
    stats = report.get('stats') or {}
    pool = report.get('playable_pool') or {}
    pool_ok = not pool.get('missing') and pool.get('in_assets', 0) >= 140
    ok = not missing and stats.get('full_ir', 0) >= 350 and pool_ok
    record('coverage', ok,
           f"标准武将缺失: {missing}" if missing
           else (f"full_ir={stats.get('full_ir')} "
                 f"variant={stats.get('full_ir_variant', 0)} "
                 f"partial={stats.get('partial_ir')} "
                 f"playable={pool.get('fully_covered')}/{pool.get('in_assets')}"))


def check_mini_pool():
    """小程序武将池门禁：351 将解析、Skill IR 全覆盖（变体感知）、版本差异可追溯。"""
    scripts = ['脚本/资产/构建小程序武将池.py',
               '脚本/资产/构建小程序SkillIR.py',
               '脚本/资产/小程序覆盖报表.py']
    for script in scripts:
        try:
            proc = subprocess.run([sys.executable, '-X', 'utf8', script],
                                  cwd=str(ROOT), capture_output=True,
                                  timeout=300, text=True, encoding='utf-8',
                                  errors='ignore')
        except subprocess.TimeoutExpired:
            record('mini_pool', False, f'{script} timeout')
            return
        if proc.returncode != 0:
            record('mini_pool', False, f'{script}: {(proc.stdout or "")[-100:]}')
            return
    import json as _json
    report = _json.loads((ROOT / '规则资产' / '小程序覆盖报表.json')
                         .read_text(encoding='utf-8'))
    pool = report.get('pool') or {}
    mini = report.get('mini_skill_ir') or {}
    ok = (pool.get('generals') == 351
          and mini.get('covered_segments') == mini.get('skill_segments')
          and mini.get('entry_coverage_pct') == 100.0
          and (report.get('variance') or {}).get('count', 0) >= 50)
    record('mini_pool', ok,
           f"generals={pool.get('generals')} "
           f"ir={mini.get('covered_segments')}/{mini.get('skill_segments')} "
           f"variant_skills={(report.get('variance') or {}).get('count')} "
           f"exec_est={mini.get('executable_estimate')}")


def check_official_adjustments():
    """官方公告技能调整门禁：公告可追溯、文本已应用、过期建模被标记。"""
    for script in (r'脚本/资产/应用官方技能调整.py',
                   r'脚本/资产/建模一致性检查.py'):
        try:
            proc = subprocess.run([sys.executable, '-X', 'utf8', script],
                                  cwd=str(ROOT), capture_output=True,
                                  timeout=300, text=True, encoding='utf-8',
                                  errors='ignore')
        except subprocess.TimeoutExpired:
            record('official_adjustments', False, f'{script} timeout')
            return
        if proc.returncode != 0:
            record('official_adjustments', False,
                   f'{script}: {(proc.stdout or "")[-100:]}')
            return
    import json as _json
    adjustments = _json.loads((ROOT / '规则资产' / '官方技能调整.json')
                              .read_text(encoding='utf-8'))
    report = _json.loads((ROOT / '规则资产' / '建模一致性报告.json')
                         .read_text(encoding='utf-8'))
    items = adjustments.get('adjustments') or []
    stale = report.get('stale') or []
    changed_generals = {row.get('general') for row in items
                        if row.get('status') == 'pending'}
    queue_path = ROOT / '规则资产' / '建模待重建.json'
    queue = []
    if queue_path.exists():
        queue = [row.get('template_id') for row in
                 _json.loads(queue_path.read_text(encoding='utf-8'))
                 .get('models') or []]
    ok = (bool(items)
          and all(row.get('source_urls') for row in items)
          and not stale
          and len(queue) <= 10
          and changed_generals & set(queue) == set(queue))
    record('official_adjustments', ok,
           f"公告={len(items)} 已应用文本={len(changed_generals)} "
           f"文本一致性差异={len(stale)} 待重建建模={len(queue)}")


def check_mini_models():
    """小程序武将建模执行层门禁（自有世界模型资产）。"""
    try:
        proc = subprocess.run([sys.executable, '-X', 'utf8',
                               r'脚本/资产/小程序建模覆盖.py'],
                              cwd=str(ROOT), capture_output=True, timeout=300,
                              text=True, encoding='utf-8', errors='ignore')
    except subprocess.TimeoutExpired:
        record('mini_models', False, 'timeout')
        return
    if proc.returncode != 0:
        record('mini_models', False, (proc.stdout or '')[-120:])
        return
    import json as _json
    data = _json.loads((ROOT / '规则资产' / '小程序建模覆盖.json')
                       .read_text(encoding='utf-8'))
    generals = data.get('generals') or {}
    skills = data.get('skills') or {}
    uncompiled = (skills.get('status_breakdown') or {}).get('UNCOMPILED', 0)
    pending = data.get('pending_rebuild') or []
    ok = (generals.get('pool') == 351
          and generals.get('modeled', 0) >= 290
          and skills.get('executable') == skills.get('total')
          and uncompiled == 0
          and (data.get('coverage_pct') or 0) >= 80
          and not pending)
    record('mini_models', ok,
           f"generals={generals.get('modeled')}/{generals.get('pool')} "
           f"skills={skills.get('executable')}/{skills.get('total')} "
           f"uncompiled={uncompiled} coverage={data.get('coverage_pct')}% "
           f"missing={generals.get('missing')} "
           f"pending_rebuild={len(pending)}")


def check_card_needs():
    """card_needs 门禁：存在、可复现、装备联动不得标为必备。"""
    try:
        proc = subprocess.run([sys.executable, '-X', 'utf8',
                               r'脚本/资产/生成card_needs.py'],
                              cwd=str(ROOT), capture_output=True, timeout=180,
                              text=True, encoding='utf-8', errors='ignore')
    except subprocess.TimeoutExpired:
        record('card_needs', False, 'timeout')
        return
    if proc.returncode != 0:
        record('card_needs', False, (proc.stdout or '')[-120:])
        return
    import json as _json
    path = ROOT / '规则资产' / '武将card_needs.json'
    data = _json.loads(path.read_text(encoding='utf-8'))
    text = _json.dumps(data, ensure_ascii=False)
    generals = data.get('generals') or {}
    pool = _json.loads((ROOT / '规则资产' / '可玩武将池.json').read_text(encoding='utf-8'))
    asset = _json.loads((ROOT / '规则资产' / 'generals.json').read_text(encoding='utf-8'))['items']
    missing = [gid for gid in pool.get('generals') or []
               if gid in asset and gid not in generals]
    bad_required = any(item.get('required') for general in generals.values()
                       for item in (general.get('conditional_equipment') or []))
    ok = (data.get('schema') == 'card-needs/1' and not missing
          and '"required": true' not in text and not bad_required)
    record('card_needs', ok,
           f'generals={len(generals)} missing={missing[:5]}' if not ok
           else f'generals={len(generals)} 装备联动均为条件性')


def check_hygiene():
    base = ROOT / '对局记录'
    sessions = [p for p in base.iterdir() if p.is_dir()] if base.exists() else []
    count = len(sessions)
    record('sessions<=5', count <= 5, f'当前 {count} 份')
    try:
        import shutil
        free_gb = shutil.disk_usage(str(ROOT)).free / 1024 ** 3
    except OSError:
        free_gb = 0.0
    record('disk>=2GB', free_gb >= 2.0, f'剩余 {free_gb:.1f}GB')


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--frames', type=int, default=120)
    args = parser.parse_args()
    started = time.time()
    check_compile()
    check_tests()
    check_engine()
    check_assets()
    check_coverage()
    check_card_needs()
    check_mini_pool()
    check_mini_models()
    check_official_adjustments()
    check_skill_coverage()
    check_soak(args.frames)
    check_replay(max(60, args.frames * 2))
    check_hygiene()
    failed = [name for name, ok, _ in RESULT if not ok]
    print('\n===== 健康检查结果 =====')
    for name, ok, detail in RESULT:
        print(f"{'PASS' if ok else 'FAIL'}  {name:16s} {detail}")
    print(f"耗时 {time.time() - started:.1f}s | "
          f"{'全部通过' if not failed else '失败: ' + ', '.join(failed)}")
    return 0 if not failed else 1


if __name__ == '__main__':
    sys.exit(main())
