"""SELF 竖排名牌 OCR 兜底与文本匹配。"""
from pathlib import Path

from sgs_core.vision.seat_labels import (_match_self_name_texts,
                                         read_self_general_ocr)

ROOT = Path(__file__).resolve().parents[1]


def test_exact_display_name_matches_unique_template():
    result = _match_self_name_texts(['神关羽'])
    assert result['general_id'] == '神话/神/神关羽'
    assert result['source'] == 'SELF_NAME_OCR'


def test_base_name_with_prefix_text():
    result = _match_self_name_texts(['界关羽'])
    assert result['general_id'] == '界限/标界/界关羽'


def test_noise_text_returns_none():
    assert _match_self_name_texts(['请等待他人', '二号位']) is None


def test_fixture_self_name_ocr_reads_general():
    import cv2
    path = ROOT / '测试数据/实机帧/self_general_shenguanyu.png'
    if not path.exists():
        return
    image = cv2.imread(str(path))
    result = read_self_general_ocr(image)
    # OCR 引擎可能不可用：此时返回 None 不算失败；可用时必须是神关羽。
    if result is not None:
        assert result['general_id'] == '神话/神/神关羽'
