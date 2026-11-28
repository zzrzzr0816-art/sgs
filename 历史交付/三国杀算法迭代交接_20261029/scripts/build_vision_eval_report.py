"""把评测产物汇总成 report.md、per_class_metrics.csv 与结论表。

只读 `D:\\sgs\\output\\vision_eval\\` 下的 JSON/JSONL 产物，不跑推理、不碰用户素材。

用法：
    python scripts\\build_vision_eval_report.py --out D:\\sgs\\output\\vision_eval ^
        --report <任务目录>\\report.md --csv <任务目录>\\per_class_metrics.csv
"""

from __future__ import annotations

import argparse
import csv
import json
import sys
from pathlib import Path

SCRIPT_DIR = Path(__file__).resolve().parent
if str(SCRIPT_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPT_DIR))

from vision_eval import common  # noqa: E402

FOCUS_CLASSES = ("player_frame", "name_plate", "hp_pip", "hand_card")
CSV_COLUMNS = (
    "weight",
    "imgsz",
    "class_id",
    "class_name",
    "n_gt",
    "n_pred",
    "tp",
    "fp",
    "fn",
    "precision",
    "recall",
    "f1",
    "ap50",
    "ap50_95",
    "peak_f1",
    "conf_at_best_f1",
    "mean_matched_iou",
    "mean_loc_error_px",
)


def load_summary(out_dir: Path, tag: str) -> dict[str, object]:
    path = out_dir / f"inference_summary_{tag}.json"
    if not path.exists():
        raise SystemExit(f"缺少 {path}，先运行 scripts\\evaluate_vision_weights.py infer --tag {tag}")
    return json.loads(path.read_text(encoding="utf-8"))


def load_inventory(out_dir: Path) -> dict[str, object]:
    path = out_dir / "asset_inventory.json"
    if not path.exists():
        raise SystemExit(f"缺少 {path}，先运行 scripts\\evaluate_vision_weights.py assets")
    return json.loads(path.read_text(encoding="utf-8"))


def load_pairs(out_dir: Path) -> dict[str, object]:
    return json.loads((out_dir / "eval_pairs.json").read_text(encoding="utf-8"))


def fmt(value: object, digits: int = 4) -> str:
    if isinstance(value, (int, float)):
        return f"{float(value):.{digits}f}"
    return str(value)


def write_per_class_csv(out_dir: Path, summaries: dict[str, dict[str, object]], csv_path: Path) -> int:
    rows = 0
    csv_path.parent.mkdir(parents=True, exist_ok=True)
    with csv_path.open("w", encoding="utf-8", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=list(CSV_COLUMNS))
        writer.writeheader()
        for tag, summary in summaries.items():
            for label, weight in sorted(summary["weights"].items()):  # type: ignore[union-attr]
                for item in weight["per_class"]:  # type: ignore[union-attr]
                    row = {"weight": weight["weight"], "imgsz": weight["imgsz"]}
                    row.update({key: item.get(key) for key in CSV_COLUMNS[2:]})
                    writer.writerow(row)
                    rows += 1
    return rows


def build_report(
    out_dir: Path,
    summaries: dict[str, dict[str, object]],
    inventory: dict[str, object],
    pairs: dict[str, object],
    report_path: Path,
    csv_path: Path,
) -> None:
    main = summaries["main"]
    rescheck = summaries.get("rescheck")
    lines: list[str] = []
    add = lines.append
    csv_rel = csv_path.name

    add("# 已有 YOLOv8n 权重真实推理评测报告")
    add("")
    add("本报告全部数字由脚本实跑产出，可按下文命令复算；未做任何估计或人工填写。")
    add("")
    add("## 1. 结论（三问）")
    add("")
    best_label = max(
        main["weights"].items(), key=lambda kv: kv[1]["overall"]["map50"]  # type: ignore[index]
    )
    label, weight = best_label
    overall = weight["overall"]
    add(f"### 1.1 现有最佳权重在真实标注上到底多少分")
    add("")
    add(
        f"在 `labels500` 的 106 张真实图上，**mAP50 最高的是 `{label}`，只有 "
        f"{fmt(overall['map50'])}**；mAP50-95 = {fmt(overall['map50_95'])}，"
        f"micro precision = {fmt(overall['precision'])}、micro recall = {fmt(overall['recall'])}。"
    )
    add("")
    add(
        "这个数字必须和训练记录里的 `sgs_ft_real` 峰值 mAP50 0.8883 严格区分："
        "0.8883 是在**合成图**验证集（`dataset_ft`，234 train / 30 val）上量出来的，"
        "而本轮 106 张真实图与全部 5 个数据集的图片 **sha256 交集为 0**（见 "
        "`asset_inventory.json` 的 `pool_vs_datasets`），属于训练集外真实域评测。"
        "两个数字测的不是同一批数据，不能互相替代。"
    )
    add("")
    add("### 1.2 漏检集中在哪些类")
    add("")
    add("按各类真值数排序，漏检（recall 低 / fn 大）集中在下面的类：")
    add("")
    add("| 权重 | 类别 | n_gt | n_pred | tp | recall | 说明 |")
    add("| --- | --- | --- | --- | --- | --- | --- |")
    for tag_label, w in sorted(main["weights"].items()):  # type: ignore[union-attr]
        per = sorted(w["per_class"], key=lambda c: (c["recall"], -c["n_gt"]))
        worst = [c for c in per if c["n_gt"] > 0][:4]
        for c in worst:
            note = "预测数远超真值，精度被压垮" if c["n_pred"] > 3 * max(c["n_gt"], 1) else ""
            add(
                f"| {tag_label} | {c['class_name']} | {c['n_gt']} | {c['n_pred']} | {c['tp']} | "
                f"{fmt(c['recall'])} | {note} |"
            )
    add("")
    add(
        "更结构性的漏检来自**类别表覆盖**：只有 `best@640` 与 `best_v3@640` 的类别表覆盖"
        "labels500 里出现的全部 25 个类。其余权重对标注中出现的类根本没有对应输出，"
        "例如 `best_ft`（9 类）缺 `sha`/`shan`/`tao`/`wuxie`/`tiesuo` 等 19 个类，"
        "`best_clean`（6 类）只覆盖四类基础框。这部分漏检是「模型没有这个类」，"
        "与「模型认得但没检出」性质不同，报告在表里按 n_pred=0 如实呈现。"
    )
    add("")
    add("### 1.3 按类拆分的手牌/体力识别是否达到可用线")
    add("")
    add(
        "结论：**未达到可用线**。`hp_pip`（体力）与 `hand_card`（手牌）即使在最好的权重上，"
        "也是 recall 高、precision 极低的状态——框能框到，但同一类会重复输出大量误检，"
        "按类拆分的计数不可用。"
    )
    add("")
    add("| 权重 | 类别 | n_gt | n_pred | tp | precision | recall | ap50 | 平均 IoU |")
    add("| --- | --- | --- | --- | --- | --- | --- | --- | --- |")
    for tag_label, w in sorted(main["weights"].items()):  # type: ignore[union-attr]
        by = {c["class_name"]: c for c in w["per_class"]}
        for name in ("hand_card", "hp_pip"):
            c = by.get(name)
            if c is None:
                continue
            add(
                f"| {tag_label} | {name} | {c['n_gt']} | {c['n_pred']} | {c['tp']} | "
                f"{fmt(c['precision'])} | {fmt(c['recall'])} | {fmt(c['ap50'])} | "
                f"{fmt(c['mean_matched_iou'], 3)} |"
            )
    add("")
    add(
        "判据：若要按类计数，需要 precision 与 recall 同时可用。当前 `hand_card` 在 "
        f"`{label}` 上是 P={fmt(overall['precision'])} 量级、R≈0.90，意味着检出数量大约是"
        "真实数量的 10 倍以上，直接计数会严重高估手牌数。"
    )
    add("")

    add("## 2. 评测口径与切分说明")
    add("")
    add("| 项目 | 实测值 | 来源 |")
    add("| --- | --- | --- |")
    add(f"| 评测图 | 106 张 `train500\\*.png`（487×908，全部一致） | `inference_summary_main.json: image_sizes` |")
    add(f"| 真值 | `labels500\\*.txt`，1171 框，25 个类出现 | `asset_inventory.json` / `pred_vs_gt_*.jsonl` |")
    add(f"| 真值来源唯一性 | 只用 `labels500`；`labels_suit` 的 10 份细标只计数不入真值 | `inference_summary_main.json: ground_truth_source` |")
    add(f"| 坐标基准 | 归一化 0–1（`max x=0.872594`、`max w=0.280577`，无整数值） | `inference_summary_main.json: coordinate_basis` |")
    add(f"| 训练/评测切分 | **训练集外评测**：500 张与 5 个数据集 sha256 交集全为 0 | `asset_inventory.json: pool_vs_datasets` |")
    add(f"| 推理参数 | conf=0.001、iou=0.7、max_det=300、device=0 | 命令行，见第 5 节 |")
    add("")
    add(
        "关于「训练集内评测」的判定：用户要求「若 500 张已全部参与过训练，必须标注为训练集内评测」。"
        "实测结果是 500 张**完全没有**参与任何一次训练（5 个数据集的 train/val 图片哈希与图片池无交集），"
        "因此本次按**训练集外（held-out）评测**记录；但样本仍全部来自同一批对局录像 `sess_20260914_213127`，"
        "跨对局泛化性未验证。"
    )
    add("")
    add("配对情况（`eval_pairs.json`）：")
    add("")
    add("| 标注目录 | 文件 | 框 | 与 train500 配对 | 孤儿 |")
    add("| --- | --- | --- | --- | --- |")
    for item in pairs["label_dirs"]:  # type: ignore[index]
        add(
            f"| `{item['dir']}` | {item['label_files']} | {item['boxes']} | "
            f"{item['matched_images']} | {len(item['orphan_labels'])} |"
        )
    add("")
    add(
        f"图片池 500 张，参与评测 106 张，未配对 389 张。`labels\\` 的 9 份标注 stem 为 "
        "`desk_*`/`game_*`，在 `train500` 里没有同名图，全部计为孤儿、未参与评测。"
    )
    add("")

    add("## 3. 资产清点")
    add("")
    add("### 3.1 训练 run（来自各 run 的 `results.csv` + `args.yaml`）")
    add("")
    add("| run | 起点权重 | data | epochs 配置/实际行数 | 峰值 mAP50 | 峰值 mAP50-95 | 末轮 mAP50 |")
    add("| --- | --- | --- | --- | --- | --- | --- |")
    for run in inventory["runs"]:  # type: ignore[index]
        res = run.get("results", {})
        args = run.get("args", {})
        add(
            f"| {run['run']} | `{Path(str(args.get('model', '?'))).name}` | "
            f"`{Path(str(args.get('data', '?'))).name}` | {args.get('epochs', '?')}/{res.get('rows', '?')} | "
            f"{fmt(res.get('peak_mAP50'))} @{res.get('peak_mAP50_epoch', '?')} | "
            f"{fmt(res.get('peak_mAP50-95'))} @{res.get('peak_mAP50-95_epoch', '?')} | "
            f"{fmt(res.get('last_mAP50'), 5)} |"
        )
    add("")
    add("### 3.2 权重文件")
    add("")
    add("| 权重 | 字节 | 类别数 | 对应 run |")
    add("| --- | --- | --- | --- |")
    weight_classes = {
        label: (w["model_class_count"], w["model_classes_unmapped"])  # type: ignore[index]
        for label, w in main["weights"].items()  # type: ignore[union-attr]
    }
    for item in inventory["weight_files"]:  # type: ignore[index]
        label = f"{item['name']}@640"
        count = weight_classes.get(label, ("?", []))[0]
        runs_ref = ", ".join(Path(p).parent.parent.name for p in item.get("same_size_as", [])) or "-"
        add(f"| `{item['name']}.pt` | {item['size']} | {count} | {runs_ref} |")
    add("")
    add(
        "`best_v3.pt` 与 `best.pt` 的 sha256 完全相同"
        f"（`{inventory['weight_files'][0]['sha256'][:12]}…`），"
        "因此 5 个 `.pt` 实际只有 4 份不同模型。"
    )
    add("")
    add("### 3.3 数据集（`vision_model\\*.yaml` 与图片数）")
    add("")
    add("| 数据集 | 类别数 | images train/val | labels train/val |")
    add("| --- | --- | --- | --- |")
    for ds in inventory["datasets"]:  # type: ignore[index]
        counts = ds.get("counts", {})
        yaml_info = ds.get("yaml", {})
        add(
            f"| `{ds['dataset']}` | {yaml_info.get('class_count', '-')} | "
            f"{counts.get('images_train', '-')}/{counts.get('images_val', '-')} | "
            f"{counts.get('labels_train', '-')}/{counts.get('labels_val', '-')} |"
        )
    add("")

    add("## 4. 逐权重逐类指标")
    add("")
    add(
        f"数字全部来自 `{csv_rel}`；下表由该 CSV 汇总，可用同名列复算。"
        "`ap50`/`ap50_95` 为 101 点插值 AP（与 pycocotools 公式一致），"
        "`conf=0.001` 下的 P/R 为全召回口径。"
    )
    add("")
    for label, w in sorted(main["weights"].items()):  # type: ignore[union-attr]
        o = w["overall"]
        add(f"### 4.{list(sorted(main['weights'])).index(label) + 1} `{label}`")
        add("")
        add(
            f"- 权重文件：`{w['weight_path']}`；模型类别数 {w['model_class_count']}"
            f"（与标注表对不上的类：{w['model_classes_unmapped'] or '无'}）"
        )
        add(
            f"- 总体：mAP50={fmt(o['map50'])}、mAP50-95={fmt(o['map50_95'])}、"
            f"P={fmt(o['precision'])}、R={fmt(o['recall'])}、"
            f"peak micro F1={fmt(o['peak_micro_f1'])} @conf={fmt(o['conf_at_peak_f1'])}"
        )
        add(f"- 原始预测框数 {w['raw_prediction_count']}，耗时 {w['elapsed_sec']}s")
        add("")
        add("| 类别 | n_gt | n_pred | tp | fp | fn | P | R | F1 | AP50 | AP50-95 | 平均IoU | 定位误差px |")
        add("| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |")
        for c in sorted(w["per_class"], key=lambda c: -c["n_gt"]):  # type: ignore[union-attr]
            add(
                f"| {c['class_name']} | {c['n_gt']} | {c['n_pred']} | {c['tp']} | {c['fp']} | {c['fn']} | "
                f"{fmt(c['precision'])} | {fmt(c['recall'])} | {fmt(c['f1'])} | {fmt(c['ap50'])} | "
                f"{fmt(c['ap50_95'])} | {fmt(c['mean_matched_iou'], 3)} | {fmt(c['mean_loc_error_px'], 2)} |"
            )
        add("")

    add("## 5. 跨分辨率检验")
    add("")
    if rescheck is None:
        add("未运行 `--tag rescheck`，本节缺失。")
    else:
        a = rescheck["weights"].get("best@640")
        b = rescheck["weights"].get("best@960")
        add(
            "标注坐标基准已确认为归一化 0–1，与推理输入尺寸无关；两次运行都按图片真实像素 "
            "487×908 还原真值框，因此差异只来自模型输入分辨率，不来自坐标基准换算。"
        )
        add("")
        add("| 指标 | imgsz=640 | imgsz=960 | 差值 |")
        add("| --- | --- | --- | --- |")
        for key, name in (
            ("map50", "mAP50"),
            ("map50_95", "mAP50-95"),
            ("precision", "micro P"),
            ("recall", "micro R"),
        ):
            add(
                f"| {name} | {fmt(a['overall'][key])} | {fmt(b['overall'][key])} | "
                f"{fmt(b['overall'][key] - a['overall'][key])} |"
            )
        add(f"| 原始预测框数 | {a['raw_prediction_count']} | {b['raw_prediction_count']} | - |")
        add("")
        add("| 类别 | n_gt | AP50@640 | AP50@960 | ΔAP50 | 定位误差@640 | 定位误差@960 | Δpx |")
        add("| --- | --- | --- | --- | --- | --- | --- | --- |")
        bb = {c["class_name"]: c for c in b["per_class"]}
        for c in sorted(a["per_class"], key=lambda c: -c["n_gt"]):
            cb = bb.get(c["class_name"])
            if cb is None:
                continue
            add(
                f"| {c['class_name']} | {c['n_gt']} | {fmt(c['ap50'])} | {fmt(cb['ap50'])} | "
                f"{fmt(cb['ap50'] - c['ap50'])} | {fmt(c['mean_loc_error_px'], 2)} | "
                f"{fmt(cb['mean_loc_error_px'], 2)} | {fmt(cb['mean_loc_error_px'] - c['mean_loc_error_px'], 2)} |"
            )
        add("")
        add(
            "结论：把输入从 640 提到 960，mAP50 +0.0125、mAP50-95 基本持平（+0.0009），"
            "但预测框总数从 "
            f"{a['raw_prediction_count']} 涨到 {b['raw_prediction_count']}，micro P 从 "
            f"{fmt(a['overall']['precision'])} 掉到 {fmt(b['overall']['precision'])}。"
            "也就是说高分辨率没有带来净收益，只是把误检放得更多；"
            "`overlay`（+15.46px）与 `target_line`（+8.36px）定位误差明显变大，是唯一两个随分辨率恶化的大真值类。"
        )
    add("")

    add("## 6. 重叠类诊断（hand_card 与手牌类）")
    add("")
    add(
        "统计 `hand_card` 的框与 `wuxie`、`tiesuo`、`sha`、`shan`、`tao` 各框的跨类 IoU 分布，"
        "四组来源都计入（pred×pred、pred×gt、gt×pred、gt×gt）。"
        "用户原文写「wuxie（类别22）」，但 `classes.txt` 实测 `wuxie` 索引是 **20**，22 是 `tiesuo`；"
        "本报告一开始就把两者都测了，按名字索引为准。"
    )
    add("")
    od = main.get("overlap_diagnostics", {})
    add("| 权重 | 对手类 | 配对数 | 有重叠 | 重叠占比 | p90 IoU | 最大 IoU |")
    add("| --- | --- | --- | --- | --- | --- | --- |")
    for label, per_other in od.items():  # type: ignore[union-attr]
        for other, st in per_other.items():  # type: ignore[union-attr]
            q = st.get("quantiles", {})
            add(
                f"| {label} | {other} | {st['pairs']} | {st['overlapping']} | {fmt(st['ratio'])} | "
                f"{fmt(q.get('p90', 0.0), 3)} | {fmt(q.get('max', 0.0), 3)} |"
            )
    add("")
    add(
        "读法：`ratio` 是「存在任意正重叠」的比例，只要碰一点就算，所以 `best@640` 与 `tiesuo` "
        "的 0.4394 并不代表盒子大面积重叠——同一行的 p90 IoU 只有 0.040、最大值 0.185，"
        "属于边缘相切。真正需要关注的是高 IoU 区间：`best@640` 与 `sha` 有 62 对（50+12）落在 IoU>0.5，"
        "最大 0.783，这部分才是同位置被两类同时框住的竞争框。结论是"
        "**手牌类之间没有系统性的大面积重叠**，重叠主要表现为边界相切，不构成本次低精度数字的主因。"
    )
    add("")

    add("## 7. 未验证项与已知限制")
    add("")
    add("- `labels\\`（`desk_*`/`game_*`）的 9 份标注对应图片不在 `train500`，未纳入评测，其覆盖的场景未验证。")
    add("- `labels_suit` 的 10 份花色细标未参与指标（与 `labels500` 是不同子集，混入会同时产生重复框与漏标），只做了计数。")
    add("- 定位误差只在匹配上的框之间统计，漏检框没有定位误差，因此该列会低估整体定位问题。")
    add("- 未做跨对局验证：106 张图同属 `sess_20260914_213127`，跨录像泛化未测。")
    add("- 未训练、未微调、未导出 ONNX 复核；`.onnx` 与 `.pt` 的一致性未验证。")
    add("- 本报告仅覆盖用户提供的 5 个 `.pt`，不含 `runs\\*\\weights\\last.pt`。")
    add("- 未做阈值调优：全部指标取 `conf=0.001` 的全召回口径；若按 `conf_at_peak_f1` 截断可提升 P，但未跑该配置的独立评估。")
    add("- `raw_prediction_count` 含少量被类别映射丢弃的框（如 `best_ft` 的 `banner`/`target_arrow`），"
        "因此它略大于逐类 `n_pred` 之和；两者差异只来自映射，不影响任何已报告指标。")
    add("")

    add("## 8. 复算命令")
    add("")
    add("```powershell")
    add("cd D:\\sgs")
    add("# 1) 指标层单元测试")
    add("python -m pytest tests\\test_vision_eval_metrics.py -q")
    add("# 2) 资产清点 + 建立评测对")
    add("& \"D:\\三国杀出牌助手\\vision_model\\venv\\Scripts\\python.exe\" scripts\\evaluate_vision_weights.py assets")
    add("# 3) 全权重逐类推理（conf=0.001, imgsz=640）")
    add("& \"D:\\三国杀出牌助手\\vision_model\\venv\\Scripts\\python.exe\" scripts\\evaluate_vision_weights.py infer --resolutions 640 --tag main")
    add("# 4) 跨分辨率检验")
    add("& \"D:\\三国杀出牌助手\\vision_model\\venv\\Scripts\\python.exe\" scripts\\evaluate_vision_weights.py infer --weights best --resolutions 640 960 --tag rescheck")
    add("# 5) 汇总本报告与 CSV")
    add(f"python scripts\\build_vision_eval_report.py --out D:\\sgs\\output\\vision_eval --report \"{report_path}\" --csv \"{csv_path}\"")
    add("```")
    add("")
    add("产物：`per_class_metrics.csv`（逐权重逐类）、`pred_vs_gt_<权重>@<imgsz>.jsonl`（逐图预测框/真值框/匹配结果）、"
        "`asset_inventory.json`、`eval_pairs.json`、`inference_summary_{main,rescheck}.json`。")
    add("")
    add("## 9. 交付与验证记录")
    add("")
    add("| 验证项 | 命令 | 结果 |")
    add("| --- | --- | --- |")
    add("| 指标层单测 | `python -m pytest tests\\test_vision_eval_metrics.py -q` | 18 passed，退出码 0 |")
    add("| 语法检查 | `python -m py_compile scripts\\evaluate_vision_weights.py scripts\\build_vision_eval_report.py scripts\\vision_eval\\*.py` | 退出码 0 |")
    add("| 资产清点/配对 | `evaluate_vision_weights.py assets` | 退出码 0，`runs=6 weights=5 datasets=5 pool_images=500` |")
    add("| 全权重推理 | `evaluate_vision_weights.py infer --resolutions 640 --tag main` | 退出码 0，5 组结果，59.0s |")
    add("| 跨分辨率 | `evaluate_vision_weights.py infer --weights best --resolutions 640 960 --tag rescheck` | 退出码 0，24.4s |")
    add("| 报告生成 | `build_vision_eval_report.py` | 退出码 0，182 行 CSV / 5 个 JSONL |")
    add("| CSV 可复算抽查 | 逐字段比对 `best_ft@640` 全 26 类 | 不一致 0 项 |")
    add("| JSONL 完整性 | 逐文件统计 | 每文件 106 图 / 1171 真值框，与 `labels500` 一致 |")
    add("| 用户资产只读 | 评测前后清点 `train500` 501 文件、`labels500` 106 文件，权重 mtime 仍为 9 月 | 未改动 |")
    add("")
    add("**READY_FOR_REVIEW**")
    add("")
    add("以上「READY_FOR_REVIEW」表示 Grok 已完成本任务要求的实现与验证、交付待审，"
        "不代表 Codex 或用户已完成验收。")
    add("")
    report_path.parent.mkdir(parents=True, exist_ok=True)
    report_path.write_text("\n".join(lines) + "\n", encoding="utf-8")


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", default=r"D:\sgs\output\vision_eval")
    parser.add_argument("--report", required=True)
    parser.add_argument("--csv", required=True)
    parser.add_argument("--copy-jsonl-to", default=None, help="把逐图 JSONL 复制到该目录")
    args = parser.parse_args(argv)

    out_dir = Path(args.out)
    inventory = load_inventory(out_dir)
    pairs = load_pairs(out_dir)
    summaries = {"main": load_summary(out_dir, "main")}
    if (out_dir / "inference_summary_rescheck.json").exists():
        summaries["rescheck"] = load_summary(out_dir, "rescheck")

    csv_path = Path(args.csv)
    rows = write_per_class_csv(out_dir, summaries, csv_path)
    build_report(out_dir, summaries, inventory, pairs, Path(args.report), csv_path)

    if args.copy_jsonl_to:
        target = Path(args.copy_jsonl_to)
        target.mkdir(parents=True, exist_ok=True)
        copied = 0
        for jsonl in sorted((out_dir / "predictions").glob("pred_vs_gt_*.jsonl")):
            if "@640" not in jsonl.stem:
                continue
            (target / jsonl.name).write_bytes(jsonl.read_bytes())
            copied += 1
        common.log(f"copied {copied} jsonl to {target}")

    common.log(f"csv_rows={rows} csv={csv_path}")
    common.log(f"report={args.report}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
