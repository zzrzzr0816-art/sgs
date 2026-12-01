"""按官方公告把受影响的武将建模标记为「待重建」。

安全策略：文本已更新为官方最新版本；在 executable_ir 未按新文本重写前，
把该技能与角色标记为 UNCOMPILED（不使用旧规则参与对局），并从可执行运行索引移除。
重建时用 install 流程重新绑定程序即可恢复 EXECUTABLE。
输出：规则资产/建模待重建.json
"""
from __future__ import annotations

import hashlib
import json
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
ASSETS = ROOT / '规则资产'
MODELS = ROOT / '武将建模'
SRC = ROOT / '武将原始信息'


def _find_model(tid: str) -> tuple[Path, Path]:
    src = MODELS / (tid + '.source.json')
    run = MODELS / (tid + '.json')
    return src, run


def _update_skill_rows(rows: list, adjusted: dict[str, str]) -> int:
    changed = 0
    for skill in rows:
        name = skill.get('name')
        if name in adjusted:
            skill['source_text'] = adjusted[name]
            skill['status'] = 'UNCOMPILED'
            skill['executable_ir'] = None
            skill['event_branches'] = []
            skill['resolution_links'] = []
            skill['rebuild_required'] = 'official-announcement'
            changed += 1
    return changed


def main() -> int:
    adjustments = json.loads((ASSETS / '官方技能调整.json')
                             .read_text(encoding='utf-8'))
    by_general: dict[str, dict[str, str]] = {}
    for item in adjustments.get('adjustments') or []:
        if item.get('status') != 'pending':
            continue
        by_general.setdefault(item['general'], {})[item['skill']] = item['new_text']

    report = {'schema': 'model-rebuild-queue/1', 'models': []}
    for tid, adjusted in sorted(by_general.items()):
        txt_path = SRC / (tid + '.txt')
        if not txt_path.exists():
            continue
        # 已经按新文本重建（技能 EXECUTABLE 且 source_text 一致）的武将不再入队
        model_path = MODELS / (tid + '.source.json')
        if model_path.exists():
            model = json.loads(model_path.read_text(encoding='utf-8'))
            skill_rows = {row.get('name'): row for row in model.get('skills') or []}
            rebuilt = all(
                skill_rows.get(name, {}).get('status') == 'EXECUTABLE'
                and skill_rows.get(name, {}).get('source_text') == new_text
                for name, new_text in adjusted.items())
            if rebuilt:
                continue
        raw = txt_path.read_bytes()
        sha = hashlib.sha256(raw).hexdigest()
        text = raw.decode('utf-8-sig', errors='ignore').replace('\r\n', '\n')
        src_path, run_path = _find_model(tid)
        touched = []
        for path in (src_path, run_path):
            if not path.exists():
                continue
            data = json.loads(path.read_text(encoding='utf-8'))
            source = data.setdefault('source', {})
            source['path'] = str(txt_path.relative_to(ROOT)).replace('\\', '/')
            source['raw_text'] = text
            source['sha256'] = sha
            changed = _update_skill_rows(data.get('skills') or [], adjusted)
            if changed:
                data['execution_status'] = 'PARTIAL_RULE_MODEL'
                data['rebuild_required'] = 'official-announcement'
            path.write_text(json.dumps(data, ensure_ascii=False, indent=2) + '\n',
                            encoding='utf-8')
            touched.append({'path': str(path.relative_to(ROOT)).replace('\\', '/'),
                            'skills': changed})

        # 从可执行运行索引移除，避免用旧规则参与对局
        index_path = MODELS / '运行角色索引.json'
        removed = 0
        if index_path.exists():
            index = json.loads(index_path.read_text(encoding='utf-8'))
            before = len(index.get('characters') or [])
            index['characters'] = [row for row in index.get('characters') or []
                                   if row.get('template_id') != tid]
            removed = before - len(index['characters'])
            index_path.write_text(json.dumps(index, ensure_ascii=False, indent=2)
                                  + '\n', encoding='utf-8')
        report['models'].append({
            'template_id': tid,
            'skills': sorted(adjusted),
            'files': touched,
            'removed_from_runtime_index': removed,
        })

    out = ASSETS / '建模待重建.json'
    out.write_text(json.dumps(report, ensure_ascii=False, indent=1),
                   encoding='utf-8')
    print(json.dumps(report, ensure_ascii=False, indent=1)[:1500])
    print('-> 规则资产/建模待重建.json')
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
