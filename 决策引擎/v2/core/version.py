"""版本记录：引擎版本、配置版本与配置哈希、规则版本。"""
from __future__ import annotations

import hashlib
import json
from functools import lru_cache
from pathlib import Path

from .config import config_hash

ROOT = Path(__file__).resolve().parents[3]
MODEL_ROOT = ROOT / '武将建模'
EXECUTABLE_INDEX = '运行角色索引.json'

ENGINE_VERSION = 'v2.0'
CONFIG_SCHEMA_VERSION = 'v2.0'
# 策略版本：进入信息集键，保证不同策略实现的搜索结果不会混用。
POLICY_VERSION = 'al-ismcts/v1'


@lru_cache(maxsize=4)
def rule_version(model_root: str | Path | None = None) -> str:
    """规则版本：可执行角色索引 + 索引中每个角色文件的稳定哈希。"""
    root = Path(model_root) if model_root is not None else MODEL_ROOT
    index_path = root / EXECUTABLE_INDEX
    rows = json.loads(index_path.read_text(encoding='utf-8'))['characters']
    digest = hashlib.sha256()
    digest.update(bake(index_path.name))
    digest.update(index_path.read_bytes())
    for row in sorted(rows, key=lambda item: item['template_id']):
        digest.update(bake(row['template_id']))
        digest.update(bake(row['path']))
        digest.update((root / row['path']).read_bytes())
    return digest.hexdigest()


def bake(text: str) -> bytes:
    return text.encode('utf-8') + b'\x00'


def executable_character_count(model_root: str | Path | None = None) -> int:
    root = Path(model_root) if model_root is not None else MODEL_ROOT
    rows = json.loads((root / EXECUTABLE_INDEX).read_text(encoding='utf-8'))['characters']
    return len(rows)


def version_record(config: dict) -> dict:
    """决策日志与回放使用的版本记录。"""
    return {
        'engineVersion': ENGINE_VERSION,
        'configVersion': config['version'],
        'configHash': config_hash(config),
        'ruleVersion': rule_version(),
        'executableCharacterCount': executable_character_count(),
    }


@lru_cache(maxsize=1)
def git_commit() -> str | None:
    """当前工作树的提交号（只用于诊断日志；不在 git 仓库时返回 None）。"""
    import subprocess
    try:
        result = subprocess.run(['git', 'rev-parse', '--short=12', 'HEAD'],
                                cwd=str(ROOT), capture_output=True, text=True,
                                timeout=3.0, check=False)
    except (OSError, subprocess.SubprocessError):
        return None
    commit = (result.stdout or '').strip()
    return commit or None


POLICY_ROOTS = ('决策引擎', '世界模型', '武将建模', 'wujiang', 'generals')
POLICY_SUFFIXES = ('.py', '.json', '.yaml', '.yml')
POLICY_EXCLUDE = ('__pycache__', '.pytest_cache', 'node_modules', '/运行日志/')


@lru_cache(maxsize=1)
def policy_fingerprint() -> str:
    """行为源码/数据指纹：决策引擎 + 世界模型 + 武将 IR + 角色索引。

    工作区没有 git 仓库，日志用它区分不同构建；覆盖所有会改变决策或规则
    行为的源码与数据（不含文档、测试与运行日志）。
    """
    import hashlib
    workspace = ROOT
    digest = hashlib.sha256()
    for name in POLICY_ROOTS:
        root = workspace / name
        if not root.is_dir():
            continue
        for path in sorted(root.rglob('*')):
            if not path.is_file() or path.suffix not in POLICY_SUFFIXES:
                continue
            text = path.as_posix()
            if any(token in text for token in POLICY_EXCLUDE):
                continue
            digest.update(str(path.relative_to(workspace)).encode('utf-8'))
            digest.update(path.read_bytes())
    return digest.hexdigest()[:16]
