"""在修改模型 base_state（如补全性别）后刷新编译摘要，避免 load_character 判定“模板已变更”。

用法：python -X utf8 脚本\\资产\\刷新编译摘要.py
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from 世界模型.runtime_compiler import digest

MODELS = ROOT / "武将建模"


def main():
    index_path = MODELS / "运行角色索引.json"
    index = json.loads(index_path.read_text(encoding="utf-8"))
    changed = 0
    for row in index.get("characters") or ():
        path = MODELS / row["path"]
        if not path.exists():
            continue
        runtime = json.loads(path.read_text(encoding="utf-8"))
        sha = digest(runtime)
        if row.get("sha256") != sha:
            row["sha256"] = sha
            changed += 1
    index_path.write_text(json.dumps(index, ensure_ascii=False, indent=1) + "\n",
                          encoding="utf-8")

    audit_path = MODELS / "世界" / "角色编译记录.json"
    audit_changed = 0
    if audit_path.exists():
        audit = json.loads(audit_path.read_text(encoding="utf-8"))
        for row in audit.get("characters") or ():
            runtime_path = MODELS / row["runtime_path"]
            source_path = MODELS / row["source_path"]
            if runtime_path.exists():
                runtime_sha = digest(json.loads(runtime_path.read_text(encoding="utf-8")))
                if row.get("runtime_sha256") != runtime_sha:
                    row["runtime_sha256"] = runtime_sha
                    audit_changed += 1
            if source_path.exists():
                authoring = digest(json.loads(source_path.read_text(encoding="utf-8")))
                if row.get("authoring_sha256") != authoring:
                    row["authoring_sha256"] = authoring
                    audit_changed += 1
        audit_path.write_text(json.dumps(audit, ensure_ascii=False, indent=1) + "\n",
                              encoding="utf-8")
    print(f"运行角色索引刷新 {changed} 条；编译记录刷新 {audit_changed} 条")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
