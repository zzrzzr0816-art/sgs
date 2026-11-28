"""W01 配置与版本系统测试。"""
import copy
import json
import tempfile
import unittest
from pathlib import Path

from 决策引擎.v2.core import config as config_module
from 决策引擎.v2.core import version


def reorder(value):
    if isinstance(value, dict):
        return {key: reorder(value[key]) for key in reversed(list(value))}
    if isinstance(value, list):
        return [reorder(item) for item in value]
    return value


class ConfigValidationTests(unittest.TestCase):
    def setUp(self):
        self.data = config_module.default_config()

    def test_default_config_matches_spec_values(self):
        self.assertEqual(self.data['version'], 'v2.0')
        self.assertEqual(self.data['search']['algorithm'], 'AL_ISMCTS')
        self.assertEqual(self.data['search']['uctConstant'], 0.7)
        self.assertEqual(self.data['search']['puctConstant'], 1.0)
        self.assertEqual(self.data['search']['progressiveWideningK'], 2.5)
        self.assertEqual(self.data['search']['progressiveWideningAlpha'], 0.5)
        self.assertEqual(self.data['search']['maxDecisionDepth'], 12)
        self.assertEqual(self.data['search']['maxForcedTransitions'], 128)
        self.assertEqual(self.data['search']['rolloutHorizon'], 24)
        self.assertEqual(self.data['belief']['particleCount'], 64)
        self.assertEqual(self.data['belief']['essResampleRatio'], 0.5)
        self.assertEqual(self.data['evaluation']['aliveWeight'], 0.35)
        # 规范参数表的初值让“1 张手牌”重于“1 点体力”，实测导致面对杀一律 PASS
        # （见 测试/v2/test_response_policy.py）；W20 评估后按体力优先重标定。
        self.assertEqual(self.data['evaluation']['hpWeight'], 0.60)
        self.assertEqual(self.data['evaluation']['cardWeight'], 0.05)
        self.assertEqual(self.data['evaluation']['equipmentWeight'], 0.06)
        self.assertEqual(self.data['evaluation']['initiativeWeight'], 0.06)
        self.assertEqual(self.data['evaluation']['deathThreatWeight'], 0.15)
        self.assertEqual(self.data['evaluation']['resourceWeight'], 0.15)
        self.assertEqual(self.data['evaluation']['synergyWeight'], 0.10)
        self.assertEqual(self.data['risk']['riskWeight'], 0.15)
        self.assertEqual(self.data['risk']['cvarAlpha'], 0.10)
        self.assertEqual(self.data['runtime']['normalBudgetMs'], 200)
        self.assertEqual(self.data['runtime']['complexBudgetMs'], 500)
        self.assertFalse(self.data['debug']['hiddenCardLogging'])

    def test_missing_key_is_rejected(self):
        del self.data['runtime']['normalBudgetMs']
        with self.assertRaises(config_module.ConfigError) as ctx:
            config_module.validate_config(self.data)
        self.assertEqual(ctx.exception.code, config_module.MISSING_KEY)
        self.assertEqual(ctx.exception.path, 'config.runtime.normalBudgetMs')

    def test_missing_section_is_rejected(self):
        del self.data['belief']
        with self.assertRaises(config_module.ConfigError) as ctx:
            config_module.validate_config(self.data)
        self.assertEqual(ctx.exception.code, config_module.MISSING_KEY)
        self.assertEqual(ctx.exception.path, 'config.belief')

    def test_unknown_key_is_rejected(self):
        self.data['search']['simulationBudget'] = 100
        with self.assertRaises(config_module.ConfigError) as ctx:
            config_module.validate_config(self.data)
        self.assertEqual(ctx.exception.code, config_module.UNKNOWN_KEY)
        self.assertEqual(ctx.exception.path, 'config.search.simulationBudget')

    def test_unsupported_version_is_rejected(self):
        self.data['version'] = 'v3.0'
        with self.assertRaises(config_module.ConfigError) as ctx:
            config_module.validate_config(self.data)
        self.assertEqual(ctx.exception.code, config_module.UNSUPPORTED_VERSION)

    def test_unsupported_algorithm_is_rejected(self):
        self.data['search']['algorithm'] = 'MINIMAX'
        with self.assertRaises(config_module.ConfigError) as ctx:
            config_module.validate_config(self.data)
        self.assertEqual(ctx.exception.code, config_module.INVALID_VALUE)

    def test_invalid_values_are_rejected(self):
        cases = [
            ('search', 'uctConstant', 0),
            ('search', 'progressiveWideningAlpha', 1.5),
            ('search', 'maxDecisionDepth', 0),
            ('search', 'maxForcedTransitions', 0.5),
            ('belief', 'particleCount', 1),
            ('belief', 'essResampleRatio', 0),
            ('belief', 'systematicResampling', 1),
            ('belief', 'strictInformationBoundary', False),
            ('evaluation', 'hpWeight', -0.1),
            ('evaluation', 'cardWeight', 1.1),
            ('risk', 'cvarAlpha', 0),
            ('risk', 'riskWeight', 2),
            ('runtime', 'normalBudgetMs', 0),
            ('runtime', 'fallbackEnabled', 'yes'),
            ('debug', 'hiddenCardLogging', True),
        ]
        for section, key, value in cases:
            with self.subTest(section=section, key=key, value=value):
                data = copy.deepcopy(self.data)
                data[section][key] = value
                with self.assertRaises(config_module.ConfigError) as ctx:
                    config_module.validate_config(data)
                self.assertIn(ctx.exception.code, (
                    config_module.INVALID_TYPE, config_module.INVALID_VALUE))

    def test_complex_budget_below_normal_is_rejected(self):
        self.data['runtime']['complexBudgetMs'] = 100
        with self.assertRaises(config_module.ConfigError) as ctx:
            config_module.validate_config(self.data)
        self.assertEqual(ctx.exception.code, config_module.INVALID_VALUE)

    def test_non_finite_number_is_rejected(self):
        self.data['search']['uctConstant'] = float('nan')
        with self.assertRaises(config_module.ConfigError) as ctx:
            config_module.validate_config(self.data)
        self.assertEqual(ctx.exception.code, config_module.INVALID_VALUE)


class ConfigFileTests(unittest.TestCase):
    def _write(self, payload):
        handle = tempfile.NamedTemporaryFile(
            'w', suffix='.json', delete=False, encoding='utf-8')
        json.dump(payload, handle, ensure_ascii=False)
        handle.close()
        self.addCleanup(Path(handle.name).unlink)
        return handle.name

    def test_load_complete_file(self):
        payload = config_module.default_config()
        path = self._write(payload)
        loaded = config_module.load_config(path)
        self.assertEqual(config_module.config_hash(loaded),
                         config_module.config_hash(payload))

    def test_load_incomplete_file_is_rejected(self):
        payload = config_module.default_config()
        del payload['search']['rolloutHorizon']
        path = self._write(payload)
        with self.assertRaises(config_module.ConfigError) as ctx:
            config_module.load_config(path)
        self.assertEqual(ctx.exception.code, config_module.MISSING_KEY)

    def test_invalid_json_is_rejected(self):
        handle = tempfile.NamedTemporaryFile('w', suffix='.json', delete=False, encoding='utf-8')
        handle.write('{not json')
        handle.close()
        self.addCleanup(Path(handle.name).unlink)
        with self.assertRaises(config_module.ConfigError) as ctx:
            config_module.load_config(handle.name)
        self.assertEqual(ctx.exception.code, config_module.INVALID_JSON)

    def test_hash_is_stable_across_key_order(self):
        base = config_module.default_config()
        shuffled = reorder(base)
        self.assertEqual(config_module.config_hash(base),
                         config_module.config_hash(shuffled))
        self.assertEqual(len(config_module.config_hash(base)), 64)

    def test_apply_overrides_does_not_mutate_source(self):
        base = config_module.default_config()
        before = config_module.config_hash(base)
        changed = config_module.apply_overrides(
            base, {'search': {'uctConstant': 1.25}})
        self.assertEqual(changed['search']['uctConstant'], 1.25)
        self.assertNotEqual(config_module.config_hash(changed), before)
        self.assertEqual(config_module.config_hash(base), before)

    def test_apply_overrides_rejects_unknown_key(self):
        base = config_module.default_config()
        with self.assertRaises(config_module.ConfigError) as ctx:
            config_module.apply_overrides(base, {'search': {'depth': 3}})
        self.assertEqual(ctx.exception.code, config_module.UNKNOWN_KEY)


class VersionRecordTests(unittest.TestCase):
    def test_version_record_contains_all_fields(self):
        data = config_module.default_config()
        record = version.version_record(data)
        self.assertEqual(record['engineVersion'], 'v2.0')
        self.assertEqual(record['configVersion'], 'v2.0')
        self.assertEqual(record['configHash'], config_module.config_hash(data))
        self.assertEqual(len(record['configHash']), 64)
        self.assertEqual(len(record['ruleVersion']), 64)
        from 决策引擎.v2.verification.roster import load_roster
        self.assertEqual(record['executableCharacterCount'], len(load_roster()))

    def test_rule_version_is_stable(self):
        self.assertEqual(version.rule_version(), version.rule_version())


if __name__ == '__main__':
    unittest.main()
