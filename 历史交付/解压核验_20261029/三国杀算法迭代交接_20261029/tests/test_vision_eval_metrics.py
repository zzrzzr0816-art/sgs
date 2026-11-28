"""评测指标与配对逻辑的单元测试（全部在合成数据上跑，不读用户素材）。"""

from __future__ import annotations

import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))

from vision_eval import common  # noqa: E402
from vision_eval.metrics import (  # noqa: E402
    Box,
    average_precision,
    evaluate,
    interpolated_ap,
    iou,
    iou_matrix_stats,
    match_image,
)

CLASS_NAMES = {0: "a", 1: "b"}


def box(class_id: int, x0: float, y0: float, x1: float, y1: float, score: float = 1.0) -> Box:
    return Box("img", class_id, x0, y0, x1, y1, score)


def test_iou_identical_and_disjoint() -> None:
    a = box(0, 0, 0, 10, 10)
    assert iou(a, a) == pytest.approx(1.0)
    assert iou(a, box(0, 20, 20, 30, 30)) == 0.0


def test_iou_half_overlap() -> None:
    a = box(0, 0, 0, 10, 10)
    b = box(0, 5, 0, 15, 10)
    assert iou(a, b) == pytest.approx(50 / 150)


def test_iou_zero_area_is_zero() -> None:
    a = box(0, 0, 0, 0, 10)
    assert iou(a, box(0, 0, 0, 10, 10)) == 0.0


def test_interpolated_ap_perfect() -> None:
    points = [(0.5, 1.0), (1.0, 1.0)]
    assert interpolated_ap(points) == pytest.approx(1.0)


def test_interpolated_ap_single_tp_at_half_recall() -> None:
    # 期望值由 numpy 复刻 pycocotools 公式（np.searchsorted(recThrs, mrec, 'right') - 1，
    # mrec=[0,0.5,1]、mpre=[0,1,0]）算出 = 0.9900990099009901，即 100/101。
    points = [(0.5, 1.0)]
    assert interpolated_ap(points) == pytest.approx(100 / 101, abs=1e-9)


def test_average_precision_two_gt_one_hit_one_false() -> None:
    # 两图各出 1 框：先高分命中、后低分误检，最大 recall 只到 0.5。
    # 同一 pycocotools 复刻公式给出 0.7425742574257426（75/101）。
    ap, points = average_precision([1, 0], [0, 1], 2)
    assert points[0] == (0.5, 1.0)
    assert ap == pytest.approx(75 / 101, abs=1e-9)


def test_match_image_greedy_by_score() -> None:
    gt = [box(0, 0, 0, 10, 10)]
    preds = [box(0, 0, 0, 10, 10, score=0.2), box(0, 1, 1, 11, 11, score=0.9)]
    res = match_image(preds, gt, 0.5)
    assert res.matched_pred_indices == {1}
    assert res.matched_gt_indices == {0}


def test_match_image_class_aware() -> None:
    gt = [box(0, 0, 0, 10, 10)]
    preds = [box(1, 0, 0, 10, 10, score=0.9)]
    res = match_image(preds, gt, 0.5)
    assert res.matched_pred_indices == set()
    assert res.matched_gt_indices == set()


def test_match_image_one_to_one() -> None:
    gt = [box(0, 0, 0, 10, 10)]
    preds = [box(0, 0, 0, 10, 10, score=0.9), box(0, 0, 0, 10, 10, score=0.8)]
    res = match_image(preds, gt, 0.5)
    assert len(res.pairs) == 1


def test_evaluate_perfect_predictions() -> None:
    preds = {"i1": [box(0, 0, 0, 10, 10, 0.9)], "i2": [box(1, 0, 0, 5, 5, 0.8)]}
    gts = {"i1": [box(0, 0, 0, 10, 10)], "i2": [box(1, 0, 0, 5, 5)]}
    result, per_image = evaluate(preds, gts, CLASS_NAMES)
    assert result.map50 == pytest.approx(1.0)
    assert result.map50_95 == pytest.approx(1.0)
    assert result.overall_precision == pytest.approx(1.0)
    assert result.overall_recall == pytest.approx(1.0)
    assert {m.class_name for m in result.per_class} == {"a", "b"}
    assert len(per_image) == 2


def test_evaluate_missed_detection_halves_recall() -> None:
    preds = {"i1": [box(0, 0, 0, 10, 10, 0.9)]}
    gts = {"i1": [box(0, 0, 0, 10, 10), box(0, 20, 20, 30, 30)]}
    result, _ = evaluate(preds, gts, CLASS_NAMES)
    metric = result.per_class[0]
    assert metric.recall == pytest.approx(0.5)
    assert metric.fn == 1
    # 单张图内 2 个真值只命中 1 个：该类只有 1 条预测，PR 曲线只有一个点
    # (recall=0.5, precision=1)，最大 recall 停在 0.5，与单点情形同构 → 100/101。
    assert metric.ap50 == pytest.approx(100 / 101, abs=1e-9)

def test_evaluate_empty_predictions() -> None:
    gts = {"i1": [box(0, 0, 0, 10, 10)]}
    result, _ = evaluate({}, gts, CLASS_NAMES)
    assert result.overall_recall == 0.0
    assert result.map50 == 0.0
    assert result.per_class[0].n_pred == 0


def test_iou_matrix_stats_buckets() -> None:
    preds = {"i1": [box(4, 0, 0, 10, 10, 0.9)]}
    gts = {"i1": [box(22, 0, 0, 10, 10), box(22, 100, 100, 110, 110)]}
    stats = iou_matrix_stats(preds, gts, 4, 22)
    assert stats["pairs"] == 2
    assert stats["overlapping"] == 1
    assert stats["ratio"] == pytest.approx(0.5)
    assert stats["buckets"]["0.9-1.0"] == 1  # type: ignore[index]


def test_count_yolo_boxes_empty_and_invalid(tmp_path: Path) -> None:
    file = tmp_path / "a.txt"
    file.write_text("\n0 0.5 0.5 0.2 0.2\nbad line\n1 0.1 0.1 0.1 0.1\n", encoding="utf-8")
    rows, boxes, hist = common.count_yolo_boxes(file)
    assert rows == 2
    assert boxes == 2
    assert hist == {0: 1, 1: 1}


def test_scan_label_dir_counts_empty_files(tmp_path: Path) -> None:
    (tmp_path / "empty.txt").write_text("", encoding="utf-8")
    (tmp_path / "full.txt").write_text("0 0.5 0.5 0.1 0.1\n", encoding="utf-8")
    asset = common.scan_label_dir(tmp_path)
    assert asset.label_file_count == 2
    assert asset.empty_label_count == 1
    assert asset.box_count == 1


def test_read_results_csv_peaks(tmp_path: Path) -> None:
    file = tmp_path / "results.csv"
    file.write_text(
        "epoch,metrics/precision(B),metrics/recall(B),metrics/mAP50(B),metrics/mAP50-95(B)\n"
        "1,0.1,0.1,0.2,0.1\n"
        "2,0.5,0.6,0.9,0.4\n"
        "3,0.4,0.5,0.8,0.3\n",
        encoding="utf-8",
    )
    info = common.read_results_csv(file)
    assert info["rows"] == 3
    assert info["peak_mAP50"] == pytest.approx(0.9)
    assert info["peak_mAP50_epoch"] == 2
    assert info["last_mAP50"] == pytest.approx(0.8)


def test_count_yaml_classes(tmp_path: Path) -> None:
    file = tmp_path / "data.yaml"
    file.write_text(
        "path: /tmp/x\ntrain: images/train\nnames:\n  0: player_frame\n  1: name_plate\n",
        encoding="utf-8",
    )
    info = common.count_yaml_classes(file)
    assert info["class_count"] == 2
    assert info["class_names"] == ["player_frame", "name_plate"]


def test_fast_image_key_changes_with_content(tmp_path: Path) -> None:
    first = tmp_path / "a.png"
    first.write_bytes(b"abc")
    key1 = common.file_sha256(first)
    first.write_bytes(b"abd")
    assert common.file_sha256(first) != key1
