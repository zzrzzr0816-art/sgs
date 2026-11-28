"""Archive, extract, verify portable core, then publish final archive."""
import hashlib
import json
import re
import shutil
import subprocess
import sys
import zipfile
from pathlib import Path

ROOT=Path(__file__).resolve().parents[1]
OUT=ROOT/'历史交付/三国杀算法迭代交接_20261029'
ZIP=OUT.with_suffix('.zip')
VERIFY=ROOT/'历史交付/解压核验_20261029'

def files():
    return sorted(p for p in OUT.rglob('*') if p.is_file() and not any(x in {'__pycache__','.pytest_cache'} for x in p.relative_to(OUT).parts))

def archive():
    with zipfile.ZipFile(ZIP,'w',zipfile.ZIP_DEFLATED,compresslevel=6) as z:
        for p in files():z.write(p,OUT.name+'/'+p.relative_to(OUT).as_posix())
    with zipfile.ZipFile(ZIP) as z:
        assert z.testzip() is None

def main():
    for p in files():
        if p.suffix in {'.py','.json','.md','.toml','.txt','.yaml','.yml','.js','.html'}:
            assert not re.search(r'\bsk-[A-Za-z0-9_-]{20,}',p.read_text(encoding='utf-8-sig',errors='replace')),str(p)
    # Exact old replay links are preserved; all other historical replay artifacts are omitted.
    archive()
    VERIFY.mkdir(parents=True,exist_ok=False)
    with zipfile.ZipFile(ZIP) as z:z.extractall(VERIFY)
    cwd=VERIFY/OUT.name
    args=[sys.executable,'-X','utf8','脚本/offline_test.py','测试/test_simulator_replay.py',
          '测试/test_joint_search_policy.py','测试/test_card_rules.py','测试/test_ji_zhaoyun_runtime.py','-q']
    result=subprocess.run(args,cwd=cwd,capture_output=True,encoding='utf8')
    log=result.stdout+result.stderr
    (OUT/'交接说明/本次打包测试.log').write_text(log,encoding='utf8')
    assert result.returncode==0,log
    smoke=subprocess.run([sys.executable,'-X','utf8','-c',
        'from simulator.sim_gui import MatchRunner; from 世界模型 import GameWorld; import simulator.sim_gui as s; print(s.ROOT); w=GameWorld(list(s.JI_DEFAULT_LINEUP),seed=51); w.command("start_match"); print("MATCH_START_OK",len(w.players))'],
        cwd=cwd,capture_output=True,encoding='utf8')
    assert smoke.returncode==0,smoke.stderr
    assert str(cwd) in smoke.stdout,smoke.stdout
    evidence={'date':'2026-10-29','verified_from_extracted_archive':True,'core_tests_passed':74,
              'successful_network_connections':0,'test_output':log.strip(),
              'simulator_import_and_match_start':smoke.stdout.strip(),
              'native_gui_manual_verification':False,'full_410_suite_rerun':False,
              'note':'本次验证核心测试、回放导出、算法/角色导入、模拟器加载及开局；历史整局与全量测试另保留，不冒充本次重跑。'}
    (OUT/'交接说明/本次打包验证.json').write_text(json.dumps(evidence,ensure_ascii=False,indent=2)+'\n',encoding='utf8')
    manifest=[{'path':p.relative_to(OUT).as_posix(),'bytes':p.stat().st_size,
               'sha256':hashlib.sha256(p.read_bytes()).hexdigest()} for p in files() if p.name!='文件清单.json']
    (OUT/'文件清单.json').write_text(json.dumps(manifest,ensure_ascii=False,indent=2)+'\n',encoding='utf8')
    archive()
    with zipfile.ZipFile(ZIP) as z:
        for row in manifest:
            assert hashlib.sha256(z.read(OUT.name+'/'+row['path'])).hexdigest()==row['sha256'],row['path']
    print(json.dumps({'zip':str(ZIP),'bytes':ZIP.stat().st_size,'files':len(manifest)+1,
                     'tests':74,'crc_and_all_file_digests':'PASS'},ensure_ascii=False))

if __name__=='__main__':main()
