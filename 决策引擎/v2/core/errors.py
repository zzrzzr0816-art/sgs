"""W02 统一错误系统。

所有 V2 模块只抛 EngineError（或其子类）；错误包含稳定错误码、位置、
可序列化细节与原始异常链，便于日志与回放追踪。
"""
from __future__ import annotations

from enum import Enum
from typing import Any


class ErrorCode(str, Enum):
    BLOCKED_INTERFACE = 'BLOCKED_INTERFACE'
    BLOCKED_SKILL_IR = 'BLOCKED_SKILL_IR'
    BLOCKED_BRANCH_REMOVAL = 'BLOCKED_BRANCH_REMOVAL'
    INVALID_ACTION = 'INVALID_ACTION'
    INVALID_PARTICLE = 'INVALID_PARTICLE'
    RULE_VERSION_MISMATCH = 'RULE_VERSION_MISMATCH'
    SIMULATOR_TIMEOUT = 'SIMULATOR_TIMEOUT'
    SEARCH_TIMEOUT = 'SEARCH_TIMEOUT'
    OBSERVATION_LEAK = 'OBSERVATION_LEAK'
    INTERNAL_ERROR = 'INTERNAL_ERROR'

    CONFIG_MISSING_KEY = 'CONFIG_MISSING_KEY'
    CONFIG_UNKNOWN_KEY = 'CONFIG_UNKNOWN_KEY'
    CONFIG_INVALID_TYPE = 'CONFIG_INVALID_TYPE'
    CONFIG_INVALID_VALUE = 'CONFIG_INVALID_VALUE'
    CONFIG_INVALID_JSON = 'CONFIG_INVALID_JSON'
    CONFIG_VERSION_UNSUPPORTED = 'CONFIG_VERSION_UNSUPPORTED'


class EngineError(Exception):
    """统一错误对象；禁止捕获后静默返回默认动作。"""

    def __init__(self, code: str | ErrorCode, message: str,
                 path: str | None = None, details: dict[str, Any] | None = None,
                 cause: BaseException | None = None):
        self.code = str(code.value if isinstance(code, ErrorCode) else code)
        self.message = message
        self.path = path
        self.details = dict(details or {})
        self.cause = cause
        rendered = f'{self.code}: {message}'
        if path:
            rendered = f'{self.code} at {path}: {message}'
        super().__init__(rendered)
        if cause is not None:
            self.__cause__ = cause

    def to_dict(self) -> dict[str, Any]:
        payload: dict[str, Any] = {
            'code': self.code,
            'message': self.message,
            'path': self.path,
            'details': self.details,
        }
        if self.cause is not None:
            payload['cause'] = {
                'type': type(self.cause).__name__,
                'message': str(self.cause),
            }
        return payload


def blocked_interface(component: str, message: str,
                      details: dict[str, Any] | None = None) -> EngineError:
    return EngineError(ErrorCode.BLOCKED_INTERFACE, message,
                       path=component, details=details)


def blocked_skill_ir(template_id: str, message: str,
                     details: dict[str, Any] | None = None) -> EngineError:
    return EngineError(ErrorCode.BLOCKED_SKILL_IR, message,
                       path=template_id, details=details)


def invalid_action(message: str, action: Any = None,
                   details: dict[str, Any] | None = None) -> EngineError:
    payload = dict(details or {})
    if action is not None:
        payload['action'] = action
    return EngineError(ErrorCode.INVALID_ACTION, message, details=payload)


def observation_leak(message: str, field: str | None = None,
                     details: dict[str, Any] | None = None) -> EngineError:
    return EngineError(ErrorCode.OBSERVATION_LEAK, message,
                       path=field, details=details)
