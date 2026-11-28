"""逐权重真实推理：跑 YOLO 权重、比对标注、算逐类指标、写逐图 JSONL。"""

from __future__ import annotations

import argparse
import json
import os
import time
from pathlib import Path

from vision_eval import common
from vision_eval.metrics import Box, evaluate, iou_matrix_stats

FOCUS_CLASSES = ("player_frame", "name_plate", "hp_pip", "hand_card")
COORD_TOLERANCE_NATIVE = 1.0
COORD_TOLERANCE_640 = 1.5


def load_pairs(out_dir: Path) -> dict[str, object]:
    path = out_dir / "eval_pairs.json"
    if not path.exists():
        raise SystemExit(f"缺少 {path}，先运行 assets 子命令")
    return json.loads(path.read_text(encoding="utf-8"))


def image_pixel_size(path: Path) -> tuple[int, int]:
    """只读图片头拿真实像素尺寸；PNG 直接读 IHDR，其余格式回退到 PIL。"""
    with path.open("rb") as handle:
        header = handle.read(33)
    if header[:8] == b"\x89PNG\r\n\x1a\n" and header[12:16] == b"IHDR":
        return int.from_bytes(header[16:20], "big"), int.from_bytes(header[20:24], "big")
    from PIL import Image  # 延迟导入，只有非 PNG 才需要

    with Image.open(path) as image:
        return int(image.width), int(image.height)


def pixel_boxes(
    records: list[dict[str, object]],
    class_names: list[str],
    width: int,
    height: int,
    tolerance: float,
) -> tuple[list[Box], dict[str, object]]:
    """把归一化标注换算成像素框，并统计坐标基准（原生像素 or 0-1000 归一化）。"""
    boxes: list[Box] = []
    max_abs = 0.0
    native_hits = 0
    exactly_integerish = 0
    for record in records:
        cx = float(record["x_center"])
        cy = float(record["y_center"])
        w = float(record["width"])
        h = float(record["height"])
        cx_px, cy_px, w_px, h_px = cx * width, cy * height, w * width, h * height
        native_hits += 1 if (abs(cx - cx_px) <= tolerance and abs(w - w_px) <= tolerance) else 0
        exactly_integerish += 1 if float(cx).is_integer() and float(w).is_integer() else 0
        max_abs = max(max_abs, abs(cx - cx_px), abs(cy - cy_px), abs(w - w_px), abs(h - h_px))
        x0 = cx_px - w_px / 2
        y0 = cy_px - h_px / 2
        class_id = class_names.index(str(record["class_name"])) if record["class_name"] in class_names else -1
        boxes.append(Box(str(record["folder"]), class_id, x0, y0, x0 + w_px, y0 + h_px, 1.0))
    total = len(records)
    return boxes, {
        "boxes": total,
        "native_pixel_consistent": native_hits,
        "native_pixel_ratio": native_hits / total if total else 0.0,
        "integer_valued": exactly_integerish,
        "integer_ratio": exactly_integerish / total if total else 0.0,
        "max_abs_component_delta": max_abs,
    }


def run_inference(args: argparse.Namespace) -> int:
    from ultralytics import YOLO  # 延迟导入，避免 assets 阶段依赖 torch

    os.environ.setdefault("YOLO_CONFIG_DIR", str(Path(os.environ.get("TEMP", ".")) / "sgs_yolo_cfg"))
    out_dir = Path(args.out)
    pairs = load_pairs(out_dir)
    class_names: list[str] = common.read_classes(Path(args.classes))
    pool_meta = pairs.get("pool_meta", {})
    tolerance = COORD_TOLERANCE_640 if max(args.resolutions) >= 640 else COORD_TOLERANCE_NATIVE

    weights_root = Path(args.vision_model) / "weights"
    weight_paths = (
        [weights_root / f"{name}.pt" for name in args.weights]
        if args.weights
        else sorted(weights_root.glob("*.pt"))
    )
    for path in weight_paths:
        if not path.exists():
            raise SystemExit(f"权重不存在: {path}")

    paired = pairs["paired"]  # type: ignore[index]
    image_names = sorted(paired)
    if args.limit:
        image_names = image_names[: args.limit]
    labels = pairs["labels"]  # type: ignore[index]

    # labels_suit\ 与 labels500\ 对同一张图给出的是不同子集（前者只有花色细标区域），
    # 两份都并入会同时产生重复框和漏标，故默认只取 labels500\ 作为评测真值。
    def _is_primary(label_file: str) -> bool:
        return Path(label_file).parent.name == args.label_primary_dir

    gt_boxes: dict[str, list[Box]] = {}
    coord_stats: dict[str, object] = {}
    sizes: dict[str, tuple[int, int]] = {}
    skipped_supplementary = 0
    for name in image_names:
        entry = paired[name]
        label_files = [f for f in entry["labeled_by"] if _is_primary(f)]
        skipped_supplementary += len(entry["labeled_by"]) - len(label_files)
        if not label_files:
            continue
        image_path = Path(entry["image"])
        width, height = sizes.setdefault(image_path.name, image_pixel_size(image_path))
        entry["image_path_name"] = image_path.name
        records: list[dict[str, object]] = []
        for label_file in label_files:
            records.extend(labels[label_file])
        boxes, stats = pixel_boxes(records, class_names, width, height, tolerance)
        gt_boxes[entry["image_stem"]] = boxes
        for key, value in stats.items():
            coord_stats[key] = coord_stats.get(key, 0) + value if isinstance(value, int) else value
        coord_stats["max_abs_component_delta"] = max(
            float(coord_stats.get("max_abs_component_delta", 0.0)),
            float(stats["max_abs_component_delta"]),
        )
    images = [Path(paired[name]["image"]) for name in image_names if paired[name]["image_stem"] in gt_boxes]
    image_names = [name for name in image_names if paired[name]["image_stem"] in gt_boxes]
    size_values = sorted({(w, h) for w, h in sizes.values()})

    results_dir = out_dir / ("predictions" if args.tag == "main" else f"predictions_{args.tag}")
    results_dir.mkdir(parents=True, exist_ok=True)
    summary: dict[str, object] = {
        "generated_by": "scripts/evaluate_vision_weights.py infer",
        "image_dir": pairs["image_dir"],
        "image_count": len(images),
        "conf": args.conf,
        "iou": args.iou,
        "max_det": args.max_det,
        "device": args.device,
        "focus_classes": list(FOCUS_CLASSES),
        "coordinate_basis": coord_stats,
        "image_sizes": [{"width": w, "height": h, "count": sum(1 for v in sizes.values() if v == (w, h))} for w, h in size_values],
        "ground_truth_source": f"{args.label_primary_dir} (唯一真值来源)",
        "skipped_supplementary_label_files": skipped_supplementary,
        "pool_meta": pool_meta,
        "weights": {},
    }

    for weight in weight_paths:
        model = YOLO(str(weight))
        names = model.names
        model_class_names = [names[i] for i in sorted(names)] if isinstance(names, dict) else list(names)
        for imgsz in args.resolutions:
            label = f"{weight.stem}@{imgsz}"
            common.log(f"[infer] {label} images={len(images)}")
            start = time.time()
            stream = model.predict(
                source=[str(p) for p in images],
                imgsz=imgsz,
                conf=args.conf,
                iou=args.iou,
                max_det=args.max_det,
                device=args.device,
                batch=args.batch,
                stream=True,
                verbose=False,
            )
            preds_by_image: dict[str, list[Box]] = {}
            raw_count = 0
            for result in stream:
                stem = Path(result.path).stem
                boxes: list[Box] = []
                values = result.boxes
                if values is not None and len(values):
                    xyxy = values.xyxy.tolist()
                    scores = values.conf.tolist()
                    classes = values.cls.tolist()
                    for (x0, y0, x1, y1), score, class_id in zip(xyxy, scores, classes):
                        boxes.append(Box(stem, int(class_id), x0, y0, x1, y1, float(score)))
                raw_count += len(boxes)
                preds_by_image[stem] = boxes
            elapsed = time.time() - start

            # 各权重的类别表并不一致（9/6/17/30 类，且同名类索引不同），
            # 只有按类名对齐才能和 30 类标注比对；无法对齐的模型类记为 -1 直接丢弃。
            index_by_name = {name: index for index, name in enumerate(class_names)}
            unmapped = sorted({n for n in model_class_names if n not in index_by_name})

            def map_pred_class(pred_id: int, _names: dict[int, str]) -> int:
                if pred_id < 0 or pred_id >= len(model_class_names):
                    return -1
                return index_by_name.get(model_class_names[pred_id], -1)

            eval_result, per_image = evaluate(
                preds_by_image,
                gt_boxes,
                {i: name for i, name in enumerate(class_names)},
                map_pred_class=map_pred_class,
            )

            jsonl_path = results_dir / f"pred_vs_gt_{label}.jsonl"
            with jsonl_path.open("w", encoding="utf-8") as handle:
                for name in image_names:
                    stem = paired[name]["image_stem"]
                    res = per_image[stem]
                    preds = preds_by_image.get(stem, [])
                    match_by_pred = {pi: (gi, value) for pi, gi, value in res.pairs}
                    gt_matched = {gi for _, gi, _ in res.pairs}
                    record = {
                        "image": name,
                        "image_path": paired[name]["image"],
                        "image_stem": stem,
                        "image_size": {
                            "width": sizes[paired[name]["image_path_name"]][0],
                            "height": sizes[paired[name]["image_path_name"]][1],
                        },
                        "weight": weight.name,
                        "imgsz": imgsz,
                        "conf": args.conf,
                        "predictions": [
                            {
                                "class_id": int(p.class_id),
                                "class_name": model_class_names[int(p.class_id)]
                                if int(p.class_id) < len(model_class_names)
                                else f"class_{int(p.class_id)}",
                                "score": round(float(p.score), 6),
                                "xyxy": [round(v, 2) for v in p.xyxy],
                                "matched": pi in res.matched_pred_indices,
                                "matched_gt_index": match_by_pred.get(pi, (None, None))[0],
                                "matched_iou": round(match_by_pred.get(pi, (None, 0.0))[1], 4),
                            }
                            for pi, p in enumerate(preds)
                        ],
                        "ground_truth": [
                            {
                                "class_id": int(g.class_id),
                                "class_name": model_class_names[int(g.class_id)]
                                if int(g.class_id) < len(model_class_names)
                                else f"class_{int(g.class_id)}",
                                "xyxy": [round(v, 2) for v in g.xyxy],
                                "matched": gi in gt_matched,
                            }
                            for gi, g in enumerate(res.gt)
                        ],
                        "counts": {
                            "predictions": len(preds),
                            "ground_truth": len(res.gt),
                            "true_positive": len(res.pairs),
                            "false_positive": len(preds) - len(res.pairs),
                            "false_negative": len(res.gt) - len(res.pairs),
                        },
                    }
                    handle.write(json.dumps(record, ensure_ascii=False) + "\n")

            summary["weights"][label] = {  # type: ignore[index]
                "weight": weight.name,
                "weight_path": str(weight),
                "run": None,
                "imgsz": imgsz,
                "elapsed_sec": round(elapsed, 1),
                "raw_prediction_count": raw_count,
                "model_class_count": len(model_class_names),
                "model_class_names": model_class_names,
                "model_classes_unmapped": unmapped,
                "prediction_class_mapping": "by_class_name -> labels500 index; unmapped dropped",
                "overall": {
                    "precision": eval_result.overall_precision,
                    "recall": eval_result.overall_recall,
                    "f1": eval_result.overall_f1,
                    "peak_micro_f1": eval_result.peak_micro_f1,
                    "conf_at_peak_f1": eval_result.conf_at_peak_f1,
                    "map50": eval_result.map50,
                    "map50_95": eval_result.map50_95,
                },
                "matched_iou_hist": eval_result.matched_iou_hist,
                "per_class": [
                    {
                        "class_id": item.class_id,
                        "class_name": item.class_name,
                        "n_gt": item.n_gt,
                        "n_pred": item.n_pred,
                        "tp": item.tp,
                        "fp": item.fp,
                        "fn": item.fn,
                        "precision": item.precision,
                        "recall": item.recall,
                        "f1": item.f1,
                        "ap50": item.ap50,
                        "ap50_95": item.ap50_95,
                        "peak_f1": item.peak_f1,
                        "conf_at_best_f1": item.conf_at_best_f1,
                        "mean_matched_iou": item.mean_matched_iou,
                        "mean_loc_error_px": item.mean_loc_error_px,
                    }
                    for item in eval_result.per_class
                ],
                "jsonl": str(jsonl_path),
            }
            common.log(
                f"  mAP50={eval_result.map50:.4f} mAP50-95={eval_result.map50_95:.4f} "
                f"P={eval_result.overall_precision:.4f} R={eval_result.overall_recall:.4f} "
                f"preds={raw_count} elapsed={elapsed:.1f}s"
            )
        del model

    # 跨分辨率与重叠诊断只对主分辨率组合做一次
    if "main" == args.tag:
        summary["overlap_diagnostics"] = overlap_diagnostics(
            out_dir / "predictions", summary, class_names
        )
    summary_path = out_dir / f"inference_summary_{args.tag}.json"
    common.dump_json(summary_path, summary)
    common.log(f"wrote {summary_path}")
    return 0


def overlap_diagnostics(
    predictions_dir: Path, summary: dict[str, object], class_names: list[str]
) -> dict[str, object]:
    """统计 hand_card 与其它类别的重叠程度，来源是逐图 JSONL 的预测框。"""
    if not predictions_dir.exists():
        return {}
    out: dict[str, object] = {}
    alias = {name: index for index, name in enumerate(class_names)}
    for jsonl in sorted(predictions_dir.glob("pred_vs_gt_*.jsonl")):
        entries: list[dict[str, object]] = []
        with jsonl.open("r", encoding="utf-8") as handle:
            for line in handle:
                if line.strip():
                    entries.append(json.loads(line))
        images_pred: dict[str, list[Box]] = {}
        images_gt: dict[str, list[Box]] = {}
        for entry in entries:
            image = str(entry["image"])
            images_pred[image] = [
                Box(
                    image,
                    int(p["class_id"]),
                    p["xyxy"][0],
                    p["xyxy"][1],
                    p["xyxy"][2],
                    p["xyxy"][3],
                    float(p["score"]),
                )
                for p in entry["predictions"]  # type: ignore[index]
            ]
            images_gt[image] = [
                Box(image, int(g["class_id"]), g["xyxy"][0], g["xyxy"][1], g["xyxy"][2], g["xyxy"][3], 1.0)
                for g in entry["ground_truth"]  # type: ignore[index]
            ]
        per_weight: dict[str, object] = {}
        hand = alias["hand_card"]
        for other in ("wuxie", "tiesuo", "sha", "shan", "tao"):
            if other not in alias:
                continue
            per_weight[other] = iou_matrix_stats(images_pred, images_gt, hand, alias[other])
        out[jsonl.stem.replace("pred_vs_gt_", "")] = per_weight
    return out


def main(argv: list[str] | None = None) -> int:  # pragma: no cover
    parser = argparse.ArgumentParser()
    parser.add_argument("--out", required=True)
    args = parser.parse_args(argv)
    _ = args
    raise SystemExit("请通过 scripts/evaluate_vision_weights.py infer 调用")
