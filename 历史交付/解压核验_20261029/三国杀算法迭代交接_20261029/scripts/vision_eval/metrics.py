"""COCO 风格检测评价指标（无第三方依赖，供真实权重的本地评测与单元测试共用）。

约定：框一律用像素坐标 (x0, y0, x1, y1)，类别用整数 class_id。
匹配规则为「同类别、单次匹配、按置信度降序贪心、IoU >= iou_thr」，与 pycocotools 一致。
"""

from __future__ import annotations

from collections import defaultdict
from dataclasses import dataclass, field


@dataclass
class Box:
    """一个检测框或真值框。"""

    image_id: str
    class_id: int
    x0: float
    y0: float
    x1: float
    y1: float
    score: float = 1.0

    @property
    def xyxy(self) -> tuple[float, float, float, float]:
        return (self.x0, self.y0, self.x1, self.y1)

    @property
    def width(self) -> float:
        return max(0.0, self.x1 - self.x0)

    @property
    def height(self) -> float:
        return max(0.0, self.y1 - self.y0)

    @property
    def area(self) -> float:
        return self.width * self.height


def iou(a: Box, b: Box) -> float:
    """交并比；任一方面积为 0 时按 0 处理。"""
    ix0 = max(a.x0, b.x0)
    iy0 = max(a.y0, b.y0)
    ix1 = min(a.x1, b.x1)
    iy1 = min(a.y1, b.y1)
    iw = ix1 - ix0
    ih = iy1 - iy0
    if iw <= 0.0 or ih <= 0.0:
        return 0.0
    inter = iw * ih
    union = a.area + b.area - inter
    if union <= 0.0:
        return 0.0
    return inter / union


@dataclass
class ImageResult:
    """一张图的匹配明细，逐条写入 pred_vs_gt.jsonl。"""

    image_id: str
    image_path: str
    width: int
    height: int
    gt: list[Box] = field(default_factory=list)
    matched_gt_indices: set[int] = field(default_factory=set)
    matched_pred_indices: set[int] = field(default_factory=set)
    pairs: list[tuple[int, int, float]] = field(default_factory=list)  # (pred_idx, gt_idx, iou)


def match_image(
    predictions: list[Box],
    ground_truths: list[Box],
    iou_thr: float,
) -> ImageResult:
    """在单张图内做贪心匹配，返回命中下标集合与配对明细。

    预测按 score 降序、真值按面积升序（面积小的先被占用），与 COCO 评估一致。
    """
    res = ImageResult(image_id="", image_path="", width=0, height=0)
    res.gt = list(ground_truths)
    order = sorted(range(len(predictions)), key=lambda i: (-predictions[i].score, i))
    gt_by_class: dict[int, list[int]] = defaultdict(list)
    for gi, g in enumerate(ground_truths):
        gt_by_class[g.class_id].append(gi)
    for cls in gt_by_class:
        gt_by_class[cls].sort(key=lambda gi: (ground_truths[gi].area, gi))

    for pi in order:
        p = predictions[pi]
        best_gi = -1
        best_iou = 0.0
        for gi in gt_by_class.get(p.class_id, []):
            if gi in res.matched_gt_indices:
                continue
            value = iou(p, ground_truths[gi])
            if value > best_iou:
                best_iou = value
                best_gi = gi
        if best_gi >= 0 and best_iou >= iou_thr:
            res.matched_gt_indices.add(best_gi)
            res.matched_pred_indices.add(pi)
            res.pairs.append((pi, best_gi, best_iou))
    return res


def average_precision(tp: list[int], fp: list[int], n_gt: int) -> float:
    """由按置信度降序的 TP/FP 序列算 101 点插值 AP。

    返回 (ap, precision_at_recall_curve)。n_gt == 0 时无定义，调用方应跳过该类别。
    """
    if n_gt <= 0:
        raise ValueError("n_gt must be > 0")
    if not tp and not fp:
        return 0.0, []
    tp_cum = 0
    fp_cum = 0
    points: list[tuple[float, float]] = []
    for t, f in zip(tp, fp):
        tp_cum += t
        fp_cum += f
        recall = tp_cum / n_gt
        precision = tp_cum / (tp_cum + fp_cum) if (tp_cum + fp_cum) else 0.0
        points.append((recall, precision))
    return interpolated_ap(points), points


def interpolated_ap(points: list[tuple[float, float]]) -> float:
    """101 点 recall 网格上的插值 AP（COCO 用法，百分比不乘 100）。

    points 必须是 recall 递增的 PR 轨迹。recall 网格外的点按 0 计入，
    与 pycocotools 在最大 recall 不足 1 时压低 AP 的行为一致。
    """
    if not points:
        return 0.0
    # 先按 recall 排序；PR 轨迹在同一 recall 下取最高 precision 才能做后向单调化。
    ordered = sorted(points, key=lambda p: (p[0], -p[1]))
    recalls = [max(0.0, min(1.0, p[0])) for p in ordered]
    precisions = [p[1] for p in ordered]
    # mrec / mpre 必须保持同一长度，后向单调化才成立；在首尾补点保证网格覆盖 [0, 1]。
    mrec = [0.0]
    mrec.extend(recalls)
    mpre = [0.0]
    mpre.extend(precisions)
    if mrec[-1] < 1.0:
        mrec.append(1.0)
        mpre.append(0.0)
    else:
        mrec[-1] = 1.0
    for index in range(len(mpre) - 2, -1, -1):
        mpre[index] = max(mpre[index], mpre[index + 1])
    # 取每个 recall 网格点上「最后一个 mrec <= target」的单调化 precision。
    # searchsorted(recThrs, mrec, side='right') - 1 在网格点恰好等于某个 mrec 时
    # 会选中该点自身之后一格，等价于此处推进到 <= target 的最后一个下标。
    # mrec 首元素恒为 0.0，保证下标永不越界为 -1。
    total = 0.0
    cursor = 0
    for step in range(101):
        target = step / 100.0
        while cursor + 1 < len(mrec) and mrec[cursor + 1] <= target:
            cursor += 1
        total += mpre[cursor]
    return total / 101.0


def _selfcheck() -> None:  # pragma: no cover - 手工排查用
    assert interpolated_ap([(0.5, 1.0)]) == 0.5, interpolated_ap([(0.5, 1.0)])


IOU_THRESHOLDS: tuple[float, ...] = tuple(round(0.5 + 0.05 * i, 2) for i in range(10))
CONF_THRESHOLDS: tuple[float, ...] = tuple(i / 100.0 for i in range(1, 100))


@dataclass
class ClassMetrics:
    class_id: int
    class_name: str
    n_gt: int
    n_pred: int
    tp: int
    fp: int
    fn: int
    precision: float
    recall: float
    f1: float
    ap50: float
    ap50_95: float
    peak_f1: float
    conf_at_best_f1: float
    mean_matched_iou: float
    mean_loc_error_px: float


@dataclass
class EvalResult:
    per_class: list[ClassMetrics]
    map50: float
    map50_95: float
    matched_iou_hist: dict[str, int]
    overall_precision: float
    overall_recall: float
    overall_f1: float
    peak_micro_f1: float
    conf_at_peak_f1: float


def _peak_f1(records: list[tuple[float, int]]) -> tuple[float, float]:
    """records = [(score, is_tp)]，返回 (最佳 F1, 对应置信度阈值)。"""
    if not records:
        return 0.0, 0.0
    records = sorted(records, key=lambda r: -r[0])
    n_gt = len(records)
    best = (0.0, 0.0)
    tp_cum = 0
    fp_cum = 0
    for score, is_tp in records:
        tp_cum += is_tp
        fp_cum += 1 - is_tp
        precision = tp_cum / (tp_cum + fp_cum) if (tp_cum + fp_cum) else 0.0
        recall = tp_cum / n_gt if n_gt else 0.0
        f1 = 2 * precision * recall / (precision + recall) if (precision + recall) else 0.0
        if f1 > best[0]:
            best = (f1, score)
    return best


def evaluate(
    predictions_by_image: dict[str, list[Box]],
    ground_truths_by_image: dict[str, list[Box]],
    class_names: dict[int, str],
    iou_thr: float = 0.5,
    iou_thresholds: tuple[float, ...] = IOU_THRESHOLDS,
    map_pred_class=None,
) -> tuple[EvalResult, dict[str, ImageResult]]:
    """按类别算 P/R/mAP50/mAP50-95，并返回逐图匹配明细。

    map_pred_class 用来把某个权重的类别索引映射到真值表的索引；权重类别表与标注
    类别表不一致时必须传，否则同名类会被当成不同类而全判为漏检。
    """
    if map_pred_class is not None:
        predictions_by_image = {
            image_id: [
                Box(b.image_id, map_pred_class(b.class_id, class_names), b.x0, b.y0, b.x1, b.y1, b.score)
                for b in boxes
            ]
            for image_id, boxes in predictions_by_image.items()
        }
    image_ids = sorted(set(ground_truths_by_image) | set(predictions_by_image))
    per_image: dict[str, ImageResult] = {}
    for image_id in image_ids:
        preds = predictions_by_image.get(image_id, [])
        gts = ground_truths_by_image.get(image_id, [])
        res = match_image(preds, gts, iou_thr)
        res.image_id = image_id
        per_image[image_id] = res

    classes = sorted({b.class_id for boxes in ground_truths_by_image.values() for b in boxes})
    per_class: list[ClassMetrics] = []
    iou_hist: dict[str, int] = defaultdict(int)
    ap50_values: list[float] = []
    ap_values: list[float] = []
    micro_tp = 0
    micro_fp = 0
    micro_fn = 0
    micro_records: list[tuple[float, int]] = []

    for cls in classes:
        n_gt = sum(1 for boxes in ground_truths_by_image.values() for b in boxes if b.class_id == cls)
        preds: list[tuple[str, Box, bool]] = []
        for image_id in image_ids:
            matched = per_image[image_id].matched_pred_indices
            for pi, p in enumerate(predictions_by_image.get(image_id, [])):
                if p.class_id == cls:
                    preds.append((image_id, p, pi in matched))
        preds.sort(key=lambda item: (-item[1].score, item[0]))
        n_pred = len(preds)
        tp = sum(1 for _, _, hit in preds if hit)
        fp = n_pred - tp
        fn = n_gt - tp
        micro_tp += tp
        micro_fp += fp
        micro_fn += fn
        micro_records.extend((p.score, 1 if hit else 0) for _, p, hit in preds)

        # mAP50-95：每个 IoU 阈值独立匹配
        aps: list[float] = []
        for thr in iou_thresholds:
            thr_tp = 0
            seq: list[tuple[float, int]] = []
            for image_id in image_ids:
                r = match_image(
                    predictions_by_image.get(image_id, []),
                    ground_truths_by_image.get(image_id, []),
                    thr,
                )
                cls_preds = [
                    (pi, p)
                    for pi, p in enumerate(predictions_by_image.get(image_id, []))
                    if p.class_id == cls
                ]
                cls_preds.sort(key=lambda item: -item[1].score)
                for pi, p in cls_preds:
                    hit = 1 if pi in r.matched_pred_indices else 0
                    thr_tp += hit
                    seq.append((p.score, hit))
            if n_gt:
                ap, _ = average_precision([s[1] for s in seq], [1 - s[1] for s in seq], n_gt)
            else:
                ap = 0.0
            aps.append(ap)
            if abs(thr - 0.5) < 1e-9:
                ap50_values.append(ap)
            _ = thr_tp

        ap50 = aps[iou_thresholds.index(0.5)] if 0.5 in iou_thresholds else 0.0
        ap50_95 = sum(aps) / len(aps) if aps else 0.0
        ap_values.append(ap50_95)

        # 命中框的 IoU 分布与定位误差
        matched_ious = [value for pi, gi, value in per_image_iou_for_class(per_image, predictions_by_image, cls)]
        for value in matched_ious:
            bucket = f"{min(int(value * 10), 9) / 10:.1f}-{min(int(value * 10), 9) / 10 + 0.1:.1f}"
            iou_hist[bucket] += 1
        loc_errors = loc_error_for_class(per_image, predictions_by_image, cls)

        precision = tp / n_pred if n_pred else 0.0
        recall = tp / n_gt if n_gt else 0.0
        f1 = 2 * precision * recall / (precision + recall) if (precision + recall) else 0.0
        peak_f1, conf_at = _peak_f1([(p.score, 1 if hit else 0) for _, p, hit in preds])
        per_class.append(
            ClassMetrics(
                class_id=cls,
                class_name=class_names.get(cls, f"class_{cls}"),
                n_gt=n_gt,
                n_pred=n_pred,
                tp=tp,
                fp=fp,
                fn=fn,
                precision=precision,
                recall=recall,
                f1=f1,
                ap50=ap50,
                ap50_95=ap50_95,
                peak_f1=peak_f1,
                conf_at_best_f1=conf_at,
                mean_matched_iou=sum(matched_ious) / len(matched_ious) if matched_ious else 0.0,
                mean_loc_error_px=sum(loc_errors) / len(loc_errors) if loc_errors else 0.0,
            )
        )

    map50 = sum(ap50_values) / len(ap50_values) if ap50_values else 0.0
    map50_95 = sum(ap_values) / len(ap_values) if ap_values else 0.0
    micro_precision = micro_tp / (micro_tp + micro_fp) if (micro_tp + micro_fp) else 0.0
    micro_recall = micro_tp / (micro_tp + micro_fn) if (micro_tp + micro_fn) else 0.0
    micro_f1 = (
        2 * micro_precision * micro_recall / (micro_precision + micro_recall)
        if (micro_precision + micro_recall)
        else 0.0
    )
    peak_micro_f1, conf_at_peak = _peak_f1(micro_records)
    return (
        EvalResult(
            per_class=per_class,
            map50=map50,
            map50_95=map50_95,
            matched_iou_hist=dict(iou_hist),
            overall_precision=micro_precision,
            overall_recall=micro_recall,
            overall_f1=micro_f1,
            peak_micro_f1=peak_micro_f1,
            conf_at_peak_f1=conf_at_peak,
        ),
        per_image,
    )


def per_image_iou_for_class(
    per_image: dict[str, ImageResult],
    predictions_by_image: dict[str, list[Box]],
    cls: int,
):
    """产出该类命中框的 (pred_idx, gt_idx, iou)。"""
    for image_id, res in per_image.items():
        preds = predictions_by_image.get(image_id, [])
        for pi, gi, value in res.pairs:
            if preds[pi].class_id == cls:
                yield (pi, gi, value)


def loc_error_for_class(
    per_image: dict[str, ImageResult],
    predictions_by_image: dict[str, list[Box]],
    cls: int,
) -> list[float]:
    """命中框的中心点像素偏移（相对真值中心）。"""
    errors: list[float] = []
    for image_id, res in per_image.items():
        preds = predictions_by_image.get(image_id, [])
        for pi, gi, _ in res.pairs:
            p = preds[pi]
            if p.class_id != cls:
                continue
            g = res.gt[gi]
            pcx, pcy = (p.x0 + p.x1) / 2, (p.y0 + p.y1) / 2
            gcx, gcy = (g.x0 + g.x1) / 2, (g.y0 + g.y1) / 2
            errors.append(((pcx - gcx) ** 2 + (pcy - gcy) ** 2) ** 0.5)
    return errors


def iou_matrix_stats(
    predictions_by_image: dict[str, list[Box]],
    ground_truths_by_image: dict[str, list[Box]],
    class_a: int,
    class_b: int,
) -> dict[str, object]:
    """统计 A 类框与 B 类框跨类别的重叠程度（用于手牌/锦囊重叠诊断）。"""
    values: list[float] = []
    overlapping = 0
    total = 0
    for image_id in sorted(set(predictions_by_image) | set(ground_truths_by_image)):
        preds_a = [b for b in predictions_by_image.get(image_id, []) if b.class_id == class_a]
        gt_a = [b for b in ground_truths_by_image.get(image_id, []) if b.class_id == class_a]
        preds_b = [b for b in predictions_by_image.get(image_id, []) if b.class_id == class_b]
        gt_b = [b for b in ground_truths_by_image.get(image_id, []) if b.class_id == class_b]
        for pair_src, pair_dst in ((preds_a, preds_b), (preds_a, gt_b), (gt_a, preds_b), (gt_a, gt_b)):
            for a in pair_src:
                total += 1
                best = max((iou(a, b) for b in pair_dst), default=0.0)
                values.append(best)
                if best > 0.0:
                    overlapping += 1
    values.sort()
    if not values:
        return {"pairs": 0, "overlapping": 0, "ratio": 0.0, "quantiles": {}}
    quantiles = {
        "p50": values[len(values) // 2],
        "p90": values[int(len(values) * 0.9)],
        "p99": values[min(len(values) - 1, int(len(values) * 0.99))],
        "max": values[-1],
    }
    return {
        "pairs": total,
        "overlapping": overlapping,
        "ratio": overlapping / total if total else 0.0,
        "quantiles": quantiles,
        "buckets": _bucketize(values),
    }


def _bucketize(values: list[float]) -> dict[str, int]:
    buckets = {"0": 0, "0-0.1": 0, "0.1-0.3": 0, "0.3-0.5": 0, "0.5-0.7": 0, "0.7-0.9": 0, "0.9-1.0": 0}
    for value in values:
        if value <= 0.0:
            buckets["0"] += 1
        elif value < 0.1:
            buckets["0-0.1"] += 1
        elif value < 0.3:
            buckets["0.1-0.3"] += 1
        elif value < 0.5:
            buckets["0.3-0.5"] += 1
        elif value < 0.7:
            buckets["0.5-0.7"] += 1
        elif value < 0.9:
            buckets["0.7-0.9"] += 1
        else:
            buckets["0.9-1.0"] += 1
    return buckets
