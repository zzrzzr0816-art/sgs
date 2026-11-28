"""Read-only check of a generated annotation-assist report.

Re-reads the batch and the report files the assistant produced, then states in
Chinese whether the report still matches the images on disk: every image has a
row, the candidate JSON and the page agree with the summary, candidate counts add
up, and no candidate is presented as a training label. The batch itself is only
read.

Usage:
    python scripts/check_batch_assist_report.py
    python scripts/check_batch_assist_report.py --out D:\\sgs\\output\\assist_report
"""
from __future__ import annotations

import argparse
import json
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parent))
from check_annotation_batch import collect, image_files  # noqa: E402

DEFAULT_BATCH = Path(r'D:\sgs_label\codex_batches\20261017_multivideo_60frames')
DEFAULT_OUT = Path(r'D:\sgs\output\assist_report')


def load_json(path: Path):
    return json.loads(path.read_text(encoding='utf-8'))


def check(batch: Path, out_dir: Path):
    problems = []
    lines = []
    info = collect(batch)
    images = sorted(path.name for path in image_files(batch / 'images'))
    summary_path = out_dir / 'assist_report.json'
    candidates_path = out_dir / 'assist_candidates.json'
    html_path = out_dir / 'assist_report.html'
    for path in (summary_path, candidates_path, html_path):
        if not path.is_file():
            return ['缺少报告文件：%s' % path], lines
    summary = load_json(summary_path)
    candidates = load_json(candidates_path)
    page = html_path.read_text(encoding='utf-8')

    lines.append('报告批次：%s' % summary.get('batch'))
    lines.append('磁盘图片数：%d 张；报告记录 %d 张；本次分析 %d 张'
                 % (len(images), summary.get('image_total', -1), summary.get('analyzed_total', -1)))
    lines.append('未标注图片：%d 张；已保存标签：%d 个'
                 % (summary.get('unlabeled_images', -1), summary.get('label_total', -1)))

    if summary.get('image_total') != len(images):
        problems.append('报告图片总数 %s 与磁盘 %d 张不一致'
                        % (summary.get('image_total'), len(images)))
    if summary.get('candidate_status') != 'CANDIDATE':
        problems.append('候选状态不是 CANDIDATE：%s' % summary.get('candidate_status'))
    if summary.get('training_eligible') is not False:
        problems.append('报告把候选标成了可训练数据')
    if summary.get('automatic_recognition') is not False:
        problems.append('报告把几何候选标成了自动识别结果')
    if summary.get('remote_model_calls'):
        problems.append('报告记录到远端模型调用 %s 次' % summary.get('remote_model_calls'))
    if info['image_total'] != len(images):
        problems.append('批次统计与磁盘图片数不一致：%d / %d' % (info['image_total'], len(images)))

    for key in ('unlabeled_images', 'label_total'):
        if summary.get(key) != info[key]:
            problems.append('%s 与现场不一致：报告 %s，现场 %s' % (key, summary.get(key), info[key]))
    if summary.get('source_count') != info['source_count']:
        problems.append('来源录像数与现场不一致：报告 %s，现场 %s'
                        % (summary.get('source_count'), info['source_count']))

    rows = summary.get('images') or []
    analysed = [row for row in rows]
    names = sorted(str(row.get('file')) for row in analysed)
    expected = images[:summary.get('analyzed_total', len(images))]
    if names != sorted(expected):
        problems.append('报告逐张清单与批次图片不一致')
    if candidates.get('images') and len(candidates['images']) != len(rows):
        problems.append('候选 JSON 的图片数与汇总不一致')

    by_name = {str(row.get('file')): row for row in rows}
    candidate_by_name = {str(row.get('file')): row for row in (candidates.get('images') or [])}
    for name, row in by_name.items():
        other = candidate_by_name.get(name)
        if other is None:
            problems.append('候选 JSON 缺少 %s' % name)
            continue
        for key in ('portraits', 'hand_cards'):
            if len(row.get(key) or []) != len(other.get(key) or []):
                problems.append('%s 的 %s 数量在两份文件中不一致' % (name, key))
        if 'class="shot" data-file="%s"' % name not in page:
            problems.append('页面缺少 %s 的明细区块' % name)

    totals = summary.get('totals') or {}
    counted_portrait = sum(1 for row in rows if row.get('portraits'))
    counted_hand = sum(1 for row in rows if row.get('hand_cards'))
    counted_none = sum(1 for row in rows if not row.get('portraits') and not row.get('hand_cards'))
    if totals.get('with_portrait_candidates') != counted_portrait:
        problems.append('人物框候选计数不符：%s / %d'
                        % (totals.get('with_portrait_candidates'), counted_portrait))
    if totals.get('with_hand_candidates') != counted_hand:
        problems.append('手牌框候选计数不符：%s / %d'
                        % (totals.get('with_hand_candidates'), counted_hand))
    if totals.get('without_any_candidate') != counted_none:
        problems.append('无候选计数不符：%s / %d'
                        % (totals.get('without_any_candidate'), counted_none))
    if counted_portrait + counted_hand + counted_none < len(rows):
        problems.append('逐张候选分类没有覆盖全部图片')

    lines.append('人物框候选：%d 张；手牌框候选：%d 张；无任何候选：%d 张'
                 % (counted_portrait, counted_hand, counted_none))
    lines.append('可疑重叠手牌：%d 处；无法解码：%d 张'
                 % (totals.get('suspicious_overlaps', 0), totals.get('unreadable', 0)))
    lines.append('页面明细区块：%d 个；含“候选不是真值”声明：%s'
                 % (page.count('class="shot"'), '是' if '候选不是真值' in page else '否'))
    if '候选不是真值' not in page:
        problems.append('页面缺少“候选不是真值”声明')
    if page.count('class="shot"') != len(rows):
        problems.append('页面明细区块数 %d 与报告图片数 %d 不一致'
                        % (page.count('class="shot"'), len(rows)))
    if summary.get('unverified_items'):
        lines.append('报告标记的未验证项：%s' % '；'.join(summary['unverified_items']))
    return problems, lines


def main(argv=None):
    parser = argparse.ArgumentParser(description='只读校验标注助手报告与现场批次是否一致。')
    parser.add_argument('--batch', default=str(DEFAULT_BATCH))
    parser.add_argument('--out', default=str(DEFAULT_OUT))
    args = parser.parse_args(argv)
    batch, out_dir = Path(args.batch), Path(args.out)
    problems, lines = check(batch, out_dir)
    print('标注助手报告自检（只读）：%s' % batch)
    for line in lines:
        print('  ' + line)
    if problems:
        print('结论：发现 %d 个问题，需要修复。' % len(problems))
        for problem in problems:
            print('  - ' + problem)
        return 1
    print('结论：报告与现场一致，候选均标记为 CANDIDATE，未发现训练资格或远端调用。')
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
