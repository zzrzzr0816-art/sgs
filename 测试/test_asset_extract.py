"""规则资产提取器的单元测试（Phase 1 回归保护）。"""
import importlib.util
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
EXTRACTOR = ROOT / '脚本' / '资产' / 'extract_freekill_assets.py'


def _load_extractor():
    spec = importlib.util.spec_from_file_location('extract_freekill_assets', EXTRACTOR)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


extractor = _load_extractor()


def test_find_blocks_ignores_braces_inside_strings_and_comments():
    lua = '''
    local a = fk.CreateCard{
      name = "slash",
      desc = "含有 } 的字符串",
      nested = { x = 1 },
    }
    -- 注释里 { }
    local b = fk.CreateCard{ name = "jink" }
    '''
    blocks = extractor.find_blocks(lua, 'fk.CreateCard')
    assert len(blocks) == 2
    first = lua[blocks[0][0]:blocks[0][1]]
    assert '含有 } 的字符串' in first


def test_parse_fields_types():
    block = '''fk.CreateCard{
      name = "slash",
      type = Card.TypeBasic,
      is_damage_card = true,
      is_passive = false,
      count = 3,
      skill = "slash_skill",
    }'''
    fields = extractor.parse_fields(block)
    assert fields['name'] == 'slash'
    assert fields['is_damage_card'] is True
    assert fields['is_passive'] is False
    assert fields['count'] == 3
    assert fields['type'] == 'Card.TypeBasic'


def test_type_text_normalization():
    assert extractor._type_text('Card.TypeBasic') == 'basic'
    assert extractor._type_text('Card.TypeTrick') == 'trick'
    assert extractor._type_text('Card.TypeEquip') == 'equip'
    assert extractor._type_text(None) is None


def test_assets_validate_pass():
    assets = ROOT / '规则资产'
    if not (assets / 'cards.json').exists():
        pytest.skip('规则资产未生成')
    proc = subprocess.run([sys.executable, '-X', 'utf8',
                           str(ROOT / '脚本' / '资产' / 'validate_assets.py')],
                          cwd=str(ROOT), capture_output=True, timeout=120,
                          text=True, encoding='utf-8', errors='ignore')
    assert proc.returncode == 0, (proc.stdout or '')[-800:] + (proc.stderr or '')[-400:]
    assert 'PASS' in (proc.stdout or '')
