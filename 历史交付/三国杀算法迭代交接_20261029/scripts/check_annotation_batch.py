"""Read-only inventory check for one annotation batch. No file is written.

Counts the batch images, the source recordings they came from and the
annotations already saved for them, then prints a Chinese summary.

The batch reuses the labelling server's shared directory for saved
annotations (``20261017_V01_6frames/labels``) instead of keeping its own
``labels/`` folder, so that location is resolved from the manifest or from the
sibling batch before falling back to ``<batch>/labels``.

Usage:
    python scripts/check_annotation_batch.py
    python scripts/check_annotation_batch.py --batch D:\\sgs_label\\codex_batches\\20261017_multivideo_60frames
    python scripts/check_annotation_batch.py --json
"""
from __future__ import annotations

import argparse
import json
from datetime import datetime
from pathlib import Path
import re
import sys

DEFAULT_BATCH = Path(r'D:\sgs_label\codex_batches\20261017_multivideo_60frames')
IMAGE_SUFFIXES = {'.png', '.jpg', '.jpeg', '.bmp', '.webp'}
VIDEO_SUFFIXES = {'.mp4', '.mkv', '.avi', '.mov', '.flv', '.ts', '.webm'}
LABEL_SIBLINGS = ('labels500', 'labels', 'labelme_out')


def image_files(images_dir):
    """Sorted batch images; a missing directory yields an empty list."""
    if not images_dir.is_dir():
        return []
    return sorted(p for p in images_dir.iterdir()
                  if p.is_file() and p.suffix.lower() in IMAGE_SUFFIXES)


def label_files(label_dir):
    """Saved annotation ``.txt`` files in the resolved label directory."""
    if not label_dir or not label_dir.is_dir():
        return []
    return sorted(p for p in label_dir.iterdir()
                  if p.is_file() and p.suffix.lower() == '.txt')


def zip_text(value):
    return value.read_text(encoding='utf-8', errors='replace')


def zip_entries(batch):
    """``manifest.json`` image rows, or None when the manifest is absent/broken."""
    manifest = batch / 'manifest.json'
    if not manifest.is_file():
        return None
    try:
        payload = json.loads(zip_text(manifest))
    except (OSError, ValueError):
        return None
    rows = payload.get('images') if isinstance(payload, dict) else None
    return rows if isinstance(rows, list) else None


def video_key(row, index):
    """Recording identity per manifest row: video_id, else source path, else file stem."""
    video_id = str(row.get('video_id') or '').strip()
    if video_id:
        return video_id
    source = str(row.get('source_video') or '').strip()
    if source:
        return Path(source).stem
    name = str(row.get('file') or '').strip()
    return '第%d行无文件名' % index if not name else name


def video_ids_from_prefix(name):
    """``07_V03_0120.0s.png`` yields V03; names without the prefix yield V01."""
    name = str(name)
    match = re.match(r'^\d+_(V\d+)_', name)
    if match:
        return [match.group(1)]
    match = re.match(r'^(V\d+)_', name)
    return [match.group(1)] if match else ['V01']


def resolved_sources(entries, images):
    if entries is None:
        return sorted({key for name in images for key in video_ids_from_prefix(name)})
    keyed = {}
    for index, row in enumerate(entries, 1):
        if not isinstance(row, dict):
            continue
        name = str(row.get('file') or '').strip()
        if name:
            keyed[name] = video_key(row, index)
    names = [p.name for p in images]
    counts = {}
    for name in names:
        key = keyed.get(name)
        if key is None:
            for key in video_ids_from_prefix(name):
                counts[key] = counts.get(key, 0) + 1
            continue
        counts[key] = counts.get(key, 0) + 1
    return sorted(counts)


def source_counts(entries, images):
    """Image count per recording, aligned with :func:`resolved_sources`."""
    names = [p.name for p in images]
    if entries is None:
        counts = {}
        for name in names:
            for key in video_ids_from_prefix(name):
                counts[key] = counts.get(key, 0) + 1
        return counts
    keyed = {}
    for index, row in enumerate(entries, 1):
        if not isinstance(row, dict):
            continue
        name = str(row.get('file') or '').strip()
        if name:
            keyed[name] = video_key(row, index)
    counts = {}
    for name in names:
        key = keyed.get(name)
        if key is None:
            for key in video_ids_from_prefix(name):
                counts[key] = counts.get(key, 0) + 1
            continue
        counts[key] = counts.get(key, 0) + 1
    return counts


def declared_label_dirs(batch, entries):
    """Label directory recorded in the manifest, if any row or header carries one."""
    if entries is not None:
        for row in entries:
            if isinstance(row, dict) and row.get('labeled_dir'):
                return Path(str(row['labeled_dir'])).expanduser()
    manifest = batch / 'manifest.json'
    if manifest.is_file():
        try:
            payload = json.loads(zip_text(manifest))
        except (OSError, ValueError):
            payload = {}
        if isinstance(payload, dict) and payload.get('labeled_dir'):
            return Path(str(payload['labeled_dir'])).expanduser()
    return None


def sibling_label_dir(batch):
    """Directory of the older batch that shares this batch's saved annotations."""
    for sibling in sorted(p for p in batch.parent.iterdir() if p.is_dir() and p != batch):
        if (sibling / 'images').is_dir():
            candidate = sibling / 'labels'
            if candidate.is_dir():
                return candidate
    return None


def known_label_dir(batch):
    """Best existing guess among the labelling dataset's conventional directories."""
    for name in LABEL_SIBLINGS:
        candidate = batch / name
        if candidate.is_dir():
            return candidate
    return None


def resolve_label_dir(batch, entries):
    """Resolve the directory a labelling server would write into.

    A ``labeled_dir`` recorded in the manifest wins, because the batch server
    usually serves annotations from a shared directory outside the batch. A local
    ``labels/`` directory that already holds files wins next; an empty local one
    is only the last resort before the conventional dataset directories.
    """
    declared = declared_label_dirs(batch, entries)
    if declared is not None:
        status = '已解析' if declared.is_dir() else '已声明但目录不存在'
        return declared, status
    local = batch / 'labels'
    if label_files(local):
        return local, '已解析'
    for name in LABEL_SIBLINGS:
        candidate = batch / name
        if label_files(candidate):
            return candidate, '已解析'
    fallback = sibling_label_dir(batch) or known_label_dir(batch) or local
    return fallback, '已解析' if fallback.is_dir() else '未解析'


def source_video_rows(entries):
    """Distinct local video files referenced by manifest rows, and how many exist.

    Counts ``source_video`` values, which repeat across the rows of one recording.
    """
    if entries is None:
        return 0, 0
    paths = {str(Path(str(row['source_video']))).lower(): Path(str(row['source_video']))
             for row in entries
             if isinstance(row, dict) and row.get('source_video')}
    if not paths:
        return 0, 0
    found = sum(1 for path in paths.values() if path.is_file())
    return len(paths), found


def collect(batch):
    """Read-only batch inventory; every value is counted from the filesystem."""
    batch = Path(batch)
    exists = batch.is_dir()
    images = image_files(batch / 'images')
    entries = zip_entries(batch) if exists else None
    label_dir, label_status = resolve_label_dir(batch, entries)
    labels = label_files(label_dir)
    image_names = {p.name for p in images}
    image_stems = {p.stem for p in images}
    matched, orphaned = 0, []
    for label in labels:
        if label.name in image_names or label.stem in image_stems:
            matched += 1
        else:
            orphaned.append(label.name)
    return {
        'batch': str(batch),
        'batch_exists': exists,
        'images_dir': str(batch / 'images'),
        'image_total': len(images),
        'manifest_entries': None if entries is None else len(entries),
        'source_count': len(resolved_sources(entries, images)),
        'source_list': resolved_sources(entries, images),
        'images_per_source': source_counts(entries, images),
        'source_videos_on_disk': source_video_rows(entries),
        'label_dir': str(label_dir) if label_dir else '',
        'label_dir_status': label_status,
        'label_total': len(labels),
        'labels_matched_to_images': matched,
        'orphan_labels': sorted(orphaned),
        'unlabeled_images': len(images) - matched,
        'checked_at': datetime.now().isoformat(timespec='seconds'),
    }


def chinese_report(info):
    lines = [
        '标注批次只读检查：%s' % info['batch'],
    ]
    if not info['batch_exists']:
        lines.append('批次目录不存在，无法统计；请确认路径后重试。')
        return lines
    lines.append('图片总数：%d 张' % info['image_total'])
    lines.append('来源录像数：%d 段%s' % (
        info['source_count'], '（' + '、'.join(info['source_list']) + '）'
        if info['source_list'] else ''))
    if info['images_per_source']:
        detail = '，'.join('%s %d 张' % (key, value)
                          for key, value in sorted(info['images_per_source'].items()))
        lines.append('各录像张数：%s' % detail)
    lines.append('已保存标签数：%d 个' % info['label_total'])
    lines.append('标签目录：%s（%s）' % (info['label_dir'] or '未找到', info['label_dir_status']))
    lines.append('完成度：已标注 %d 张，未标注 %d 张' % (
        info['labels_matched_to_images'], info['unlabeled_images']))
    if info['manifest_entries'] is not None:
        lines.append('manifest 记录：%d 条' % info['manifest_entries'])
        if info['manifest_entries'] != info['image_total']:
            lines.append('提示：manifest 条数与图片总数不一致。')
    videos_total, videos_found = info['source_videos_on_disk']
    if videos_total:
        lines.append('来源录像文件：记录 %d 个，本地存在 %d 个' % (videos_total, videos_found))
        if videos_found != videos_total:
            missing = videos_total - videos_found
            lines.append('提示：%d 个来源录像文件不在本地，图片数仍按批次内文件统计。' % missing)
    if info['orphan_labels']:
        lines.append('孤儿标签（无同名图片）：%d 个，例如 %s' % (
            len(info['orphan_labels']), '、'.join(info['orphan_labels'][:5])))
    lines.append('检查方式：只读统计，未修改任何图片、标注或源码。')
    lines.append('检查时间：%s' % info['checked_at'])
    return lines


def main(argv=None):
    parser = argparse.ArgumentParser(
        description='只读检查一个标注批次的图片数、来源录像数与已保存标签数。')
    parser.add_argument('--batch', default=str(DEFAULT_BATCH),
                        help='批次目录，默认 20261017_multivideo_60frames')
    parser.add_argument('--json', action='store_true', help='输出 JSON 而不是中文文本')
    parser.add_argument('--expect-images', type=int, default=None,
                        help='给定时期望的图片总数，用于验收比对')
    parser.add_argument('--expect-sources', type=int, default=None,
                        help='给定时期望的来源录像数，用于验收比对')
    args = parser.parse_args(argv)

    info = collect(args.batch)
    problems = []
    if not info['batch_exists']:
        problems.append('批次目录不存在：%s' % info['batch'])
    if args.expect_images is not None and info['image_total'] != args.expect_images:
        problems.append('图片总数 %d 与期望 %d 不符' % (info['image_total'], args.expect_images))
    if args.expect_sources is not None and info['source_count'] != args.expect_sources:
        problems.append('来源录像数 %d 与期望 %d 不符' % (info['source_count'], args.expect_sources))

    if args.json:
        print(json.dumps(dict(info, problems=problems), ensure_ascii=False, indent=2))
    else:
        for line in chinese_report(info):
            print(line)
        for problem in problems:
            print('验收不通过：%s' % problem)
    return 0 if not problems else 1


if __name__ == '__main__':
    raise SystemExit(main())
