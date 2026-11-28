"""V2 唯一配置源：加载、严格校验、哈希。

参数只允许来自 `v2_default_config.json` 或用户提供的完整配置文件；
本模块不另行维护第二套默认值，也不在其他模块散落参数默认值。
"""
from __future__ import annotations

import copy
import hashlib
import json
from pathlib import Path
from typing import Any

from .errors import EngineError, ErrorCode

DEFAULT_CONFIG_PATH = Path(__file__).with_name('v2_default_config.json')

SUPPORTED_CONFIG_VERSIONS = ('v2.0',)
SUPPORTED_SEARCH_ALGORITHMS = ('AL_ISMCTS',)

MISSING_KEY = ErrorCode.CONFIG_MISSING_KEY
UNKNOWN_KEY = ErrorCode.CONFIG_UNKNOWN_KEY
INVALID_TYPE = ErrorCode.CONFIG_INVALID_TYPE
INVALID_VALUE = ErrorCode.CONFIG_INVALID_VALUE
INVALID_JSON = ErrorCode.CONFIG_INVALID_JSON
UNSUPPORTED_VERSION = ErrorCode.CONFIG_VERSION_UNSUPPORTED


class ConfigError(EngineError):
    """配置错误；继承统一 EngineError，可被日志与回放追踪。"""

    def __init__(self, code: str | ErrorCode, path: str, message: str):
        super().__init__(code, message, path=path)


_SECTIONS = {
    'version': (),
    'search': (
        'algorithm', 'uctConstant', 'puctConstant', 'progressiveWideningK',
        'progressiveWideningAlpha', 'maxDecisionDepth', 'maxForcedTransitions',
        'rolloutHorizon', 'iterationLimit',
    ),
    'belief': (
        'particleCount', 'essResampleRatio', 'systematicResampling',
        'strictInformationBoundary',
    ),
    'evaluation': (
        'aliveWeight', 'hpWeight', 'cardWeight', 'equipmentWeight',
        'initiativeWeight', 'deathThreatWeight', 'resourceWeight', 'synergyWeight',
    ),
    'risk': ('riskWeight', 'cvarAlpha'),
    'runtime': (
        'normalBudgetMs', 'complexBudgetMs', 'fallbackEnabled', 'anytimeSearch',
    ),
    'debug': ('traceEnabled', 'deterministicSeed', 'hiddenCardLogging'),
    # W12 HTN：选将、换牌与任务阈值（规范 15 参数总表）。
    'draft': ('wStrength', 'wSynergy', 'wSeat', 'wCounter', 'delta', 'kStrength',
              'budgetMs'),
    'mulligan': ('wOpen', 'wNeed', 'wCurve', 'kOpen', 'curveActions'),
    'htn': ('tauAttack', 'tauSkill', 'tauEnd', 'tauKeep', 'maxCandidates',
            'simulationMaxSteps', 'unknownResponsePrior', 'responseProbabilityFloor',
            'keepWUse', 'keepWOptional', 'keepWNeed', 'keepWCost'),
    # W13 精确战术求解：节点/时间上限、响应链与分支深度、不可逆代价。
    'tactical': ('maxStates', 'maxMs', 'responseDepth', 'killDepth', 'branchDepth',
                 'rescueDepth', 'tieEpsilon', 'irreversibleCost'),
}


def _fail(code: str, path: str, message: str) -> None:
    raise ConfigError(code, path, message)


def _expect_object(value: Any, path: str) -> dict:
    if not isinstance(value, dict):
        _fail(INVALID_TYPE, path, f'expected object, got {type(value).__name__}')
    return value


def _expect_exact_keys(section: dict, path: str, expected: tuple[str, ...]) -> None:
    expected_set = set(expected)
    for key in section:
        if key not in expected_set:
            _fail(UNKNOWN_KEY, f'{path}.{key}', 'unknown configuration key')
    for key in expected:
        if key not in section:
            _fail(MISSING_KEY, f'{path}.{key}', 'required configuration key is missing')


def _expect_bool(section: dict, key: str, path: str) -> bool:
    value = section[key]
    if not isinstance(value, bool):
        _fail(INVALID_TYPE, f'{path}.{key}', f'expected bool, got {type(value).__name__}')
    return value


def _expect_int(section: dict, key: str, path: str, minimum: int = 0) -> int:
    value = section[key]
    if isinstance(value, bool) or not isinstance(value, int):
        _fail(INVALID_TYPE, f'{path}.{key}', f'expected int, got {type(value).__name__}')
    if value < minimum:
        _fail(INVALID_VALUE, f'{path}.{key}', f'must be >= {minimum}, got {value}')
    return value


def _expect_number(section: dict, key: str, path: str,
                   low: float, high: float,
                   low_inclusive: bool = True, high_inclusive: bool = True) -> float:
    value = section[key]
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        _fail(INVALID_TYPE, f'{path}.{key}', f'expected number, got {type(value).__name__}')
    if isinstance(value, float) and (value != value or value in (float('inf'), float('-inf'))):
        _fail(INVALID_VALUE, f'{path}.{key}', f'must be finite, got {value}')
    if (value < low) if low_inclusive else (value <= low):
        _fail(INVALID_VALUE, f'{path}.{key}', f'must be >= {low}, got {value}')
    if (value > high) if high_inclusive else (value >= high):
        _fail(INVALID_VALUE, f'{path}.{key}', f'must be <= {high}, got {value}')
    return float(value)


def _expect_string(section: dict, key: str, path: str) -> str:
    value = section[key]
    if not isinstance(value, str):
        _fail(INVALID_TYPE, f'{path}.{key}', f'expected string, got {type(value).__name__}')
    if not value:
        _fail(INVALID_VALUE, f'{path}.{key}', 'must not be empty')
    return value


def validate_config(config: Any) -> dict:
    """严格校验配置；返回同一对象。任何多余、缺失或非法值都抛 ConfigError。"""
    root = _expect_object(config, 'config')
    _expect_exact_keys(root, 'config', tuple(_SECTIONS))

    version = _expect_string(root, 'version', 'config')
    if version not in SUPPORTED_CONFIG_VERSIONS:
        _fail(UNSUPPORTED_VERSION, 'config.version',
              f'unsupported version {version}; supported: {list(SUPPORTED_CONFIG_VERSIONS)}')

    search = _expect_object(root['search'], 'config.search')
    _expect_exact_keys(search, 'config.search', _SECTIONS['search'])
    algorithm = _expect_string(search, 'algorithm', 'config.search')
    if algorithm not in SUPPORTED_SEARCH_ALGORITHMS:
        _fail(INVALID_VALUE, 'config.search.algorithm',
              f'unsupported algorithm {algorithm}; supported: {list(SUPPORTED_SEARCH_ALGORITHMS)}')
    _expect_number(search, 'uctConstant', 'config.search', 0.0, float('inf'), low_inclusive=False)
    _expect_number(search, 'puctConstant', 'config.search', 0.0, float('inf'), low_inclusive=False)
    _expect_number(search, 'progressiveWideningK', 'config.search', 0.0, float('inf'), low_inclusive=False)
    _expect_number(search, 'progressiveWideningAlpha', 'config.search', 0.0, 1.0, low_inclusive=False)
    _expect_int(search, 'maxDecisionDepth', 'config.search', 1)
    _expect_int(search, 'maxForcedTransitions', 'config.search', 1)
    _expect_int(search, 'rolloutHorizon', 'config.search', 1)
    # 每次决策的迭代硬上限：与 deadline 同时生效，取二者先到者。
    # 固定种子下只要预算足够，迭代次数就由该值决定，保证结果可复现（规范 16）。
    _expect_int(search, 'iterationLimit', 'config.search', 1)

    belief = _expect_object(root['belief'], 'config.belief')
    _expect_exact_keys(belief, 'config.belief', _SECTIONS['belief'])
    _expect_int(belief, 'particleCount', 'config.belief', 2)
    _expect_number(belief, 'essResampleRatio', 'config.belief', 0.0, 1.0, low_inclusive=False)
    _expect_bool(belief, 'systematicResampling', 'config.belief')
    if not _expect_bool(belief, 'strictInformationBoundary', 'config.belief'):
        _fail(INVALID_VALUE, 'config.belief.strictInformationBoundary',
              'strict information boundary is mandatory')

    evaluation = _expect_object(root['evaluation'], 'config.evaluation')
    _expect_exact_keys(evaluation, 'config.evaluation', _SECTIONS['evaluation'])
    for key in _SECTIONS['evaluation']:
        _expect_number(evaluation, key, 'config.evaluation', 0.0, 1.0)

    risk = _expect_object(root['risk'], 'config.risk')
    _expect_exact_keys(risk, 'config.risk', _SECTIONS['risk'])
    _expect_number(risk, 'riskWeight', 'config.risk', 0.0, 1.0)
    _expect_number(risk, 'cvarAlpha', 'config.risk', 0.0, 1.0, low_inclusive=False)

    runtime = _expect_object(root['runtime'], 'config.runtime')
    _expect_exact_keys(runtime, 'config.runtime', _SECTIONS['runtime'])
    normal = _expect_int(runtime, 'normalBudgetMs', 'config.runtime', 1)
    complex_ms = _expect_int(runtime, 'complexBudgetMs', 'config.runtime', 1)
    if complex_ms < normal:
        _fail(INVALID_VALUE, 'config.runtime.complexBudgetMs',
              f'must be >= normalBudgetMs ({normal}), got {complex_ms}')
    _expect_bool(runtime, 'fallbackEnabled', 'config.runtime')
    _expect_bool(runtime, 'anytimeSearch', 'config.runtime')

    debug = _expect_object(root['debug'], 'config.debug')
    _expect_exact_keys(debug, 'config.debug', _SECTIONS['debug'])
    _expect_bool(debug, 'traceEnabled', 'config.debug')
    _expect_bool(debug, 'deterministicSeed', 'config.debug')
    if _expect_bool(debug, 'hiddenCardLogging', 'config.debug'):
        _fail(INVALID_VALUE, 'config.debug.hiddenCardLogging',
              'logging hidden cards is forbidden')

    draft = _expect_object(root['draft'], 'config.draft')
    _expect_exact_keys(draft, 'config.draft', _SECTIONS['draft'])
    for key in ('wStrength', 'wSynergy', 'wSeat', 'wCounter'):
        _expect_number(draft, key, 'config.draft', 0.0, 1.0)
    _expect_number(draft, 'delta', 'config.draft', 0.0, 1.0)
    _expect_int(draft, 'kStrength', 'config.draft', 1)
    _expect_int(draft, 'budgetMs', 'config.draft', 1)

    mulligan = _expect_object(root['mulligan'], 'config.mulligan')
    _expect_exact_keys(mulligan, 'config.mulligan', _SECTIONS['mulligan'])
    for key in ('wOpen', 'wNeed', 'wCurve'):
        _expect_number(mulligan, key, 'config.mulligan', 0.0, 1.0)
    _expect_int(mulligan, 'kOpen', 'config.mulligan', 1)
    _expect_int(mulligan, 'curveActions', 'config.mulligan', 1)

    htn = _expect_object(root['htn'], 'config.htn')
    _expect_exact_keys(htn, 'config.htn', _SECTIONS['htn'])
    for key in ('tauAttack', 'tauSkill', 'tauEnd'):
        _expect_number(htn, key, 'config.htn', -1.0, 1.0)
    _expect_number(htn, 'tauKeep', 'config.htn', 0.0, 3.0)
    _expect_int(htn, 'maxCandidates', 'config.htn', 1)
    _expect_int(htn, 'simulationMaxSteps', 'config.htn', 10)
    for key in ('unknownResponsePrior', 'responseProbabilityFloor'):
        _expect_number(htn, key, 'config.htn', 0.0, 1.0)
    if htn['responseProbabilityFloor'] > htn['unknownResponsePrior']:
        _fail(INVALID_VALUE, 'config.htn.responseProbabilityFloor',
              'must not exceed unknownResponsePrior')
    for key in ('keepWUse', 'keepWOptional', 'keepWNeed', 'keepWCost'):
        _expect_number(htn, key, 'config.htn', 0.0, 2.0)

    tactical = _expect_object(root['tactical'], 'config.tactical')
    _expect_exact_keys(tactical, 'config.tactical', _SECTIONS['tactical'])
    _expect_int(tactical, 'maxStates', 'config.tactical', 1)
    _expect_int(tactical, 'maxMs', 'config.tactical', 1)
    for key in ('responseDepth', 'killDepth', 'branchDepth', 'rescueDepth'):
        _expect_int(tactical, key, 'config.tactical', 1)
    _expect_number(tactical, 'tieEpsilon', 'config.tactical', 0.0, 1.0)
    _expect_number(tactical, 'irreversibleCost', 'config.tactical', 0.0, 1.0)

    return root


def _read_json(path: Path) -> Any:
    try:
        return json.loads(Path(path).read_text(encoding='utf-8-sig'))
    except (OSError, json.JSONDecodeError) as exc:
        raise ConfigError(INVALID_JSON, str(path), str(exc)) from exc


def default_config() -> dict:
    """读取唯一默认配置源。"""
    return validate_config(_read_json(DEFAULT_CONFIG_PATH))


def load_config(path: str | Path) -> dict:
    """读取完整配置文件；缺键、多键、非法值都拒绝。"""
    return validate_config(_read_json(Path(path)))


def apply_overrides(config: dict, overrides: dict) -> dict:
    """在已校验配置上做嵌套覆盖，返回新对象并重新严格校验。"""
    validate_config(config)
    merged = copy.deepcopy(config)

    def merge(target: dict, patch: dict, path: str) -> None:
        for key, value in patch.items():
            current = f'{path}.{key}'
            if key not in target:
                _fail(UNKNOWN_KEY, current, 'unknown configuration key')
            if isinstance(target[key], dict):
                if not isinstance(value, dict):
                    _fail(INVALID_TYPE, current, f'expected object, got {type(value).__name__}')
                merge(target[key], value, current)
            else:
                target[key] = copy.deepcopy(value)

    merge(merged, overrides, 'config')
    return validate_config(merged)


def canonical_json(value: Any) -> str:
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(',', ':'))


def config_hash(config: dict) -> str:
    """配置哈希：与键顺序无关，纳入全部参数。"""
    validate_config(config)
    return hashlib.sha256(canonical_json(config).encode('utf-8')).hexdigest()
