"""官方技能调整（微信小游戏公告）应用与建模一致性测试。"""
import json
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
ASSETS = ROOT / '规则资产'
SRC = ROOT / '武将原始信息'


def _json(name):
    return json.loads((ASSETS / name).read_text(encoding='utf-8'))


def _ensure(name, script):
    if not (ASSETS / name).exists():
        subprocess.run([sys.executable, '-X', 'utf8',
                        str(ROOT / '脚本' / '资产' / script)],
                       cwd=str(ROOT), check=True, capture_output=True,
                       timeout=300)
    return _json(name)


def _txt(template_id):
    path = SRC / (template_id + '.txt')
    return path.read_text(encoding='utf-8-sig')


def test_adjustments_have_official_sources():
    data = _json('官方技能调整.json')
    assert data.get('schema') == 'official-skill-adjustments/1'
    items = data['adjustments']
    assert len(items) >= 3
    for item in items:
        assert item.get('source_urls'), item['id']
        assert item.get('old_text') and item.get('new_text'), item['id']
        assert item.get('announcement_date'), item['id']


def test_jihetaihou_fuyin_updated():
    data = _json('官方技能调整.json')
    item = next(row for row in data['adjustments']
                if row['id'] == 'adj-20261019-jihetaihou-fuyin')
    text = _txt(item['general'])
    assert item['new_text'] in text
    assert item['old_text'] not in text


def test_jiecaifuren_xianzhou_updated():
    data = _json('官方技能调整.json')
    item = next(row for row in data['adjustments']
                if row['id'] == 'adj-20261019-jiecaifuren-xianzhou')
    text = _txt(item['general'])
    assert item['new_text'] in text


def test_moudiaochan_updated():
    data = _json('官方技能调整.json')
    text = _txt('限定/谋/谋貂蝉')
    for item in data['adjustments']:
        if item['general'] == '限定/谋/谋貂蝉':
            assert item['new_text'] in text, item['skill']


def test_mouzhangfei_already_applied():
    data = _json('官方技能调整.json')
    item = next(row for row in data['adjustments']
                if row['id'] == 'adj-20260921-mouzhangfei-xieji')
    assert item['status'] == 'already_applied'
    text = _txt(item['general'])
    # 公告与游戏内 OCR 文本仅有标点差异（“，然后” vs “。然后”），按关键子句核验
    assert '然后你摸X张牌' in text
    assert '【杀】造成过的伤害总值，最大为3' in text


def test_official_adjusted_models_rebuilt_or_queued():
    report = _ensure('建模一致性报告.json', '建模一致性检查.py')
    # 文本层与建模来源摘要必须保持一致（不残留旧文本）
    assert report.get('stale_count') == 0
    _ensure('建模待重建.json', '标记建模待重建.py')
    # 3 个官方调整武将必须已按新文本重建为 EXECUTABLE（或仍留在待重建队列）
    for tid in ('极/权/极何太后', '界限/将4界/界蔡夫人', '限定/谋/谋貂蝉'):
        model = _runtime_model(tid)
        assert model is not None
        if model.get('execution_status') == 'EXECUTABLE':
            for skill in model.get('skills') or []:
                assert skill.get('status') == 'EXECUTABLE'
                assert skill.get('executable_ir')
        else:
            queue = _ensure('建模待重建.json', '标记建模待重建.py')
            queued = {row['template_id'] for row in queue.get('models') or []}
            assert tid in queued


def test_pending_rebuild_models_not_executable():
    queue = _ensure('建模待重建.json', '标记建模待重建.py')
    for row in queue.get('models') or []:
        tid = row['template_id']
        for path in (Path(ROOT) / '武将建模').rglob('*.json'):
            if path.name.endswith('.source.json'):
                continue
            if path.name != tid.split('/')[-1] + '.json':
                continue
            data = json.loads(path.read_text(encoding='utf-8'))
            if data.get('template_id') != tid:
                continue
            assert data.get('execution_status') != 'EXECUTABLE'
            for skill in data.get('skills') or []:
                if skill.get('rebuild_required'):
                    assert skill.get('status') == 'UNCOMPILED'
                    assert skill.get('executable_ir') is None


def _runtime_model(template_id):
    models_dir = Path(ROOT) / '武将建模'
    for path in models_dir.rglob("*.json"):
        if path.name.endswith('.source.json'):
            continue
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            continue
        if isinstance(data, dict) and data.get("template_id") == template_id \
                and data.get("schema_version") == "runtime-character/1.0":
            return data
    return None


def test_rebuilt_models_reflect_official_rules():
    ji = _runtime_model("极/权/极何太后")
    assert ji and ji["execution_status"] == "EXECUTABLE"
    fuyin = next(s for s in ji["skills"] if s["name"] == "覆胤")
    listeners = fuyin["executable_ir"]["listeners"]
    draw_modify = next(l for l in listeners if l.get("stage") == "DRAW_MODIFY")
    assert draw_modify["effects"][0]["value"] == 3
    draw_end = next(l for l in listeners if l.get("stage") == "DRAW_END")
    assert draw_end["effects"][0].get("count_from") == "RECIPIENT_BASE_DRAW"

    mou = _runtime_model("限定/谋/谋貂蝉")
    assert mou and mou["execution_status"] == "EXECUTABLE"
    lijian = next(s for s in mou["skills"] if s["name"] == "离间")
    assert lijian["executable_ir"]["effects"][0].get("allow_wushuang") is True
    biyue = next(s for s in mou["skills"] if s["name"] == "闭月")
    assert biyue["executable_ir"].get("optional") is True

    cai = _runtime_model("界限/将4界/界蔡夫人")
    assert cai and cai["execution_status"] == "EXECUTABLE"
    xianzhou = next(s for s in cai["skills"] if s["name"] == "献州")
    assert xianzhou["executable_ir"]["effects"][0]["op"] == "XIANZHOU"
