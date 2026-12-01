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


def test_model_consistency_flags_stale_models():
    report = _ensure('建模一致性报告.json', '建模一致性检查.py')
    stale = {row['template_id'] for row in report.get('stale') or []}
    # 本轮官方调整过的 3 个武将必须被标记为待重建
    assert {'极/权/极何太后', '界限/将4界/界蔡夫人',
            '限定/谋/谋貂蝉'} <= stale
    assert report.get('stale_count', 0) <= 10
