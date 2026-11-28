"""对已有 YOLOv8n 权重做真实推理评测。

只读使用用户素材（`D:\\sgs_label\\train500`、`labels500`、`labels`、`labels_suit`），
不训练、不改标注、不调用远端服务，只在本地产出评测数据。

用法（必须用 ultralytics 所在解释器，即 D:\\三国杀出牌助手\\vision_model\\venv）:
    python scripts\\evaluate_vision_weights.py assets
    python scripts\\evaluate_vision_weights.py infer --weights best_v3 --resolutions 640
"""

from __future__ import annotations

import argparse
import json
import sys
import time
from pathlib import Path

SCRIPT_DIR = Path(__file__).resolve().parent
if str(SCRIPT_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPT_DIR))

from vision_eval import common  # noqa: E402

DEFAULT_IMAGE_DIR = Path(r"D:\sgs_label\train500")
DEFAULT_LABEL_DIRS = (
    Path(r"D:\sgs_label\labels500"),
    Path(r"D:\sgs_label\labels"),
    Path(r"D:\sgs_label\labels_suit"),
)
DEFAULT_VISION_MODEL = Path(r"D:\三国杀出牌助手\vision_model")
DEFAULT_CLASSES = Path(
    r"D:\sgs_label\codex_batches\20261017_multivideo_60frames\classes.txt"
)
DEFAULT_OUT = Path(r"D:\sgs\output\vision_eval")
DATASET_DIRS = ("dataset", "dataset_clean", "dataset_ft", "dataset_v2", "dataset_v3")


def parse_folder_labels(
    path: Path, classes: list[str], meta: dict[str, dict[str, object]]
) -> list[dict[str, object]]:
    """解析带 [/folder:<name>/] 分段的标注文件（真实 500 张的标注格式）。"""
    records: list[dict[str, object]] = []
    folder = ""
    index = 0
    for line in path.read_text(encoding="utf-8", errors="replace").splitlines():
        line = line.strip()
        if not line:
            continue
        if line.startswith("[/folder:") and line.endswith("/]"):
            folder = line[len("[/folder:") : -2]
            continue
        parts = line.split()
        if len(parts) < 5:
            continue
        try:
            numbers = [float(value) for value in parts[:5]]
        except ValueError:
            continue
        raw_id = int(numbers[0])
        records.append(
            {
                "index": index,
                "folder": folder,
                "raw_class_id": raw_id,
                "class_name": classes[raw_id] if 0 <= raw_id < len(classes) else f"class_{raw_id}",
                "x_center": numbers[1],
                "y_center": numbers[2],
                "width": numbers[3],
                "height": numbers[4],
            }
        )
        index += 1
    if folder and folder in meta:
        meta[folder]["labeled"] = True
        meta[folder]["box_count"] = len(records)
    return records


def parse_plain_yolo_labels(path: Path, classes: list[str]) -> list[dict[str, object]]:
    """解析不带 folder 段的标准 YOLO 标注（labels\\ 与 labels_suit\\ 的格式）。"""
    records: list[dict[str, object]] = []
    index = 0
    for line in path.read_text(encoding="utf-8", errors="replace").splitlines():
        line = line.strip()
        if not line:
            continue
        parts = line.split()
        if len(parts) < 5:
            continue
        try:
            numbers = [float(value) for value in parts[:5]]
        except ValueError:
            continue
        raw_id = int(numbers[0])
        records.append(
            {
                "index": index,
                "folder": "",
                "raw_class_id": raw_id,
                "class_name": classes[raw_id] if 0 <= raw_id < len(classes) else f"class_{raw_id}",
                "x_center": numbers[1],
                "y_center": numbers[2],
                "width": numbers[3],
                "height": numbers[4],
            }
        )
        index += 1
    return records


def build_pairs(
    image_dir: Path,
    label_dirs: tuple[Path, ...],
    classes: list[str],
    out_dir: Path,
) -> dict[str, object]:
    images = common.scan_image_dir(image_dir)
    image_by_stem = {image.stem: image for image in images}
    meta_path = image_dir / "meta.json"
    pool_meta = json.loads(meta_path.read_text(encoding="utf-8")) if meta_path.exists() else {}

    folders: dict[str, dict[str, object]] = {}
    for image in images:
        folder = image.stem.split("_")[0] if "_" in image.stem else image.stem
        folders.setdefault(folder, {"labeled": False, "box_count": 0, "images": 0})
        folders[folder]["images"] = int(folders[folder]["images"]) + 1

    labels: dict[str, object] = {}
    paired: dict[str, dict[str, object]] = {}
    duplicates: dict[str, str] = {}
    per_dir_summary: list[dict[str, object]] = []

    for label_dir in label_dirs:
        stem_to_file: dict[str, Path] = {}
        orphan_files: list[str] = []
        matched_images: list[str] = []
        missing_images: list[str] = []
        for file in sorted(label_dir.glob("*.txt")):
            stem = file.stem
            if stem in stem_to_file:
                duplicates.setdefault(stem, str(stem_to_file[stem]))
            stem_to_file[stem] = file
        total_boxes = 0
        for stem, file in sorted(stem_to_file.items()):
            records = parse_plain_yolo_labels(file, classes)
            total_boxes += len(records)
            labels[str(file)] = records
            image = image_by_stem.get(stem)
            if image is None:
                orphan_files.append(file.name)
                continue
            matched_images.append(image.name)
            paired.setdefault(
                image.name,
                {
                    "image": str(image),
                    "image_stem": stem,
                    "labeled_by": [],
                    "box_count": 0,
                },
            )
            entry = paired[image.name]
            entry["labeled_by"].append(str(file))  # type: ignore[union-attr]
            entry["box_count"] = int(entry["box_count"]) + len(records)
        unlabeled_images = [image.name for image in images if image.stem not in stem_to_file]
        missing_images = unlabeled_images
        per_dir_summary.append(
            {
                "dir": str(label_dir),
                "label_files": len(stem_to_file),
                "boxes": total_boxes,
                "matched_images": len(matched_images),
                "orphan_labels": orphan_files,
                "images_without_label": len(unlabeled_images),
                "duplicate_stems": len(duplicates),
            }
        )

    payload = {
        "image_dir": str(image_dir),
        "image_count": len(images),
        "pool_meta": pool_meta,
        "label_dirs": per_dir_summary,
        "folders": folders,
        "paired_count": len(paired),
        "paired": paired,
        "labels": labels,
        "duplicate_stems": duplicates,
        "unlabeled_image_count": len(images) - len(paired),
    }
    common.dump_json(out_dir / "eval_pairs.json", payload)
    return payload


def build_inventory(
    vision_model: Path, classes_path: Path, image_dir: Path, out_dir: Path
) -> dict[str, object]:
    classes = common.read_classes(classes_path)
    runs_dir = vision_model / "runs"
    runs: list[dict[str, object]] = []
    for run_dir in sorted(p for p in runs_dir.iterdir() if p.is_dir()):
        entry: dict[str, object] = {"run": run_dir.name, "path": str(run_dir)}
        args_path = run_dir / "args.yaml"
        if args_path.exists():
            entry["args"] = common.read_args_yaml(args_path)
        results_path = run_dir / "results.csv"
        if results_path.exists():
            entry["results"] = common.read_results_csv(results_path)
        weights_dir = run_dir / "weights"
        entry["weights"] = (
            sorted(p.name for p in weights_dir.iterdir() if p.is_file())
            if weights_dir.exists()
            else []
        )
        runs.append(entry)

    weights_root = vision_model / "weights"
    weight_files: list[dict[str, object]] = []
    for pt in sorted(weights_root.glob("*.pt")):
        item: dict[str, object] = {
            "name": pt.stem,
            "pt": str(pt),
            "size": pt.stat().st_size,
            "sha256": common.file_sha256(pt),
        }
        for suffix in (".onnx", ".yaml"):
            sibling = pt.with_suffix(suffix)
            item[f"sibling{suffix}"] = str(sibling) if sibling.exists() else None
        for run in runs:
            for name in run["weights"]:  # type: ignore[union-attr]
                if name != "best.pt":
                    continue
                candidate = runs_dir / str(run["run"]) / "weights" / name
                if candidate.exists() and candidate.stat().st_size == pt.stat().st_size:
                    item.setdefault("same_size_as", []).append(str(candidate))  # type: ignore[union-attr]
        weight_files.append(item)

    yamls: list[dict[str, object]] = []
    datasets: list[dict[str, object]] = []
    for name in DATASET_DIRS:
        root = vision_model / name
        data_yaml = next(iter(sorted(root.glob("*.yaml"))), None)
        entry: dict[str, object] = {"dataset": name, "path": str(root), "exists": root.exists()}
        if data_yaml is not None:
            entry["data_yaml"] = str(data_yaml)
            entry["yaml"] = common.count_yaml_classes(data_yaml)
            yamls.append({"path": str(data_yaml), **entry["yaml"]})  # type: ignore[arg-type]
        if root.exists():
            counts: dict[str, int] = {}
            for stage in common.STAGES:
                images = common.scan_image_dir(root / "images" / stage)
                labels = sorted((root / "labels" / stage).glob("*.txt"))
                counts[f"images_{stage}"] = len(images)
                counts[f"labels_{stage}"] = len(labels)
                missing = [image.stem for image in images if image.stem not in {p.stem for p in labels}]
                counts[f"images_without_label_{stage}"] = len(missing)
            entry["counts"] = counts
        datasets.append(entry)

    pool_images = common.scan_image_dir(image_dir)
    pool_hashes = {common.file_sha256(image): image.name for image in pool_images}
    overlap: list[dict[str, object]] = []
    for name in DATASET_DIRS:
        root = vision_model / name
        if not (root / "images").exists():
            continue
        splits = common.dataset_split_keys(root)
        for stage, hashes in splits.items():
            hits = [pool_hashes[digest] for digest in hashes if digest in pool_hashes]
            overlap.append(
                {
                    "dataset": name,
                    "stage": stage,
                    "images": len(hashes),
                    "pool_duplicates": len(hits),
                    "pool_duplicate_examples": sorted(hits)[:5],
                }
            )

    inventory = {
        "generated_by": "scripts/evaluate_vision_weights.py assets",
        "vision_model": str(vision_model),
        "classes_file": str(classes_path),
        "class_names": classes,
        "class_count": len(classes),
        "runs": runs,
        "weight_files": weight_files,
        "data_yamls": yamls,
        "datasets": datasets,
        "pool_image_count": len(pool_images),
        "pool_vs_datasets": overlap,
    }
    common.dump_json(out_dir / "asset_inventory.json", inventory)
    return inventory


def cmd_assets(args: argparse.Namespace) -> int:
    out_dir = Path(args.out)
    out_dir.mkdir(parents=True, exist_ok=True)
    classes = common.read_classes(Path(args.classes))
    if args.command == "assets":
        inventory = build_inventory(
            Path(args.vision_model), Path(args.classes), Path(args.image_dir), out_dir
        )
        common.log(
            f"runs={len(inventory['runs'])} weights={len(inventory['weight_files'])} "
            f"datasets={len(inventory['datasets'])} pool_images={inventory['pool_image_count']}"
        )
    pairs = build_pairs(
        Path(args.image_dir), tuple(Path(p) for p in args.label_dirs), classes, out_dir
    )
    common.log(
        f"pool_images={pairs['image_count']} paired={pairs['paired_count']} "
        f"unlabeled={pairs['unlabeled_image_count']}"
    )
    for summary in pairs["label_dirs"]:  # type: ignore[union-attr]
        common.log(
            f"  {summary['dir']}: files={summary['label_files']} boxes={summary['boxes']} "
            f"matched={summary['matched_images']} orphans={len(summary['orphan_labels'])}"
        )
    return 0


def cmd_infer(args: argparse.Namespace) -> int:
    from vision_eval.inference import run_inference  # 延迟导入，assets 命令不需要 torch

    return run_inference(args)


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="command", required=True)

    def shared(target: argparse.ArgumentParser) -> None:
        target.add_argument("--image-dir", default=str(DEFAULT_IMAGE_DIR))
        target.add_argument("--label-dirs", nargs="*", default=[str(p) for p in DEFAULT_LABEL_DIRS])
        target.add_argument("--vision-model", default=str(DEFAULT_VISION_MODEL))
        target.add_argument("--classes", default=str(DEFAULT_CLASSES))
        target.add_argument("--out", default=str(DEFAULT_OUT))

    assets = sub.add_parser("assets", help="清点权重/run/数据集并建立评测对")
    shared(assets)
    assets.set_defaults(func=cmd_assets)

    infer = sub.add_parser("infer", help="对配对图跑逐权重推理评测")
    shared(infer)
    infer.add_argument("--weights", nargs="*", default=None, help="权重名（不含 .pt），默认全部")
    infer.add_argument(
        "--label-primary-dir",
        default="labels500",
        help="唯一真值来源目录名；labels_suit 等补充标注只计数不入真值",
    )
    infer.add_argument("--resolutions", nargs="*", type=int, default=[640])
    infer.add_argument("--conf", type=float, default=0.001)
    infer.add_argument("--iou", type=float, default=0.7)
    infer.add_argument("--max-det", type=int, default=300)
    infer.add_argument("--device", default="0")
    infer.add_argument("--batch", type=int, default=16)
    infer.add_argument("--limit", type=int, default=0)
    infer.add_argument("--tag", default="main")
    infer.add_argument("--torchvision-bug-workaround", action="store_true", default=True)
    infer.set_defaults(func=cmd_infer)
    return parser


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    start = time.time()
    code = args.func(args)
    common.log(f"[{args.command}] exit={code} elapsed={time.time() - start:.1f}s")
    return code


if __name__ == "__main__":
    raise SystemExit(main())
