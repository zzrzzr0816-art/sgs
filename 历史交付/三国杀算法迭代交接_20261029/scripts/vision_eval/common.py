"""评测用只读工具：资产清点、标注解析、图片哈希、像素级重复检测。"""

from __future__ import annotations

import csv
import hashlib
import json
import sys
from dataclasses import dataclass
from pathlib import Path

IMAGE_EXTENSIONS = (".png", ".jpg", ".jpeg", ".bmp", ".webp")
STAGES = ("train", "val")


@dataclass
class LabelAsset:
    path: Path
    image_count: int
    label_file_count: int
    empty_label_count: int
    box_count: int
    class_histogram: dict[int, int]
    paired_stems: set[str]


def read_classes(path: Path) -> list[str]:
    names = []
    for line in path.read_text(encoding="utf-8").splitlines():
        name = line.strip()
        if name:
            names.append(name)
    return names


def count_yolo_boxes(path: Path) -> tuple[int, int, dict[int, int]]:
    """返回 (行数, 非空行数, 类别直方图)。"""
    rows = 0
    boxes = 0
    hist: dict[int, int] = {}
    for line in path.read_text(encoding="utf-8", errors="replace").splitlines():
        line = line.strip()
        if not line:
            continue
        parts = line.split()
        if len(parts) < 5:
            continue
        try:
            class_id = int(float(parts[0]))
            [float(value) for value in parts[1:5]]
        except ValueError:
            continue
        # 只统计合法的 YOLO 标注行，格式错误行不计入行数，避免高估类别分布样本数。
        rows += 1
        boxes += 1
        hist[class_id] = hist.get(class_id, 0) + 1
    return rows, boxes, hist


def scan_label_dir(path: Path) -> LabelAsset:
    files = sorted(p for p in path.glob("*.txt") if p.is_file()) if path.exists() else []
    empty = 0
    boxes = 0
    hist: dict[int, int] = {}
    stems: set[str] = set()
    for file in files:
        rows, count, file_hist = count_yolo_boxes(file)
        if rows == 0:
            empty += 1
        boxes += count
        for key, value in file_hist.items():
            hist[key] = hist.get(key, 0) + value
        stems.add(file.stem)
    return LabelAsset(
        path=path,
        image_count=0,
        label_file_count=len(files),
        empty_label_count=empty,
        box_count=boxes,
        class_histogram=hist,
        paired_stems=stems,
    )


def scan_image_dir(path: Path) -> list[Path]:
    if not path.exists():
        return []
    return sorted(
        p
        for p in path.iterdir()
        if p.is_file() and p.suffix.lower() in IMAGE_EXTENSIONS
    )


def file_sha256(path: Path, chunk: int = 1 << 20) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        while True:
            block = handle.read(chunk)
            if not block:
                break
            digest.update(block)
    return digest.hexdigest()


def fast_image_key(path: Path) -> tuple[int, int, str]:
    """(size, mtime_ns, sha256)，用于「运行前后未改动」的只读校验。"""
    stat = path.stat()
    return (stat.st_size, stat.st_mtime_ns, file_sha256(path))


def dataset_split_keys(root: Path) -> dict[str, dict[str, list[str]]]:
    """按 train/val 列出某个 ultralytics 数据集里的图片哈希。"""
    result: dict[str, dict[str, list[str]]] = {}
    for stage in STAGES:
        image_dir = root / "images" / stage
        images = scan_image_dir(image_dir)
        hashes: dict[str, list[str]] = {}
        for image in images:
            digest = file_sha256(image)
            hashes.setdefault(digest, []).append(image.name)
        result[stage] = hashes
    return result


def read_results_csv(path: Path) -> dict[str, object]:
    """读取 ultralytics results.csv，返回轮数、峰值与末轮指标。"""
    with path.open("r", encoding="utf-8", newline="") as handle:
        rows = list(csv.DictReader(handle))
    metrics = {
        "rows": len(rows),
        "mAP50": "metrics/mAP50(B)",
        "mAP50-95": "metrics/mAP50-95(B)",
        "precision": "metrics/precision(B)",
        "recall": "metrics/recall(B)",
    }
    out: dict[str, object] = {"rows": len(rows)}
    if not rows:
        return out
    last = rows[-1]
    out["epochs_logged"] = int(float(last["epoch"]))
    for label, column in metrics.items():
        if column not in rows[0]:
            continue
        values = [float(r[column]) for r in rows if r.get(column) not in (None, "")]
        if not values:
            continue
        best = max(values)
        best_epoch = rows[values.index(best)]
        out[f"peak_{label}"] = best
        out[f"peak_{label}_epoch"] = int(float(best_epoch["epoch"]))
        out[f"last_{label}"] = values[-1]
    return out


def read_args_yaml(path: Path) -> dict[str, str]:
    """只解析需要的标量键，避免额外依赖。"""
    keys = {
        "model",
        "data",
        "epochs",
        "imgsz",
        "batch",
        "device",
        "name",
        "pretrained",
        "cls_remap",
        "patience",
        "seed",
    }
    out: dict[str, str] = {}
    for line in path.read_text(encoding="utf-8").splitlines():
        if ":" not in line or line.startswith(" "):
            continue
        key, _, value = line.partition(":")
        key = key.strip()
        if key in keys:
            out[key] = value.strip()
    return out


def count_yaml_classes(path: Path) -> dict[str, object]:
    """读取 data.yaml 的 names 段类别数与类别名。"""
    in_names = False
    names: list[str] = []
    for line in path.read_text(encoding="utf-8").splitlines():
        if line.startswith("names:"):
            in_names = True
            continue
        if in_names:
            if line and not line.startswith(" ") and not line.startswith("\t"):
                break
            stripped = line.strip()
            if not stripped or ":" not in stripped:
                continue
            _, _, value = stripped.partition(":")
            names.append(value.strip().strip("'\""))
    return {"class_count": len(names), "class_names": names}


def dump_json(path: Path, payload: object) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")


def log(message: str) -> None:
    print(message, flush=True)


def main(argv: list[str]) -> int:  # pragma: no cover - 仅作命令行冒烟入口
    if len(argv) < 2:
        print("usage: python -m vision_eval.common <image-dir>", file=sys.stderr)
        return 2
    for image in scan_image_dir(Path(argv[1]))[:5]:
        print(image)
    return 0


if __name__ == "__main__":  # pragma: no cover
    raise SystemExit(main(sys.argv))
