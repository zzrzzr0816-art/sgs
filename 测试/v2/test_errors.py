"""W02 统一错误系统测试。"""
import json
import unittest

from 决策引擎.v2.core import config as config_module
from 决策引擎.v2.core.errors import (
    EngineError,
    ErrorCode,
    blocked_interface,
    blocked_skill_ir,
    invalid_action,
    observation_leak,
)

REQUIRED_CODES = {
    'BLOCKED_INTERFACE': ErrorCode.BLOCKED_INTERFACE,
    'BLOCKED_SKILL_IR': ErrorCode.BLOCKED_SKILL_IR,
    'BLOCKED_BRANCH_REMOVAL': ErrorCode.BLOCKED_BRANCH_REMOVAL,
    'INVALID_ACTION': ErrorCode.INVALID_ACTION,
    'INVALID_PARTICLE': ErrorCode.INVALID_PARTICLE,
    'RULE_VERSION_MISMATCH': ErrorCode.RULE_VERSION_MISMATCH,
    'SIMULATOR_TIMEOUT': ErrorCode.SIMULATOR_TIMEOUT,
    'SEARCH_TIMEOUT': ErrorCode.SEARCH_TIMEOUT,
    'OBSERVATION_LEAK': ErrorCode.OBSERVATION_LEAK,
    'INTERNAL_ERROR': ErrorCode.INTERNAL_ERROR,
}


class ErrorCodeTests(unittest.TestCase):
    def test_required_codes_exist(self):
        for name, code in REQUIRED_CODES.items():
            with self.subTest(code=name):
                self.assertEqual(code.value, name)
                self.assertEqual(code, name)

    def test_codes_are_unique(self):
        values = [code.value for code in ErrorCode]
        self.assertEqual(len(values), len(set(values)))

    def test_engine_error_is_traceable_and_serializable(self):
        cause = RuntimeError('root cause')
        error = EngineError(ErrorCode.INVALID_ACTION, 'action rejected',
                            path='adapter.action', details={'actionId': 'a1'},
                            cause=cause)
        self.assertIsInstance(error, Exception)
        self.assertEqual(error.code, 'INVALID_ACTION')
        self.assertEqual(error.path, 'adapter.action')
        self.assertIn('INVALID_ACTION', str(error))
        self.assertIs(error.__cause__, cause)
        payload = error.to_dict()
        self.assertEqual(payload['code'], 'INVALID_ACTION')
        self.assertEqual(payload['details'], {'actionId': 'a1'})
        self.assertEqual(payload['cause']['type'], 'RuntimeError')
        json.dumps(payload, ensure_ascii=False)

    def test_helper_constructors(self):
        self.assertEqual(blocked_interface('world.revision', 'missing').code,
                         'BLOCKED_INTERFACE')
        self.assertEqual(blocked_skill_ir('志/群/志贾诩', 'no ir').code,
                         'BLOCKED_SKILL_IR')
        self.assertEqual(invalid_action('bad', {'action_id': 'x'}).code,
                         'INVALID_ACTION')
        leak = observation_leak('enemy hand present', field='players.P2.hand')
        self.assertEqual(leak.code, 'OBSERVATION_LEAK')
        self.assertEqual(leak.path, 'players.P2.hand')

    def test_config_error_is_engine_error(self):
        with self.assertRaises(EngineError) as ctx:
            config_module.load_config('/definitely/not/exist.json')
        self.assertIsInstance(ctx.exception, config_module.ConfigError)
        self.assertEqual(ctx.exception.code, 'CONFIG_INVALID_JSON')
        json.dumps(ctx.exception.to_dict(), ensure_ascii=False)


if __name__ == '__main__':
    unittest.main()
